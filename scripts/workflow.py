"""Revision-aware screening and handoff for the local Cutroom project."""
from fractions import Fraction
from pathlib import Path
import re
import subprocess
import time

import color_review
import media
import project
import timeline
from timeline import require


def one(items, prefix):
    keys = [k for k in items if k.startswith(prefix)]
    require(prefix and len(keys) == 1, "unknown or ambiguous ID")
    return keys[0]


def output(p, folder, prefix):
    key = one(p.get("renders", {}), prefix)
    task = p["renders"][key]
    require(task["status"] == "done", "unfinished render")
    digest = task["spec"]["timeline"]
    draft = p["timelines"][digest]
    require(timeline.fingerprint(draft) == digest, "timeline changed")
    directory = folder / "outputs"
    path = directory / task["file"]
    require(not directory.is_symlink() and path.parent == directory and not path.is_symlink(),
            "unsafe render path")
    require(path.is_file() and media.digest(path) == task.get("sha256"),
            "missing, changed or unverified render")
    return key, task, draft, path


def technical(path, plan):
    """Scan the complete output even for a local creative revision."""
    meta = media.probe(path)
    v = next(t for t in meta["tracks"] if t["codec_type"] == "video")
    a = next((t for t in meta["tracks"] if t["codec_type"] == "audio"), None)
    fps = float(Fraction(plan["fps"]))
    expected = plan["frames"]/fps
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", "-i", path,
            "-vf", "blackdetect=d=0.08:pix_th=0.08:pic_th=0.98"]
    alerts = list(plan["warnings"])
    check_motion = any(c["kind"] == "video" and c.get("visual") and not c["freeze"]
                       for c in plan["clips"])
    if check_motion:
        filters = media.run("ffmpeg", "-hide_banner", "-filters")
        if b" freezedetect " in filters:
            args[-1] += ",freezedetect=n=-60dB:d=1"
        else:
            alerts.append("freezedetect unavailable, check motion manually")
    if a:
        args.extend(["-af", "silencedetect=n=-50dB:d=0.4,volumedetect"])
        if abs(float(a.get("duration", 0))-expected) > 1/fps + .025:
            alerts.append("audio duration mismatch")
    elif any(c.get("audio") for c in plan["clips"]):
        alerts.append("expected audio missing")
    if abs(float(v.get("duration", 0))-expected) > 1/fps:
        alerts.append("video duration mismatch")
    proc = subprocess.run([*args, "-f", "null", "-"], capture_output=True, timeout=7200)
    log = proc.stderr.decode(errors="replace")
    require(proc.returncode == 0, log[-800:] or "decode failure")
    black = [[float(x), float(y)] for x, y in re.findall(
        r"black_start:([\d.e+-]+) black_end:([\d.e+-]+)", log)]
    edges = re.findall(r"freeze_(?:start|end): ([\d.e+-]+)", log)
    if len(edges) % 2:
        edges.append(str(expected))
    freezes = []
    for start, end in zip(edges[::2], edges[1::2]):
        for c in plan["clips"]:
            if c["kind"] != "video" or not c.get("visual") or c["freeze"]:
                continue
            lo = max(float(start), c.get("picture_first", c["first"])/fps)
            hi = min(float(end), c["stop"]/fps)
            if hi-lo >= 1:
                freezes.append(dict(clip=c["id"], start=lo, end=hi))
    if freezes:
        alerts.append("near-static video intervals, verify intended motion")
    silence = re.findall(r"silence_(?:start|end): ([\d.e+-]+)", log)
    if len(silence) % 2:
        silence.append(str(expected))
    silent = [[float(x), float(y)] for x, y in zip(silence[::2], silence[1::2])]
    levels = {k: float(x) for k, x in re.findall(r"(mean_volume|max_volume): ([-.\d]+) dB", log)}
    if black:
        alerts.append("near-black intervals")
    if silent:
        alerts.append("quiet intervals")
    if levels.get("max_volume", -99) >= -.1:
        alerts.append("peak close to full scale")
    if a and not levels:
        alerts.append("missing volume measurement")
    return dict(duration=expected, picture=[v["width"], v["height"]], audio=bool(a),
                levels_db=levels, black=black, silence=silent, freezes=freezes, warnings=alerts)


def screen(p, folder, prefix, times):
    key, task, draft, path = output(p, folder, prefix)
    plan = timeline.compile_plan(p, draft)
    technical_report = technical(path, plan)
    colors = color_review.audit(p, folder, key, times)
    report_dir = Path(colors["report"]).parent
    if technical_report["audio"]:
        media.run("ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "2",
                  "-ar", "24000", "-c:a", "pcm_s16le", report_dir / "listen.wav", timeout=7200)
    require(media.digest(path) == task["sha256"], "render changed during screening")
    screening = dict(sha256=task["sha256"], timeline=plan["digest"], technical=technical_report,
                     color_alerts=colors["warnings"], frames=[s["frame"] for s in colors["samples"]],
                     evidence=report_dir.name, created=time.time())
    p.setdefault("screenings", {})[key] = screening
    return dict(render_id=key, file=str(path), screening=screening, evidence=str(report_dir))


def verdict(p, folder, prefix, decision, notes):
    key, task, draft, path = output(p, folder, prefix)
    timeline.authorize(p, draft, task["spec"]["mode"] == "preview")
    check = p.get("screenings", {}).get(key)
    require(check and check["sha256"] == task["sha256"], "screen the current output first")
    timeline.fields(notes, "picture sound pacing findings warnings")
    for field in ("picture", "pacing"):
        project.required(notes.get(field))
    if check["technical"]["audio"]:
        project.required(notes.get("sound"))
    if check["technical"]["warnings"] or check["color_alerts"]:
        project.required(notes.get("warnings"))
    findings = notes.get("findings", [])
    require(isinstance(findings, list), "findings must be a list")
    for finding in findings:
        timeline.fields(finding, "at issue action")
        require(0 <= float(finding["at"]) < check["technical"]["duration"], "invalid finding time")
        for field in ("issue", "action"):
            project.required(finding[field])
    if decision == "revise":
        require(findings, "a revision requires a timestamped finding")
    record = dict(decision=decision, notes=notes, render_id=key, sha256=task["sha256"],
                  timeline=task["spec"]["timeline"], screening=check["created"], created=time.time())
    p.setdefault("reviews", []).append(record)
    return record


def coverage(plan, title):
    """Picture IDs and intersections over the whole visible caption."""
    lo, hi = title["first"], title["stop"]
    intervals = []
    for clip in plan["clips"]:
        start = clip.get("picture_first", clip["first"])
        if clip.get("visual") and start < hi and lo < clip["stop"]:
            intervals.append((clip["id"], max(lo, start), min(hi, clip["stop"])))
    return intervals


def compare(p, old, new, allowed):
    """Only sanctioned source objects may change. Resolve dependent events twice."""
    before, after = (timeline.compile_plan(p, x) for x in (old, new))
    require({k:v for k,v in old.items() if k != "clips"} ==
            {k:v for k,v in new.items() if k != "clips"}, "global changes require a separate edit")
    old_raw, new_raw = ({c["id"]: c for c in x["clips"]} for x in (old, new))
    require(allowed and allowed <= old_raw.keys() | new_raw.keys(), "unknown edit scope")
    require([k for k in old_raw if k not in allowed] == [k for k in new_raw if k not in allowed],
            "protected clip order or membership changed")
    prior, current = ({c["id"]: c for c in plan["clips"]} for plan in (before, after))
    changed, moved, attention = [], [], []
    fps = float(Fraction(after["fps"]))
    ranges = []
    for key in dict.fromkeys([*old_raw, *new_raw]):
        a, b = prior.get(key), current.get(key)
        overwritten = old_raw.get(key) != new_raw.get(key)
        if overwritten:
            require(key in allowed, f"protected clip changed: {key}")
            changed.append(dict(id=key, before=old_raw.get(key), after=new_raw.get(key)))
        shifted = a and b and a["first"] != b["first"]
        if shifted:
            moved.append(dict(id=key, frames=b["first"]-a["first"]))
        if key not in allowed and a and b and a.get("layers") != b.get("layers"):
            attention.append(f"{key}: dependent grade timing changed")
        if a and b and a["kind"] == "text" and not shifted:
            if coverage(before, a) != coverage(after, b):
                attention.append(f"{key}: locked title now covers a different picture interval")
                ranges.append([b["first"]/fps, b["stop"]/fps])
        if overwritten or shifted:
            if b and overwritten:
                ranges.append([max(0, b["first"]/fps-.5), min(after["frames"]/fps, b["stop"]/fps+.5)])
            for clip in (a, b):
                if clip:
                    for f in (clip["first"], clip["stop"]):
                        ranges.append([max(0, f/fps-.5), min(after["frames"]/fps, f/fps+.5)])
    order_changed = list(old_raw) != list(new_raw)
    require(changed or order_changed, "no change")
    if order_changed:
        ranges.append([0, after["frames"]/fps])
        attention.append("layer order or membership changed")
    if "loudness" in after:
        ranges.append([0, after["frames"]/fps])
        attention.append("master loudness may change throughout the mix")
    for clip in current.values():
        trigger = clip.get("mix", {}).get("duck")
        if trigger and (trigger in allowed or any(m["id"] == trigger for m in moved)):
            ranges.append([clip["first"]/fps, clip["stop"]/fps])
            attention.append(f"{clip['id']}: review ducking driven by {trigger}")
    attention.extend(after["warnings"])
    merged = []
    for lo, hi in sorted(ranges):
        if lo >= hi:
            continue
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(hi, merged[-1][1])
        else:
            merged.append([lo, hi])
    return dict(changed=changed, moved=moved, review_ranges=merged, attention=attention,
                frame_delta=after["frames"]-before["frames"], order_changed=order_changed)


def revise(p, folder, prefix, new, allowed, feedback, resolution):
    key, task, old, path = output(p, folder, prefix)
    timeline.authorize(p, old, False)
    timeline.authorize(p, new, False)
    diff = compare(p, old, new, set(allowed))
    if diff["attention"] and not (resolution or "").strip():
        return dict(saved=False, diff=diff, next="resolve conflicts and record --resolution")
    digest = timeline.fingerprint(new)
    p["timelines"][digest] = new
    change = dict(base_render=key, base=task["spec"]["timeline"], timeline=digest,
                  feedback=project.required(feedback), allowed=allowed, diff=diff,
                  resolution=resolution, created=time.time())
    p.setdefault("changes", []).append(change)
    return dict(saved=True, **change)


def latest_revision(p):
    return next((c for c in reversed(p.get("changes", []))
                 if p["timelines"][c["timeline"]]["revision"] == p["active"]), None)


def deliver(p, folder, prefix, historical=False):
    key, task, draft, path = output(p, folder, prefix)
    timeline.authorize(p, draft, False)
    require(task["spec"]["mode"] == "final", "render a full-quality file first")
    check = p.get("screenings", {}).get(key)
    last = next((r for r in reversed(p.get("reviews", [])) if r["render_id"] == key), None)
    require(check and last and last["decision"] == "pass" and
            last["screening"] == check["created"] and last["sha256"] == task["sha256"],
            "screen and pass this exact final render first")
    change = latest_revision(p)
    against = change["timeline"] if change and change["timeline"] != task["spec"]["timeline"] else None
    require(not against or historical,
            f"latest saved revision is {against}, use --historical to select this older edit")
    for n in p.get("deliveries", []):
        if n["render_id"] == key and n["review"] == last and n.get("historical_against") == against:
            return dict(file=str(path), **n)
    record = dict(render_id=key, timeline=task["spec"]["timeline"], sha256=task["sha256"],
                  revision=draft["revision"], review=last, created=time.time())
    if against:
        record["historical_against"] = against
    p.setdefault("deliveries", []).append(record)
    return dict(file=str(path), **record)


def summary(p):
    result = {}
    for name in ("changes", "reviews", "deliveries"):
        if p.get(name):
            result[name] = p[name][-1]
    result["screened"] = list(p.get("screenings", {}))
    result["next"] = {"intake": "scan", "scanning": "resume scan", "analysis": "review sources",
                      "awaiting_confirmation": "wait for user"}.get(p["stage"], "prepare timeline")
    if p.get("bundle_exclusions"):
        result["excluded"] = p["bundle_exclusions"]
    if p["stage"] not in {"approved", "trial_only"}:
        return result
    for key, task in reversed(p.get("renders", {}).items()):
        digest = task["spec"]["timeline"]
        if p["timelines"][digest]["revision"] != p["active"]:
            continue
        result["latest_render"] = key
        if task["status"] != "done":
            result["retry_render"] = dict(timeline=digest,mode=task["spec"]["mode"],
                portraits=sorted({c["portrait"] for c in p["timelines"][digest]["clips"] if "portrait" in c}))
        result["next"] = "screen" if task["status"] == "done" else "retry render"
        check = p.get("screenings", {}).get(key)
        if check:
            result["next"] = "review evidence"
            result["evidence"] = check["evidence"]
            last = next((r for r in reversed(p.get("reviews", [])) if r["render_id"] == key), None)
            if last and last["screening"] == check["created"]:
                result["next"] = "revise" if last["decision"] == "revise" else (
                    "deliver" if task["spec"]["mode"] == "final" else "show preview")
                if any(d["render_id"] == key and d["review"] == last for d in p.get("deliveries", [])):
                    result["next"] = "delivered"
        if any(d["render_id"] == key for d in p.get("deliveries", [])) and not check:
            result["next"] = "archived delivery"
        change = latest_revision(p)
        if change and change["timeline"] != digest:
            result["next"] = "produce revision"
            result["pending_timeline"] = change["timeline"]
        break
    return result


def locate(p, folder, prefix, at, query):
    """Locate active objects and related source evidence without modifying the edit."""
    key, task, draft, path = output(p, folder, prefix)
    plan = timeline.compile_plan(p, draft)
    fps = float(Fraction(plan["fps"]))
    if at is not None:
        require(0 <= at < plan["frames"]/fps, "position outside output")
    matches = []
    for clip in plan["clips"]:
        if at is not None and not clip["first"] <= int(at*fps) < clip["stop"]:
            continue
        start = clip.get("src", 0)
        end = start if clip.get("freeze") else start+clip["length"]*clip.get("speed", 1)
        notes = [n for n in p["notes"] if n["asset"] == clip.get("asset") and (
            clip["kind"] == "image" or
            (n["start"] <= start < n["end"] if clip.get("freeze") else
             n["start"] < end and n["end"] > start))]
        if query and not any(query.casefold() in s.casefold() for s in
                             [clip["id"], clip.get("text",""), *(n["text"] for n in notes)]):
            continue
        matches.append(dict(id=clip["id"], kind=clip["kind"], first=clip["first"],
                            stop=clip["stop"], asset=clip.get("asset"), text=clip.get("text"),
                            notes=notes))
    return dict(render_id=key, timeline=plan["digest"], fps=plan["fps"], matches=matches)
