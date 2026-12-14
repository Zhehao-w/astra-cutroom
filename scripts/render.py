"""Fixed FFmpeg graph vocabulary. User paths and title strings stay out of filters."""
from fractions import Fraction
import math
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

import grade
import effects
import media
import project
import portrait_ranges
import timeline


def atempo(rate):
    if rate < .5:
        return f"atempo=0.5,atempo={rate*2}"
    if rate > 2:
        return f"atempo=2,atempo={rate/2}"
    return f"atempo={rate}" if rate != 1 else "anull"


def visual(n, track, w, h, fps, work, prefix):
    x, y, bw, bh = n["box"]
    width, height = int(bw*w/2)*2, int(bh*h/2)*2
    first = n.get("picture_first", n["first"])
    count = n["stop"] - first
    steps = ["setpts=PTS-STARTPTS"]
    layers = n["layers"]
    if track["hdr"]:
        steps.extend(grade.hdr_filters())
    fx = n.get("picture", {})
    steps.extend(effects.repair(fx))
    scale = f"scale={width}:{height}:"
    if "cover" in fx:
        steps.append(effects.cover(fx["cover"],width,height,n["speed"]))
    else:
        scale += "force_original_aspect_ratio=decrease:force_divisible_by=2:"
    if layers:
        steps += [scale+"out_range=pc", "format=gbrap16le", "setsar=1"]
    else:
        steps += [scale+"out_color_matrix=bt709:out_range=tv", "format=yuva444p", "setsar=1"]
    pad = f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black@0"
    if not layers:
        steps.append(pad)
    if layers and n["zoom"] != 1:
        steps.append(pad)
    if n["zoom"] != 1:
        steps += [f"zoompan=z='1+{n['zoom']-1}*on/{max(1,count-1)}':x='iw/2-iw/zoom/2':"
                  f"y='ih/2-ih/zoom/2':d={count}:s={width}x{height}:fps={fps}"]
    elif n["kind"] == "image" or n["freeze"]:
        steps += ["trim=end_frame=1", "loop=loop=-1:size=1:start=0",
                  f"settb=expr=1/({fps})", "setpts=N"]
    else:
        # Allow a final source frame to span its normal output interval only.
        try:
            rate = Fraction(track["avg_frame_rate"]) or Fraction(fps)
        except (KeyError, ValueError, ZeroDivisionError):
            rate = Fraction(fps)
        pad_frames = 1 + math.ceil(float(Fraction(fps)/rate) / n["speed"])
        steps += ["settb=AVTB", f"setpts=PTS/{n['speed']}", f"fps={fps}:round=near",
                  f"tpad=stop_mode=clone:stop={pad_frames}"]
    steps += [f"trim=end_frame={count}", f"settb=expr=1/({fps})", "setpts=N"]
    if layers:
        steps.extend([grade.graph(layers, work.parent, work, prefix, first/float(Fraction(fps))),
                      "scale=out_color_matrix=bt709:out_range=tv", "format=yuva444p", pad])
    steps.append("format=yuva444p")
    if (n["brightness"], n["contrast"], n["saturation"]) != (0, 1, 1):
        steps += [f"eq=brightness={n['brightness']}:contrast={n['contrast']}:saturation={n['saturation']}"]
    steps.extend(effects.composite(fx, prefix, width, height, fps, count))
    for side in ("in", "out"):
        length = n["fade_"+side]
        if length:
            frames = max(1, round(length*float(Fraction(fps))))
            start = 0 if side == "in" else max(0, count-frames)
            steps += [f"fade=t={side}:s={start}:n={frames}:alpha=1"]
    steps += [f"setpts=PTS+{first}"]
    if "motion" in n:
        clock = f"(t-{n['first']/float(Fraction(fps))})"
        px, py = (effects.position(n["motion"], axis, clock) for axis in (1,2))
        return ",".join(steps), f"'W*{px}-w/2'", f"'H*{py}-h/2'"
    return ",".join(steps), int(x*w), int(y*h)


def sound(n):
    steps = ["aresample=48000:first_pts=0",
             "aformat=sample_fmts=fltp:channel_layouts=stereo",
             f"atrim=end_sample={round(n['length']*n['speed']*48000)}",
             atempo(n["speed"]), *effects.audio(n.get("mix", {})), f"volume={n['gain']}", f"apad=whole_len={n['samples']}",
             f"atrim=end_sample={n['samples']}"]
    for side in ("in", "out"):
        d = n["fade_"+side]
        if d:
            start = 0 if side == "in" else max(0, n["length"]-d)
            steps.append(f"afade=t={side}:st={start:.9f}:d={d:.9f}")
    steps.append(f"adelay={n['sample']}S:all=1")
    return ",".join(steps)


def title_font(titles, work):
    if not any(ord(c) >= 0x3000 for _, n in titles for c in n["text"]):
        return ""
    fonts = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc",
             Path("/System/Library/Fonts/PingFang.ttc"),
             Path("/System/Library/Fonts/STHeiti Medium.ttc")]
    if shutil.which("fc-list"):
        paths = media.run("fc-list", ":lang=zh-cn", "-f", "%{file}\n").decode(errors="replace")
        fonts.extend(sorted(map(Path, paths.splitlines()),
                            key=lambda path: ("NotoSansCJK-Regular" not in path.name, path.name)))
    for src in fonts:
        if src.is_file():
            shutil.copyfile(src, work / "cjk.font")
            return "fontfile=cjk.font:"
    raise ValueError("Chinese text requires a local CJK font, check doctor")


def measure_titles(titles, paths, work, w, h):
    """Use the actual drawtext build and fonts, including explicit newlines."""
    if not titles:
        return {}, []
    border = max(1, h//540)
    styles, fonts = {}, {}
    default_font = title_font([(i,n) for i,n in titles if "font" not in n], work)
    for i, n in titles:
        font = default_font
        if "font" in n:
            key = n["font"]
            if key not in fonts:
                fonts[key] = f"title{i}.font"
                shutil.copyfile(paths[key], work/fonts[key])
            font = f"fontfile={fonts[key]}:"
        name = f"title{i}.txt"
        (work / name).write_text(n["text"], encoding="utf-8")
        styles[i] = (f"drawtext={font}textfile={name}:expansion=none:fontcolor=0x{n['color']}:"
                     f"fontsize={max(1,round(h*n['size']))}:borderw={border}")
    overflow = []
    for start in range(0, len(titles), 32):
        batch = titles[start:start+32]
        # y is evaluated once per frame. Each drawtext prints one width/height pair.
        filters = ",".join(styles[i] + ":y='print(text_w);print(text_h);0'" for i,_ in batch)
        result = subprocess.run(["ffmpeg", "-nostdin", "-nostats", "-v", "repeat+info",
                                 "-f", "lavfi", "-i", "color=s=16x16", "-frames:v", "1",
                                 "-vf", filters, "-f", "null", "-"],
                                cwd=work, capture_output=True, timeout=120)
        log = result.stderr.decode(errors="replace")
        sizes = re.findall(r"(?m)^(\d+)\.0+\r?$", log)
        if result.returncode or len(sizes) != 2*len(batch):
            raise ValueError("cannot measure drawtext bounds: " + log[-500:])
        for (_, n), width, height in zip(batch, sizes[::2], sizes[1::2]):
            top = int((h-int(height))*n["y"])
            if int(width)+2*border > w or top < border or top+int(height)+border > h:
                overflow.append(f"{n['id']} at {n['time']:.3f}s: title overflow "
                                f"({width}x{height} plus border in {w}x{h}), reflow or resize")
    return styles, overflow


def validate(p, draft):
    plan = timeline.compile_plan(p, draft)
    titles = [(i,n) for i,n in enumerate(plan["clips"]) if n["kind"] == "text"]
    if titles:
        fonts = {n["font"] for _, n in titles if "font" in n}
        paths = {key: project.source(p, key) for key in fonts}
        with tempfile.TemporaryDirectory() as tmp:
            _, warnings = measure_titles(titles, paths, Path(tmp), plan["width"], plan["height"])
            plan["warnings"].extend(warnings)
    return plan


def bind_portraits(plan, directories):
    expected = {n["portrait"]:n["asset"] for n in plan["clips"] if "portrait" in n}
    timeline.require(all(expected[n["portrait"]]==n["asset"] for n in plan["clips"] if "portrait" in n),
                     "portrait bound to multiple sources")
    bound = {}
    for directory in directories:
        movie = directory/"portrait.mkv"
        if movie.is_symlink() or not movie.is_file():
            raise ValueError("missing portrait master")
        digest = media.digest(movie)
        matches = [k for k,source in expected.items() if timeline.fingerprint([source,digest])==k]
        layout = None
        if not matches:
            summary = directory/"summary.json"
            timeline.require(summary.is_file() and not summary.is_symlink(),"missing portrait layout")
            layout = project.read(summary)["layout"]
            matches = [k for k,source in expected.items() if timeline.fingerprint([source,digest,layout])==k]
        if len(matches)!=1 or matches[0] in bound:
            raise ValueError("unexpected, duplicate or changed portrait master")
        bound[matches[0]] = movie.resolve(),layout
    if bound.keys()!=expected.keys():
        raise ValueError("supply --portrait DIRECTORY for each required master")
    return bound


def build(plan, assets, paths, work, preview, portraits=None):
    w, h, fps, frames = (plan[k] for k in ("width", "height", "fps", "frames"))
    samples = round(Fraction(frames * 48000, 1) / Fraction(fps))
    args, audio, titles = [], [], []
    graph = [f"color=c=black:s={w}x{h}:r={fps},trim=end_frame={frames},format=yuv444p[base]"]
    base = "base"
    idx = 0
    for i, n in enumerate(plan["clips"]):
        if n["kind"] == "text":
            titles.append((i, n))
            continue
        key = n["asset"]
        tracks = assets[key]["tracks"]
        master,layout = portraits[n["portrait"]] if "portrait" in n else (None,None)
        start = len(args)
        args += ["-threads", "2"]
        if n["src"]:
            args += ["-ss", f"{n['src']:.9f}"]
        if n["kind"] != "image" and not n["freeze"]:
            args += ["-t", f"{n['length']*n['speed']:.9f}"]
        options = args[start:]
        if layout:
            seek,count = portrait_ranges.offset(n,layout)
            args[start:] = ["-threads","2","-ss",f"{seek:.9f}","-t",f"{(count+.25)/layout['fps']:.9f}"]
        elif master:
            args[start:] = ["-threads","2","-ss",f"{n['video_src']:.9f}"]
            if not n["freeze"]:
                args += ["-t", f"{(n['length']-n['video_gap'])*n['speed']:.9f}"]
        args += ["-i", str(master or paths[key])]
        if n["visual"]:
            t = next(t for t in tracks if t["codec_type"] == "video")
            if master:
                t = dict(t,hdr=False,index=0)
            filters, x, y = visual(n, t, w, h, fps, work, f"grade{i}")
            if layout:
                filters = f"trim=end_frame={count},"+filters
            graph.append(f"[{idx}:{t['index']}]{filters}[v{i}]")
            graph.append(f"[{base}][v{i}]overlay=x={x}:y={y}:format=yuv444:eof_action=pass:"
                         f"repeatlast=0:enable='between(n,{n.get('picture_first', n['first'])},{n['stop']-1})'[b{i}]")
            base = f"b{i}"
        if n["audio"]:
            if master:
                idx += 1
                args += options + ["-i",str(paths[key])]
            t = next(t for t in tracks if t["codec_type"] == "audio")
            graph.append(f"[{idx}:{t['index']}]{sound(n)}[a{i}]")
            audio.append(f"[a{i}]")
        idx += 1
    styles, overflow = measure_titles(titles, paths, work, w, h)
    if overflow:
        raise ValueError(" | ".join(overflow))
    for i, n in titles:
        graph.append(f"[{base}]{styles[i]}:x=(w-text_w)/2:y=(h-text_h)*{n['y']}:"
                     f"enable='between(n,{n['first']},{n['stop']-1})'[b{i}]")
        base = f"b{i}"
    scale = ""
    if preview and max(w, h) > 960:
        scale = "scale=960:-2," if w >= h else "scale=-2:960,"
    graph.append(f"[{base}]{scale}format=yuv420p,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709[outv]")
    if audio:
        inputs = effects.duck(graph, plan["clips"], samples)
        master = ""
        if "loudness" in plan:
            master = f"loudnorm=I={plan['loudness']}:TP=-1.5:LRA=11,aresample=48000,"
        graph.append(inputs + f"amix=inputs={len(audio)}:duration=longest:normalize=0,"
                     f"{master}apad=whole_len={samples},atrim=end_sample={samples},"
                     "alimiter=limit=0.95:level=false:latency=true[outa]")
    (work / "graph.txt").write_text(";\n".join(graph), encoding="utf-8")
    args += ["-filter_complex_threads", "2", "-filter_complex_script", "graph.txt", "-map", "[outv]"]
    if audio:
        args += ["-map", "[outa]", "-c:a", "aac", "-b:a", "192k"]
    return args + ["-c:v", "libx264", "-threads", "4", "-preset", "veryfast" if preview else "medium",
                   "-crf", "24" if preview else "17", "-colorspace", "bt709", "-color_primaries",
                   "bt709", "-color_trc", "bt709", "-color_range", "tv", "-movflags", "+faststart"]


def execute(p, folder, draft, preview, checkpoint, directories=()):
    timeline.authorize(p, draft, preview)
    plan = timeline.compile_plan(p, draft)
    paths = {n["asset"]: None for n in plan["clips"] if "asset" in n}
    paths.update({n["font"]:None for n in plan["clips"] if "font" in n})
    for key in paths:
        paths[key] = project.source(p, key)
    mode = "preview" if preview else "final"
    token = uuid.uuid4().hex
    name = f"{mode}-r{plan['revision']}-{token[:12]}.mp4"
    out = folder / "outputs"
    if out.is_symlink():
        raise ValueError("invalid output directory")
    out.mkdir(exist_ok=True)
    task = {"spec": {"mode": mode, "timeline": plan["digest"], "tool": media.version("ffmpeg")},
            "status": "running", "file": name}
    p.setdefault("timelines", {})[plan["digest"]] = draft
    p.setdefault("renders", {})[token] = task
    checkpoint()
    try:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            work = Path(tmp)
            portraits = bind_portraits(plan,directories)
            args = build(plan, p["assets"], paths, work, preview, portraits)
            output = work / "out.mp4"
            result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args, output],
                                    cwd=work, capture_output=True)
            if result.returncode:
                raise ValueError(result.stderr.decode(errors="replace")[-1600:] or "render failed")
            meta = media.probe(output)
            video = next(t for t in meta["tracks"] if t["codec_type"] == "video")
            if any(video.get(tag) != "bt709" for tag in ("color_transfer", "color_primaries", "color_space")):
                raise ValueError("missing BT.709 output tags")
            require_audio = any(n.get("audio") for n in plan["clips"])
            if require_audio and not any(t["codec_type"] == "audio" for t in meta["tracks"]):
                raise ValueError("missing audio")
            media.run("ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", output,
                      "-f", "null", "-", timeout=7200)
            actual = int(media.run("ffprobe", "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "stream=nb_frames", "-of", "csv=p=0", output))
            if actual != plan["frames"]:
                raise ValueError(f"unexpected frame count {actual}, expected {plan['frames']}")
            for key, path in paths.items():
                if media.digest(path) != key:
                    raise ValueError("source changed during render")
            if portraits:
                bind_portraits(plan,directories)
            task["sha256"] = media.digest(output)
            os.replace(output, out / name)
        task.update(status="done", frames=actual)
        return dict(render_id=token, warnings=plan["warnings"], file=str(out/name), timeline=plan["digest"], frames=actual, mode=mode)
    except Exception as exc:
        task.update(status="failed", error=str(exc))
        raise
    finally:
        checkpoint()
