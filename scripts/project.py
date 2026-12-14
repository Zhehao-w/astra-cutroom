"""Single-writer project state. Only validated outputs can become cache hits."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager

import media
import portrait_privacy


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def lock(folder):
    with (folder / "lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def new(brief):
    return dict(schema=1, brief=required(brief), stage="intake", assets={}, tasks={},
                notes=[], plans=[], events=[], issues=[], active=None)


def required(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected nonempty text")
    return value.strip()


def source(p, key):
    if key not in p["assets"]:
        raise ValueError("unknown asset ID")
    for name in p["assets"][key]["paths"]:
        path = Path(name)
        if path.is_file() and not portrait_privacy.private(path.resolve().parent) and media.digest(path) == key:
            return path
    raise ValueError(f"missing or changed source {key}, rescan")


def scan(p, root, folder, checkpoint):
    root = root.resolve(strict=True)
    if not root.is_dir() or folder in (root, *root.parents):
        raise ValueError("choose a media directory outside .cutroom")
    if portrait_privacy.private(root):
        raise ValueError("choose a source outside private portrait directories")
    if any((parent/".cutroom-library").exists() for parent in (root,*root.parents)):
        raise ValueError("select library entries with resource use")
    assets = {k:dict(v,paths=list(v["paths"])) for k,v in p["assets"].items() if "resource" in v}
    issues = []
    tool = media.version("ffprobe")
    # Never leave an approval active if a replacement scan gets interrupted.
    p["scan_target"] = str(root)
    if p["stage"] != "scanning":
        p["before_scan"] = p["stage"]
    p["stage"] = "scanning"
    partial = p.setdefault("scanned", {})
    checkpoint()
    def fail(error):
        raise error
    for directory, dirs, files in os.walk(root, onerror=fail):
        if portrait_privacy.marked(Path(directory)) or (Path(directory)/".cutroom-library").exists():
            dirs.clear()
            continue
        dirs[:] = sorted(x for x in dirs if x not in {".git", ".cutroom", ".venv"})
        for name in sorted(files):
            path = Path(directory) / name
            if path.suffix.lower() not in media.MEDIA or path.is_symlink():
                continue
            try:
                if not path.is_file():
                    raise ValueError("not a regular file")
                key = media.digest(path)
                if key not in assets:
                    entry = partial.get(key, p["assets"].get(key))
                    if not entry or entry.get("tool") != tool:
                        entry = dict(media.probe(path), tool=tool)
                        partial[key] = entry
                        checkpoint()
                    assets[key] = dict(entry, paths=[])
                    if key in p.get("resource_history",{}):
                        assets[key]["resource"] = p["resource_history"][key]
                if str(path) not in assets[key]["paths"]:
                    assets[key]["paths"].append(str(path))
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                issues.append(dict(path=str(path), error=str(error)))
    old = p.pop("before_scan")
    p.pop("scanned")
    p.pop("scan_target")
    changed = set(assets) != set(p["assets"])
    if changed or issues != p["issues"]:
        p["active"] = None
        old = "analysis"
    p.pop("bundled", None)
    p.update(stage=old if assets else "intake", root=str(root), assets=assets, issues=issues)
    return {"assets": assets, "issues": issues, "stage": p["stage"]}


def cache_dir(folder):
    cache = folder / "cache"
    if cache.is_symlink() or cache.resolve().parent != folder:
        raise ValueError("unsafe cache directory")
    cache.mkdir(exist_ok=True)
    return cache


def inspect(p, folder, key, options, checkpoint):
    path = source(p, key)
    tool = media.version("ffmpeg")
    audio = options["mode"] == "audio"
    spec = {"source": key, "tool": tool, "recipe": 3 if audio else 2, **options}
    uid = hashlib.sha256(json.dumps(spec, sort_keys=True, allow_nan=False).encode()).hexdigest()
    dest = cache_dir(folder) / (uid + (".wav" if audio else ".png"))
    task = p["tasks"].get(uid, {})
    if dest.is_symlink():
        raise ValueError("unsafe cache entry")
    if task.get("status") == "done" and dest.is_file() and media.digest(dest) == task["hash"]:
        task["used"] = time.time()
        return dict(task["result"], file=str(dest), reused=True)
    task = p["tasks"][uid] = dict(spec=spec, status="running")
    checkpoint()
    temp = dest.with_name(uid + ".part" + dest.suffix)
    try:
        temp.unlink(missing_ok=True)
        result = media.inspect(path, p["assets"][key], options, temp)
        media.run("ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", temp,
                  "-f", "null", "-", timeout=600)
        if media.digest(path) != key:
            raise ValueError("source changed during extraction")
        task.update(hash=media.digest(temp), result=result, used=time.time())
        os.replace(temp, dest)
        task["status"] = "done"
        return dict(result, file=str(dest), reused=False)
    except Exception as error:
        task.update(status="failed", error=str(error))
        raise
    finally:
        temp.unlink(missing_ok=True)
        checkpoint()


def clean(p, folder, limit, apply):
    if limit < 0:
        raise ValueError("negative cache budget")
    candidates = []
    for f in cache_dir(folder).iterdir():
        if f.is_symlink() or not re.fullmatch(r"[a-f0-9]{64}(\.part)?\.(wav|png)", f.name):
            continue
        task = p["tasks"].get(f.name[:64])
        if task and f.is_file():
            candidates.append((task.get("used", 0), f, f.stat().st_size))
    total = sum(x[2] for x in candidates)
    remaining, removed = total, []
    for _, f, size in sorted(candidates):
        if remaining <= limit * 1024**2:
            break
        if apply:
            f.unlink()
            if ".part." not in f.name:
                p["tasks"][f.name[:64]]["status"] = "evicted"
        removed.append(f.name)
        remaining -= size
    return dict(applied=apply, bytes_before=total, projected_bytes=remaining, files=removed)


def note(p, key, start, end, text, kind):
    source(p, key)
    start, end = media.interval(p["assets"][key], start, end)
    item = dict(id=uuid.uuid4().hex, asset=key, start=start, end=end,
                text=required(text), kind=kind)
    p["notes"].append(item)
    return item


def propose(p, draft):
    if p["stage"] == "scanning" or not p["assets"]:
        raise ValueError("finish intake first")
    for key in p["assets"]:
        source(p, key)
    known = {n["id"]: n for n in p["notes"] if n["asset"] in p["assets"]}
    reviewed = {n["asset"] for n in known.values() if n["kind"] == "observation"}
    if set(p["assets"]) - reviewed:
        raise ValueError("record observations for every asset first")
    shots = draft["shots"]
    if not isinstance(shots, list) or not shots:
        raise ValueError("key shots required")
    for shot in shots:
        if shot["note"] not in known:
            raise ValueError("unknown or stale evidence")
        if known[shot["note"]]["kind"] == "idea":
            raise ValueError("use observation or transcript as evidence")
        required(shot["reason"])
    for field in ("idea", "rhythm", "sound"):
        required(draft[field])
    if p["issues"]:
        required(draft.get("limitations"))
    rev = len(p["plans"]) + 1
    plan = dict(revision=rev, draft=draft, sources=sorted(p["assets"]))
    p["plans"].append(plan)
    p.update(stage="awaiting_confirmation", active=rev)
    return plan


def decide(p, rev, action, feedback, scope):
    if p["active"] != rev or p["stage"] not in {"awaiting_confirmation", "trial_only"}:
        raise ValueError("no matching pending proposal")
    for key in p["plans"][rev-1]["sources"]:
        source(p, key)
    if action == "trial":
        required(scope)
    event = dict(revision=rev, action=action, feedback=required(feedback),
                 scope=scope if action == "trial" else None)
    p["events"].append(event)
    p["stage"] = {"trial": "trial_only", "approve": "approved",
                  "revise": "analysis"}[action]
    if action == "revise":
        p["active"] = None
    return dict(stage=p["stage"], event=event)


def review(p, folder, checkpoint):
    """Rebuild evidence from the original sources even after cache eviction."""
    if not p["active"] or p["stage"] == "scanning":
        raise ValueError("no active proposal")
    plan = p["plans"][p["active"]-1]
    notes = {n["id"]: n for n in p["notes"]}
    evidence = []
    for shot in plan["draft"]["shots"]:
        n = notes[shot["note"]]
        key = n["asset"]
        if p["assets"][key]["kind"]=="font":
            evidence.append(dict(note=n,reason=shot["reason"],font=p["assets"][key]["resource"]))
            continue
        audio = p["assets"][key]["kind"] == "audio"
        start = n["start"] if audio else (n["start"] + n["end"]) / 2
        opts = dict(mode="audio" if audio else "sheet", start=start, end=n["end"],
                    count=None if audio else 1)
        item = inspect(p, folder, key, opts, checkpoint)
        evidence.append(dict(note=n, reason=shot["reason"], media=item))
    return dict(plan=plan, stage=p["stage"], evidence=evidence)


def transcript(p, key, segments):
    """Ingest time-coded text from Astra, a provided transcript or a local ASR."""
    source(p, key)
    if not any(t["codec_type"] == "audio" for t in p["assets"][key]["tracks"]):
        raise ValueError("no audio track")
    if not isinstance(segments, list) or not segments:
        raise ValueError("expected nonempty list of segments")
    pending = []
    for row in segments:
        start, end = media.interval(p["assets"][key], row["start"], row["end"])
        pending.append(dict(id=uuid.uuid4().hex, asset=key, start=start, end=end,
                            text=required(row["text"]), kind="transcript"))
    p["notes"].extend(pending)
    return pending


def transcribe(p, folder, key, model, language, start, end, checkpoint):
    """Optional installed whisper.cpp. Keep unreviewed text separate from observations."""
    import shutil
    model = model.resolve(strict=True)
    if not model.is_file():
        raise ValueError("expected a local whisper.cpp model file")
    audio = inspect(p, folder, key, dict(mode="audio", start=start, end=end, count=None), checkpoint)
    if float(audio["analysis_copy_db"]["max_volume"]) <= -90:
        return {"segments": [], "skipped": "digital silence"}
    binary = shutil.which("whisper-cli")
    if not binary:
        raise ValueError("whisper-cli unavailable, use transcript to import timed text")
    spec = dict(source=key, model=media.digest(model), engine=media.digest(Path(binary)),
                language=language, mode="transcribe", start=start, end=end, recipe=2)
    uid = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
    task = p["tasks"].get(uid, {})
    if task.get("status") == "done":
        return {"segments": task["segments"], "reused": True}
    task = p["tasks"][uid] = dict(spec=spec, status="running")
    checkpoint()
    try:
        with tempfile.TemporaryDirectory(dir=folder) as work:
            prefix = Path(work) / "words"
            media.run(binary, "-m", model, "-l", language, "-f", audio["file"],
                      "-oj", "-of", prefix, timeout=7200)
            rows = read(prefix.with_suffix(".json"))["transcription"]
        limit = p["assets"][key]["duration"] if end is None else end
        segments = []
        for r in rows:
            lo = start + r["offsets"]["from"] / 1000
            hi = min(limit, start + r["offsets"]["to"] / 1000)
            if not start <= lo < hi:
                raise ValueError("invalid ASR timing, review the source audio")
            if r["text"].strip():
                segments.append({"start": lo, "end": hi, "text": r["text"]})
        notes = transcript(p, key, segments) if segments else []
        for n in notes:
            n.update(task=uid, unverified=True)
        task.update(status="done", segments=notes)
        return {"segments": notes, "reused": False}
    except Exception as error:
        task.update(status="failed", error=str(error))
        raise
    finally:
        checkpoint()
