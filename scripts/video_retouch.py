"""Stream a selected-track SDR preview or a full-size timeline master."""
from collections import Counter, deque
from contextlib import contextmanager, ExitStack
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
import tempfile

import cv2
import numpy as np

import face_analysis
import media
import portrait_privacy
import portrait_ranges
import profiles
import retouch
from timeline import fingerprint, require


def stabilize(face, previous, time):
    """Align previous landmarks to current pose, damp only small residuals."""
    pts = face["points"]
    mask = face["skin"]
    start = time
    if previous is not None:
        last,start,old,prior = previous
        dt = time-last
        if not 0 < dt <= .15:
            return None
        axis = pts[454]-pts[234]
        width = float(np.linalg.norm(axis))
        anchors = [33,263,168,234,454]
        src,dst = old[anchors],pts[anchors]
        x,y = src-src.mean(0),dst-dst.mean(0)
        norm = max(float((x*x).sum()),1.)
        a = float((x*y).sum())/norm
        b = float(x[:,0]@y[:,1]-x[:,1]@y[:,0])/norm
        rot = np.float32([[a,-b],[b,a]])
        shift = dst.mean(0)-rot@src.mean(0)
        residual = old@rot.T+shift-pts
        errors = np.linalg.norm(residual,axis=1)
        if (not .75 < math.hypot(a,b) < 1.33 or np.median(errors)>.055*width
                or np.linalg.norm(src.mean(0)-dst.mean(0))>.45*width):
            return None
        aligned = cv2.warpAffine(prior,np.column_stack((rot,shift)),mask.shape[::-1])
        if np.count_nonzero((aligned>0)&(mask>0)) < .55*max(
                np.count_nonzero(aligned),np.count_nonzero(mask)):
            return None
        weight = math.exp(-dt/.055)*np.exp(-(errors/max(1,width*.035))**2)
        pts = pts+residual*weight[:,None]
        # Current segmentation always wins over history in newly occluded areas.
        mask = cv2.addWeighted(mask,.6,aligned,.4,0)
        mask[face["skin"]==0] = 0
    return time,start,pts,mask


class Sequence:
    def __init__(self, chosen, controls):
        self.chosen = chosen
        self.controls = controls
        self.history = {}
        self.recovering = set()
        self.counts = {k:Counter() for k in chosen}

    def apply(self, row, frame, faces):
        time = row["time"]
        if row["cut"]:
            self.recovering.clear()
        ready = {f["track"]:f for f in faces}
        history = {}
        out = frame
        self.regions = {}
        states = {}
        for key in sorted(self.chosen):
            face = ready.get(key)
            if face is None:
                state = "missing"
            elif face["review"] or row["rejected"] or face["status"] not in ("new","continued"):
                state = "review"
            elif any(face_analysis.overlap(face["box"],other["box"]) for other in faces if other is not face):
                state = "overlap"
            else:
                prev = self.history.get(key) if not row["cut"] and face["status"]=="continued" else None
                current = stabilize(face,prev,time)
                if current is None:
                    state = "unstable"
                else:
                    _,start,pts,mask = current
                    amount = min(1.,.25+(time-start)/.16)
                    if key in self.recovering:
                        # Fresh pose and mask only. Suppress brief runs of good detections.
                        u = min(1.,max(0.,(time-start-.065)/.16))
                        amount = u*u*(3-2*u)
                        if not amount:
                            try:
                                retouch.pose(pts)
                            except ValueError:
                                states[key] = "geometry"
                            else:
                                history[key] = current
                                states[key] = "settling"
                            self.counts[key][states[key]] += 1
                            continue
                    values = {k:v*amount for k,v in self.controls.items()}
                    updated = [dict(f,points=pts,skin=mask) if f is face else f for f in faces]
                    try:
                        result = retouch.process(frame,updated,{key},values)
                    except ValueError:
                        state = "geometry"
                    else:
                        if out is frame:
                            out = frame.copy()
                        changed = (result!=frame).any(axis=2)
                        out[changed] = result[changed]
                        x,y,w,h = cv2.boundingRect(changed.astype(np.uint8))
                        if w and h:
                            area = np.s_[y:y+h,x:x+w]
                            self.regions[key] = (area,changed[area].copy())
                        history[key] = current
                        state = "applied" if amount>=1 else "ramp"
            if state in ("unstable","geometry","overlap") or (state=="review" and key in self.history):
                self.recovering.add(key)
            elif state=="applied":
                self.recovering.discard(key)
            states[key] = state
            self.counts[key][state] += 1
        self.history = history
        return out,states


class Lookahead:
    """Fade on the last safe samples only. Never blend images from different times."""
    def __init__(self, emit):
        self.emit = emit
        self.queue = deque()

    def push(self, row, original, result, regions):
        if row["cut"]:
            self.flush()
        while self.queue and (len(self.queue)>=8 or row["time"]-self.queue[0][0]["time"]>=.12):
            self.emit(*self.queue.popleft()[:2])
        for info,edited,base,active in self.queue:
            for key in active.keys()-regions.keys():
                area,mask = active.pop(key)
                amount = (row["time"]-info["time"])/.12
                patch = edited[area]
                patch[mask] = cv2.addWeighted(patch,amount,base[area],1-amount,0)[mask]
                info["fade"].append(key)
        self.queue.append((row,result,original,regions))

    def flush(self):
        while self.queue:
            self.emit(*self.queue.popleft()[:2])


class Clock:
    """Map source presentation times to a constant-rate preview."""
    def __init__(self, stream, fps):
        self.stream = stream
        self.fps = fps
        self.count = 0
        self.last = None

    def push(self, t, frame):
        if self.last is None:
            self.start = t
        else:
            require(t>self.last,"non-increasing frame times")
            self.until((t+self.last)/2-self.start)
        self.last = t
        self.frame = frame

    def until(self, end):
        target = math.ceil(end*self.fps-1e-8)
        while self.count < target:
            self.stream.write(self.frame.tobytes())
            self.count += 1


@contextmanager
def encoder(path, size, fps, master=False):
    args = ["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pix_fmt","rgb24",
            "-s","%dx%d"%tuple(size),"-framerate",str(fps),"-i","pipe:0",
            "-vf","scale=out_color_matrix=bt709,format=yuv420p","-colorspace","bt709",
            "-c:v","libx264","-preset","veryfast","-crf","16","-n",str(path)]
    if master:
        args = args[:args.index("-vf")] + ["-c:v","ffv1","-pix_fmt","bgr0","-threads","2","-n",str(path)]
    with subprocess.Popen(args,stdin=subprocess.PIPE) as proc:
        try:
            yield proc.stdin
            proc.stdin.close()
            require(proc.wait()==0,"preview encoder failed")
        finally:
            if proc.poll() is None:
                proc.kill()


def mux(video, source, path, meta, duration):
    audio = next((s for s in meta["tracks"] if s["codec_type"]=="audio"),None)
    args = ["ffmpeg","-nostdin","-v","error","-i",str(video)]
    if audio:
        stream = next(s for s in meta["tracks"] if s["codec_type"]=="video")
        offset = float(audio.get("start_time",0))-float(stream.get("start_time",0))
        args += ["-i",str(source),"-map","0:v:0","-map",f"1:{audio['index']}",
                 "-af",f"asetpts=PTS-STARTPTS+({offset})/TB,aresample=async=1:first_pts=0,apad",
                 "-c:a","aac","-b:a","192k"]
    subprocess.run(args+["-map_metadata","-1","-map_chapters","-1","-c:v","copy",
                         "-t",str(duration),"-movflags","+faststart","-n",str(path)],check=True)


def check_frame(expected, row):
    require(all(expected[k]==row[k] for k in ("frame","size","time","cut","rejected")),
            "analysis frame mismatch")
    before = {f["track"]:f for f in expected["faces"]}
    require(before.keys()=={f["track"] for f in row["faces"]},"track mismatch")
    for f in row["faces"]:
        old = before[f["track"]]
        require(old["status"]==f["status"] and old["review"]==f["review"]
                and face_analysis.overlap(old["box"],f["box"])>.9,"track assignment changed")


def enlarge(faces,size,original):
    w,h = size
    ratio = np.array([w/original[0],h/original[1]],np.float32)
    return [dict(face,points=face["points"]*ratio,
                 box=np.rint(np.asarray(face["box"])*np.tile(ratio,2)).astype(int).tolist(),
                 skin=cv2.resize(face["skin"],(w,h),interpolation=cv2.INTER_LINEAR))
            for face in faces]


def occupied(parent):
    total = 0
    for entry in parent.iterdir():
        if entry.is_symlink() or not entry.is_dir() or not portrait_privacy.marked(entry):
            continue
        movie = entry/"portrait.mkv"
        if not movie.is_symlink() and movie.is_file():
            total += movie.stat().st_size
    return total


def preview(a):
    source = a.source.resolve()
    index = json.loads((a.analysis/"summary.json").read_text(encoding="utf8"))
    require(index.get("sha256")==media.digest(source),"rerun faces on this source")
    chosen = set(a.face)
    require(len(chosen)==len(a.face) and chosen and all(str(k) in index["picks"] for k in chosen),
            "choose distinct tracks from this analysis")
    controls = profiles.read_look(a.look)
    meta = media.probe(source)
    require(meta["kind"]=="video" and source.suffix.lower() not in media.IMAGE,"expected video")
    stream = next(s for s in meta["tracks"] if s["codec_type"]=="video")
    rate = stream.get("avg_frame_rate","0/0")
    fps = float(Fraction(rate)) if rate!="0/0" else 30.
    require(0<fps<=240,"unsupported preview rate")
    seq = Sequence(chosen,controls)
    dest = a.directory
    require(not dest.exists(),"provide a new output directory")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp, \
            (a.analysis/"frames.jsonl").open(encoding="utf8") as refs:
        root = Path(tmp)
        portrait_privacy.mark(root)
        output = root/"ready"
        output.mkdir(mode=0o700)
        portrait_privacy.mark(output)
        video = root/"silent.mp4"
        size = json.loads(refs.readline())["size"]
        refs.seek(0)
        analysis_size = size
        full = None
        master = getattr(a,"master",False)
        plan = getattr(a,"plan",None)
        limit = getattr(a,"limit_mib",None)
        require(not plan or master,"--timeline requires --master")
        require(limit is None or (master and limit>0),"use a positive --limit-mib with --master")
        available = None
        if limit is not None:
            available = limit*1024**2-occupied(dest.parent)
            require(available>0,"portrait budget already exhausted")
        layout = blocks = None
        if plan:
            times = [json.loads(line)["time"] for line in refs]
            refs.seek(0)
            duration = float(stream.get("duration",times[-1]-times[0]+1/fps))
            layout = portrait_ranges.mapping(plan,index["sha256"],a.clip,fps,round(duration*fps))
            copies,blocks = portrait_ranges.selection(times,layout)
            starts = {lo for lo,hi in blocks}
        def budget():
            if limit is not None and video.exists():
                require(video.stat().st_size<=available,"master exceeds budget, shorten selection or raise --limit-mib")
        with ExitStack() as stack:
            if master:
                video = output/"portrait.mkv"
                size = [stream["width"],stream["height"]]
                if stream["rotation"]%180:
                    size.reverse()
                require(all(x%2==0 for x in size),"master needs even dimensions")
                if size!=analysis_size:
                    full = face_analysis.frames(source,max(size),blocks)
                    stack.callback(full.close)
            pipe = stack.enter_context(encoder(video,size,rate if rate!="0/0" else fps,master))
            report = stack.enter_context((output/"review.jsonl").open("x",encoding="utf8"))
            clock = Clock(pipe,fps)

            def emit(info,frame):
                if layout:
                    for _ in range(copies[info["frame"]]):
                        pipe.write(frame.tobytes())
                        clock.count += 1
                else:
                    clock.push(info["time"],frame)
                budget()
                report.write(json.dumps(info)+"\n")

            pending = Lookahead(emit)

            def render(row,frame,faces):
                check_frame(json.loads(refs.readline()),row)
                if layout:
                    if row["frame"] not in copies:
                        return
                    if row["frame"] in starts:
                        row = dict(row,cut=True)
                if full is not None:
                    t,frame = next(full,(None,None))
                    require(t==row["time"] and list(frame.shape[1::-1])==size,"master frame mismatch")
                    faces = enlarge(faces,size,row["size"])
                result,states = seq.apply(row,frame,faces)
                info = dict(frame=row["frame"],time=row["time"],cut=row["cut"],states=states,fade=[])
                pending.push(info,frame,result,seq.regions)

            result = face_analysis.analyze(source,a.models,root/"run",index["limit"],on_frame=render)
            require(not refs.readline() and result["frames"]==index["frames"] and
                    result["sha256"]==index["sha256"],"source or analysis changed")
            if full is not None:
                require(next(full,None) is None,"extra master frames")
            pending.flush()
            if layout:
                require(clock.count==sum(hi-lo for lo,hi in layout["ranges"]),"incomplete master")
            else:
                length = float(stream.get("duration",clock.last-clock.start+1/fps))
                require(length>clock.last-clock.start and math.isfinite(length),"invalid video duration")
                clock.until(round(length*fps)/fps)
        budget()
        duration = clock.count/fps
        if not master:
            mux(video,source,output/"preview.mp4",meta,duration)
        require(media.digest(source)==index["sha256"],"source changed during processing")
        summary = dict(source_frames=result["frames"],preview_frames=clock.count,
                       fps=fps,seconds=duration,size=size,counts=seq.counts,controls=controls)
        if master:
            require(clock.count>0,"empty portrait master")
            summary["inactive_tracks"] = [k for k,c in seq.counts.items() if not (c["applied"] or c["ramp"])]
            binding = [index["sha256"],media.digest(video)]
            if layout:
                summary.update(layout=layout,processed_frames=len(copies),saved_frames=layout["total"]-clock.count)
                binding.append(layout)
            summary.update(portrait=fingerprint(binding),
                           bytes=video.stat().st_size,source=index["sha256"])
        if limit is not None:
            summary["cache_bytes"] = occupied(dest.parent)+summary["bytes"]
            require(summary["cache_bytes"]<=limit*1024**2,"portrait budget exceeded")
        (output/"summary.json").write_text(json.dumps(summary),encoding="utf8")
        output.rename(dest)
        return summary
