"""Portable project directories. Only explicitly indexed media and LUTs are copied."""
from copy import deepcopy
from pathlib import Path
import re
import shutil
import tempfile

import media
import portrait_privacy
import project
import timeline
from timeline import require


def rebase(p, folder):
    """Bind portable media to this copy, never fall back to the original machine."""
    for key, name in p.get("bundled", {}).items():
        require(re.fullmatch(r"[a-f0-9]{64}\.[a-z0-9]+", name) and name.startswith(key),
                "invalid bundled filename")
        root = folder.parent / "media"
        path = root / name
        require(not root.is_symlink() and not path.is_symlink(), "invalid bundled source")
        p["assets"][key]["paths"] = [str(path)]


def portable_state(p):
    if not p.get("bundled"):
        return p
    state = deepcopy(p)
    for key, name in state["bundled"].items():
        state["assets"][key]["paths"] = ["media/" + name]
    return state


def portrait_dependencies(p):
    dependencies = {}
    for digest, draft in p.get("timelines", {}).items():
        bindings = sorted({c["portrait"] for c in draft["clips"] if "portrait" in c})
        if bindings:
            dependencies[digest] = bindings
    return dependencies


def required_luts(draft):
    groups = [draft.get("grade", []), *draft.get("asset_grades", {}).values(),
              *draft.get("scene_grades", {}).values(), *(c.get("grade", []) for c in draft["clips"])]
    return {layer["lut"] for group in groups for layer in group if "lut" in layer}


def export_state(p):
    state = deepcopy(p)
    state.pop("root", None)
    state["tasks"] = {}
    state["bundled"] = {}
    state["issues"] = [{"path": Path(i["path"]).name, "error": "unreadable at scan"}
                       for i in p["issues"]]
    # Keep creative history, omit machine-specific failed tasks and disposable evidence.
    state["renders"] = {}
    state["screenings"] = {}
    for n in state["notes"]:
        n.pop("task", None)
    return state


def media_name(key,asset):
    require(re.fullmatch("[0-9a-f]{64}", key), "invalid asset digest")
    suffix = Path(asset["paths"][0]).suffix.lower()
    require(suffix in media.MEDIA or (asset["kind"]=="font" and suffix in {".ttf",".otf",".ttc"}),
            "unsupported bundled suffix")
    return key+suffix


def pack(p, folder, destination, exclusions):
    require(p["stage"] != "scanning", "finish scanning before packing")
    require(isinstance(exclusions, dict), "expected digest to retrieval instructions")
    destination = destination.absolute()
    require(not destination.exists() and not destination.is_symlink(), "destination exists")
    require(destination.parent.is_dir(), "destination parent does not exist")
    require(not destination.resolve().is_relative_to(folder), "keep package outside project storage")
    if p.get("root"):
        require(not destination.resolve().is_relative_to(Path(p["root"]).resolve()),
                "keep package outside source directory")
    exclusions = dict(exclusions)
    for key,item in p["assets"].items():
        info = item.get("resource")
        if info and not info["portable"]:
            exclusions.setdefault(key,info["origin"]+" — "+info["terms"])
    state = export_state(p)
    manifest = {"files": {}, "excluded": exclusions, "missing": []}
    luts = set()
    for digest, draft in state.get("timelines", {}).items():
        require(timeline.fingerprint(draft) == digest, "damaged timeline")
        luts.update(required_luts(draft))
    manifest["portrait_dependencies"] = portrait_dependencies(state)
    require(exclusions.keys() <= (p["assets"].keys() | luts), "unknown excluded resource")
    for value in exclusions.values():
        project.required(value)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        staging = Path(tmp) / "bundle"
        target = staging / ".cutroom"
        target.mkdir(parents=True)
        (staging / "media").mkdir()

        def copy(src, rel, digest):
            if not src.is_file() or src.is_symlink() or portrait_privacy.private(src.resolve().parent):
                manifest["missing"].append(rel)
                return False
            dest = staging / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            require(media.digest(dest) == digest, f"checksum mismatch: {rel}")
            manifest["files"][rel] = digest
            return True

        for key, asset in state["assets"].items():
            name = media_name(key,asset)
            state["bundled"][key] = name
            if key in exclusions:
                continue
            try:
                src = project.source(p, key)
            except (OSError, ValueError):
                manifest["missing"].append("media/" + name)
                continue
            copy(src, "media/" + name, key)
        for digest in sorted(luts - exclusions.keys()):
            require(re.fullmatch("[0-9a-f]{64}", digest), "invalid LUT digest")
            require(not (folder/"luts").is_symlink(), "unsafe LUT directory")
            copy(folder/"luts"/(digest+".cube"), ".cutroom/luts/"+digest+".cube", digest)
        # Bundles include released masters, never automatically include draft previews.
        for delivery in p.get("deliveries", []):
            token = delivery["render_id"]
            task = p["renders"].get(token)
            if not task:
                manifest["missing"].append("delivery " + token)
                continue
            name = task["file"]
            require(re.fullmatch(r"final-r[0-9]+-[0-9a-f]{12}\.mp4", name), "invalid master name")
            require(not (folder/"outputs").is_symlink(), "unsafe output directory")
            if copy(folder/"outputs"/name, ".cutroom/outputs/"+name, delivery["sha256"]):
                state["renders"][token] = task
        state["bundle_exclusions"] = exclusions
        project.save(target/"state.json", portable_state(state))
        manifest["files"][".cutroom/state.json"] = media.digest(target/"state.json")
        manifest["archive_complete"] = not (manifest["missing"] or exclusions)
        manifest["complete"] = manifest["archive_complete"] and not manifest["portrait_dependencies"]
        project.save(staging/"manifest.json", manifest)
        require(not destination.exists(), "destination appeared while packing")
        staging.rename(destination)
    return dict(directory=str(destination), **manifest)
