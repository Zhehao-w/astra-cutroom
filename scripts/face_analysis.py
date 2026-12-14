"""Read-only, shot-local portrait analysis. Matching descriptors stay in memory."""
from contextlib import ExitStack, closing
import json
import math
from pathlib import Path
import subprocess
import tempfile

import grade
import media
import portrait_privacy
from portrait import verified


def boxes(w, h):
    yield 0, 0, w, h
    size = min(w, h)
    if max(w, h) > size * 1.15:
        steps = math.ceil((max(w, h)-size)/(.72*size))
        for i in range(steps+1):
            x, y = round(i*(w-size)/steps), round(i*(h-size)/steps)
            yield x, y, x+size, y+size


def overlap(a, b):
    x, y, r, s = a
    u, v, p, q = b
    common = max(0, min(r,p)-max(x,u))*max(0, min(s,q)-max(y,v))
    return common / max(1, (r-x)*(s-y)+(p-u)*(q-v)-common)


class Tracks:
    """Require reciprocal, unambiguous matches. Never propagate a missing mask."""
    def __init__(self):
        self.active = {}
        self.next_id = 1

    def update(self, t, faces, cut=False):
        if cut:
            self.active.clear()
        self.active = {k:v for k,v in self.active.items() if 0 <= t-v[0] <= 1}
        pairs = {}
        for i, (box, embedding) in enumerate(faces):
            for k, (last, old, ref) in self.active.items():
                same = float(embedding @ ref)
                iou = overlap(box, old)
                if same >= .62 or (t-last < .15 and iou > .35 and same >= .25):
                    pairs[i,k] = same + .25*iou
        result = []
        for i, (box, embedding) in enumerate(faces):
            options = sorted(((score, k) for (idx,k),score in pairs.items() if idx == i),
                             reverse=True)
            status = "new"
            key = None
            if options:
                best, candidate = options[0]
                rival = max((s for (idx,k),s in pairs.items() if k == candidate and idx != i),
                            default=-1)
                if best-rival >= .08 and (len(options)==1 or best-options[1][0] >= .08):
                    key = candidate
                    status = "continued" if t-self.active[key][0] <= .15 else "reacquired"
                else:
                    status = "ambiguous"
            # Bridge only a brief single-subject gap. Never learn from geometry alone.
            if not options and len(faces) == len(self.active) == 1:
                candidate, (last, old, _) = next(iter(self.active.items()))
                if t-last <= .05 and overlap(box,old) > .65:
                    result.append((candidate,"position_only"))
                    continue
            if key is None:
                key = self.next_id
                self.next_id += 1
            self.active[key] = (t, box, embedding.copy())
            result.append((key,status))
        return result


def frames(path, limit, blocks=None):
    if path.suffix.lower() in media.IMAGE | {".heif"}:
        from PIL import Image, ImageOps
        import numpy as np
        if path.suffix.lower() in (".heic", ".heif"):
            import pillow_heif
            pillow_heif.register_heif_opener()
        with Image.open(path) as src:
            picture = ImageOps.exif_transpose(src).convert("RGB")
            picture.thumbnail((limit,limit))
            yield 0., np.asarray(picture)
        return
    import numpy as np
    stream = next((x for x in media.probe(path)["tracks"] if x["codec_type"]=="video"), None)
    if not stream:
        raise ValueError("expected video or photo")
    w,h = stream["width"], stream["height"]
    if stream["rotation"] % 180:
        w,h = h,w
    scale = min(1, limit/max(w,h))
    w,h = (max(2, round(x*scale/2)*2) for x in (w,h))
    chain = [f"scale={w}:{h}"]
    if blocks:
        chain.insert(0,"select='"+"+".join(f"between(n,{lo},{hi})" for lo,hi in blocks)+"'")
    if stream["hdr"]:
        chain.extend(grade.hdr_filters())
    # Read presentation timestamps from the same decode, including variable frame rates.
    import re
    chain += ["format=rgb24", "showinfo=checksum=0"]
    args = ["ffmpeg","-nostdin","-nostats","-xerror","-i",str(path),"-map",f"0:{stream['index']}",
            "-vf",",".join(chain),"-fps_mode","passthrough","-f","rawvideo","-"]
    with tempfile.TemporaryDirectory() as tmp, (Path(tmp)/"pts").open("wb") as output, \
            (Path(tmp)/"pts").open("rb") as log, subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=output) as proc:
        try:
            n = 0
            while raw := proc.stdout.read(w*h*3):
                if len(raw) != w*h*3:
                    raise ValueError("truncated video frame")
                while line := log.readline():
                    match = re.search(rb"Parsed_showinfo.*?n:\s*(\d+)\s+pts:.*?pts_time:([^ ]+)", line)
                    if match:
                        break
                if not line or int(match[1]) != n:
                    raise ValueError("missing frame time")
                yield float(match[2]), np.frombuffer(raw,np.uint8).reshape(h,w,3)
                n += 1
            if proc.wait() or not n:
                raise ValueError("video decoding failed")
        finally:
            if proc.poll() is None:
                proc.kill()


def coverage_count(ovals):
    import numpy as np
    return np.count_nonzero(ovals,axis=0) if ovals else None


def analyze(src, models, destination, limit=960, details=False, *, observe=None, forehead=False, on_frame=None):
    if not 320 <= limit <= 2160:
        raise ValueError("analysis size must be 320..2160")
    paths = {k: str(verified(models,k)) for k in ("landmarks","segments","matching")}
    try:
        import cv2
        import numpy as np
        import mediapipe as mp
    except ImportError as exc:
        raise ValueError("run portrait-doctor to check optional dependencies") from exc
    from portrait_cues import Picks, cues
    picks = Picks()
    digest = media.digest(src)
    v = mp.tasks.vision
    connections = v.FaceLandmarksConnections

    def image(arr):
        return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(arr))

    def locate(frame):
        h,w = frame.shape[:2]
        found = []
        for x,y,r,b in boxes(w,h):
            result = detector.detect(image(frame[y:b,x:r]))
            for face in result.face_landmarks:
                points = np.array([(x+p.x*(r-x), y+p.y*(b-y)) for p in face],np.float32)
                box = [int(z) for z in (*points.min(axis=0),*points.max(axis=0))]
                if any(overlap(box, prev[0]) > .4 for prev in found):
                    continue
                eye1 = points[[33,133]].mean(axis=0)
                eye2 = points[[362,263]].mean(axis=0)
                anchors = np.array([eye1,eye2,points[1],points[61],points[291]])
                row = np.r_[0,0,0,0,anchors.ravel(),1].astype(np.float32)
                aligned = recognizer.alignCrop(cv2.cvtColor(frame,cv2.COLOR_RGB2BGR), row)
                feature = recognizer.feature(aligned).flatten()
                feature /= max(np.linalg.norm(feature),1e-8)
                found.append((box,feature,points))
        return sorted(found,key=lambda item:item[0][0])

    def region(points, name, shape):
        edges = getattr(connections,"FACE_LANDMARKS_"+name)
        vertices = points[[e.start for e in edges]+[e.end for e in edges]]
        return cv2.fillConvexPoly(np.zeros(shape,np.uint8),
                                  cv2.convexHull(vertices.round().astype(np.int32)), 255)

    def contour(points, shape):
        if forehead:
            # Extend only the upper contour along the face axis. Segmentation
            # still clips it to facial skin and the other faces stay protected.
            axis = points[10]-points[152]
            length = max(float(np.linalg.norm(axis)), 1.)
            along = (points-points[10]) @ axis / (length*length)
            amount = np.clip(1+along/.27,0,1)
            points = points + .115*amount[:,None]*axis
        return region(points, "FACE_OVAL", shape)

    def skin(frame, points, oval, occupied):
        h,w = oval.shape
        x,y,bw,bh = cv2.boundingRect(oval)
        if not bw or not bh:
            return np.zeros_like(oval)
        margin = max(bw,bh)//2
        x0,y0 = max(0,x-margin),max(0,y-margin)
        x1,y1 = min(w,x+bw+margin),min(h,y+bh+margin)
        result = segmenter.segment(image(frame[y0:y1,x0:x1]))
        labels = result.category_mask.numpy_view().reshape(y1-y0,x1-x0)
        mask = np.zeros_like(oval)
        mask[y0:y1,x0:x1] = (labels == skin_index)*255
        mask[(oval==0)|(occupied>1)] = 0
        guard = np.zeros_like(oval)
        for part in ("LEFT_EYE","RIGHT_EYE","LEFT_EYEBROW","RIGHT_EYEBROW","LIPS"):
            guard |= region(points, part, oval.shape)
        pad = max(1,round(bw*(.012 if forehead else .035)))
        mask[cv2.dilate(guard,np.ones((2*pad+1,)*2,np.uint8))>0] = 0
        return mask

    with ExitStack() as stack:
        detector = stack.enter_context(v.FaceLandmarker.create_from_options(
            v.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=paths["landmarks"]),
                                    num_faces=6, min_face_detection_confidence=.42)))
        segmenter = stack.enter_context(v.ImageSegmenter.create_from_options(
            v.ImageSegmenterOptions(base_options=mp.tasks.BaseOptions(model_asset_path=paths["segments"]),
                                    output_category_mask=True,output_confidence_masks=False)))
        skin_index = segmenter.labels.index("face-skin")
        recognizer = cv2.FaceRecognizerSF.create(paths["matching"], "")
        tracker = Tracks()
        previous = None
        count = visible = 0
        destination.mkdir(mode=0o700,parents=True,exist_ok=False)
        portrait_privacy.mark(destination)
        report = stack.enter_context((destination/"frames.jsonl").open("x",encoding="utf8"))
        for t,frame in stack.enter_context(closing(frames(src,limit))):
            small = cv2.resize(frame,(32,18),interpolation=cv2.INTER_AREA)
            cut = previous is not None and cv2.absdiff(small,previous).mean() > 55
            previous = small
            faces = locate(frame)
            ovals = [contour(p,frame.shape[:2]) for _,_,p in faces]
            occupied = coverage_count(ovals)
            row = dict(frame=count,time=t,cut=bool(cut),size=list(frame.shape[1::-1]),faces=[])
            accepted = []
            for (box,feature,points),oval in zip(faces,ovals):
                mask = skin(frame,points,oval,occupied)
                ratio = float(np.count_nonzero(mask)/max(1,np.count_nonzero(oval)))
                if ratio > 0:
                    accepted.append((box,feature,points,oval,mask,ratio))
            row["rejected"] = len(faces)-len(accepted)
            tracks = tracker.update(t, [(a[0],a[1]) for a in accepted], cut)
            live = []
            for (box,feature,points,oval,mask,ratio),(key,state) in zip(accepted,tracks):
                item = dict(track=key,status=state,box=box,landmarks=len(points),
                            coverage=round(ratio,4),review=bool(state in ("ambiguous","reacquired","position_only")
                            or ratio < .25 or np.any((oval>0)&(occupied>1))))
                item["cues"] = cues(frame,box,points)
                if on_frame is not None:
                    live.append(dict(item,points=points,skin=mask))
                if observe is not None:
                    observe(item, feature, frame, mask)
                if details:
                    item["points"] = points.round().astype(int).tolist()
                    item["mask"] = f"{count:06d}-{key}.png"
                    (destination/item["mask"]).write_bytes(cv2.imencode(".png",mask)[1].tobytes())
                row["faces"].append(item)
            picks.add(row)
            if on_frame is not None:
                on_frame(row,frame,live)
            report.write(json.dumps(row)+"\n")
            count += 1
            visible += bool(accepted)
        if digest != media.digest(src):
            raise ValueError("source changed during analysis")
        summary = dict(sha256=digest,limit=limit,picks=picks.tracks,frames=count,visible=visible,tracks=tracker.next_id-1,
                       report=str(destination/"frames.jsonl"))
        report.flush()
        (destination/"summary.json").write_text(json.dumps(summary),encoding="utf8")
        return summary
