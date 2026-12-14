"""Read-only frame comparisons, display RGB measurements and reference look seeds."""
import math
from pathlib import Path
import subprocess
import tempfile
import uuid

import grade
import media
import project
from timeline import require


def measure(pixels):
    channels = [pixels[i::3] for i in range(3)]
    total = len(channels[0])
    means = [sum(ch) / total / 255 for ch in channels]
    spread = [math.sqrt(sum((x/255-m)**2 for x in ch) / total) for ch, m in zip(channels, means)]
    hist = [0]*256
    for r, g, b in zip(*channels):
        hist[round(.2126*r+.7152*g+.0722*b)] += 1
    quantiles = []
    for q in (.05, .5, .95):
        count = 0
        for i, freq in enumerate(hist):
            count += freq
            if count >= total*q:
                quantiles.append(i/255)
                break
    return dict(rgb_mean=means, rgb_sd=spread, luma_p05_p50_p95=quantiles,
                near_black=sum(hist[:3])/total, near_white=sum(hist[-3:])/total)


def match(source, reference):
    gains, lifts = [], []
    for m, r, sd, rs in zip(source["rgb_mean"], reference["rgb_mean"],
                            source["rgb_sd"], reference["rgb_sd"]):
        g = max(.7, min(1.4, (rs+.05)/(sd+.05)))
        gains.append(round(g, 6))
        lifts.append(round(max(-.22, min(.22, r-m*g)), 6))
    return {"gains": gains, "lift": lifts, "mix": .6}


def difference(a, b):
    return {"rgb_mean_delta": [round(y-x, 5) for x, y in zip(a["rgb_mean"], b["rgb_mean"])],
            "median_luma_delta": round(b["luma_p05_p50_p95"][1]-a["luma_p05_p50_p95"][1], 5)}


def still(path, asset, at, dest, work, layers, time):
    track = next((t for t in asset["tracks"] if t["codec_type"] == "video"), None)
    require(track, "sample needs a picture track")
    require(0 <= at < asset["duration"] or at == asset["duration"] == 0, "invalid sample time")
    vf = ["trim=end_frame=1", "setpts=PTS-STARTPTS"]
    if track["hdr"]:
        vf.extend(grade.hdr_filters())
    vf += ["scale=960:960:force_original_aspect_ratio=decrease:out_range=pc",
           "format=gbrap16le", "setsar=1"]
    if layers:
        vf.append(grade.graph(layers, work.parent, work, "look", time, rgb_only=True))
    vf.append("format=rgb24")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-filter_complex_threads", "2"]
    if at:
        cmd += ["-ss", str(at)]
    cmd.extend(["-i", path, "-filter_complex", f"[0:{track['index']}]" + ",".join(vf) + "[pic]",
                "-map", "[pic]", "-frames:v", "1", dest])
    result = subprocess.run(cmd, capture_output=True, cwd=work, timeout=180)
    if result.returncode or not dest.is_file():
        raise ValueError(result.stderr.decode(errors="replace")[-700:] or "no sample at this time")
    pixels = media.run("ffmpeg", "-v", "error", "-i", dest, "-vf", "scale=256:-1",
                       "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
    return measure(pixels)


def scopes(path):
    result = {}
    for label, filter_ in {
        "histogram": "format=gbrp,histogram=display_mode=stack",
        "waveform": "scale=out_color_matrix=bt709:out_range=tv,format=yuv444p,waveform=scale=ire",
        "vectorscope": "scale=out_color_matrix=bt709:out_range=tv,format=yuv444p,vectorscope=m=color3:g=green",
    }.items():
        target = path.with_name(path.stem+"-"+label+".png")
        media.run("ffmpeg", "-v", "error", "-i", path, "-vf", filter_, "-frames:v", "1", target)
        result[label] = str(target)
    return result


def analyze(p, folder, key, a):
    """Only individual source stills are accessible before proposal approval."""
    base = folder / "looks"
    require(not base.is_symlink(), "unsafe looks directory")
    out = base / uuid.uuid4().hex
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        def capture(name, asset_id, at, layers):
            path = out / f"{name}.png"
            metrics = still(project.source(p, asset_id), p["assets"][asset_id], at, path, work,
                            layers, a.time)
            return {"file": str(path), "metrics": metrics, "scopes": scopes(path)}

        original = capture("original", key, a.at, [])
        report = {"asset": key, "source_time": a.at, "original": original, "variants": []}
        if a.reference:
            ids = [x for x in p["assets"] if x.startswith(a.reference)]
            require(len(ids) == 1, "unknown or ambiguous reference")
            ref = capture("reference", ids[0], a.reference_at, [])
            report.update(reference=ref, reference_id=ids[0], reference_time=a.reference_at,
                          reference_delta=difference(original["metrics"], ref["metrics"]))
            suggested = [match(original["metrics"], ref["metrics"])]
            project.save(out / "suggested.json", suggested)
            report["suggested_preset"] = str(out / "suggested.json")
            a.look.append(out / "suggested.json")
        for i, preset in enumerate(a.look):
            layers = project.read(preset)
            require(isinstance(layers, list) and layers, "expected an array of grading layers")
            validated = [grade.normalize(item, lambda t: grade.value(t, 0, 86400)) for item in layers]
            variant = capture(f"look{i}", key, a.at, validated)
            before, after = original["metrics"], variant["metrics"]
            variant.update(preset=layers, delta=difference(before, after), warnings=[])
            if a.reference:
                variant["remaining_delta"] = difference(after, ref["metrics"])
            for field in ("near_white", "near_black"):
                if after[field] - before[field] > .02:
                    variant["warnings"].append(f"{field} area increased by over two percentage points")
            report["variants"].append(variant)
        report["report"] = str(out / "report.json")
        project.save(out / "report.json", report)
        return report


def change_check(clips, left, right, fps):
    """Label evidence, without assuming a sampled interval contains a cut."""
    if right == left+1 and any(right in (c["first"],c["stop"]) for c in clips):
        return "large color change, verify intended cut"
    for c in clips:
        if c["first"] <= left < right < c["stop"]:
            if c["fade_out"] and right >= c["stop"]-max(1,round(c["fade_out"]*fps)):
                return "large color change during planned fade-out, verify transition"
            if c["fade_in"] and left < c["first"]+max(1,round(c["fade_in"]*fps)):
                return "large color change during planned fade-in, verify transition"
    if right == left+1:
        return "large color change between adjacent frames"
    return "large color change across samples, inspect interval"


def audit(p, folder, render_id, times):
    """Sample a verified render around cuts, preserving the findings for Astra."""
    from fractions import Fraction
    from timeline import compile_plan

    candidates = [k for k in p.get("renders", {}) if k.startswith(render_id)]
    require(render_id and len(candidates) == 1, "choose one render ID from status")
    task = p["renders"][candidates[0]]
    require(task["status"] == "done", "unfinished render")
    outputs = folder / "outputs"
    path = outputs / task["file"]
    require(not outputs.is_symlink() and path.resolve().parent == outputs and not path.is_symlink(),
            "unsafe render path")
    digest = media.digest(path)
    if task.get("sha256"):
        require(task["sha256"] == digest, "changed render")
    asset = media.probe(path)
    draft = p["timelines"][task["spec"]["timeline"]]
    fps = float(Fraction(str(draft["fps"])))
    count = task["frames"]
    clips = []
    if draft["revision"] == p["active"]:
        clips = [n for n in compile_plan(p,draft)["clips"] if n.get("visual")]
    if not times:
        frames = {0, count//2, count-1}
        for clip in clips:
            for point in (clip["first"], clip["stop"]):
                frames.update((point-1, point))
        times = [frame/fps for frame in sorted(frames) if 0 <= frame < count]
    require(all(0 <= t < count/fps for t in times), "review time outside output")
    out = folder / "looks"
    require(not out.is_symlink(), "unsafe looks directory")
    out = out / uuid.uuid4().hex
    out.mkdir(parents=True)
    report = dict(render=candidates[0], sha256=digest, samples=[], warnings=[],
                  report=str(out / "audit.json"))
    previous = None
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for frame in sorted({int(t*fps+1e-6) for t in times}):
            name = out / f"frame-{frame}.png"
            at = frame/fps
            metrics = still(path, asset, max(0, at-.25/fps), name, Path(tmp), [], 0)
            item = dict(frame=frame, time=at, file=str(name), metrics=metrics)
            if previous:
                delta = difference(previous["metrics"], metrics)
                item["delta"] = delta
                if abs(delta["median_luma_delta"]) > .2 or max(map(abs, delta["rgb_mean_delta"])) > .25:
                    report["warnings"].append(dict(frames=[previous["frame"], frame],
                                                   check=change_check(clips,previous["frame"],frame,fps)))
            for key in ("near_black", "near_white"):
                if metrics[key] > .1:
                    report["warnings"].append(dict(frame=frame, check=key))
            report["samples"].append(item)
            previous = item
    if media.digest(path) != digest:
        raise ValueError("render changed during review")
    project.save(out / "audit.json", report)
    return report
