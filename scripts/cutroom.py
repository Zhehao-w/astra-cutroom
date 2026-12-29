"""Astra Cutroom — local editing and review CLI."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import bundle
import workflow
import color_review
import grade
import media
import project
import render
import timeline
import signals


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("-p", "--project", type=Path, default=Path.cwd())
    commands = root.add_subparsers(dest="command", required=True)
    import cloud
    cloud.register(commands.add_parser("cloud"))
    commands.add_parser("doctor").add_argument("--smoke",action="store_true")
    commands.add_parser("tools").add_argument("--check",action="store_true")
    import craft
    craft.register(commands.add_parser("craft"))
    import resources
    resources.register(commands.add_parser("resource"))
    import reference
    reference.register(commands.add_parser("reference"))
    cmd = commands.add_parser("portrait-doctor")
    cmd.add_argument("--models", type=Path)
    cmd.add_argument("--smoke", action="store_true")
    import profiles
    profiles.register(commands.add_parser("profile"))
    cmd = commands.add_parser("photos")
    cmd.add_argument("plan", type=Path)
    cmd.add_argument("directory", type=Path)
    cmd.add_argument("--models", type=Path)
    cmd = commands.add_parser("retouch")
    cmd.add_argument("photo", type=Path)
    cmd.add_argument("directory", type=Path)
    cmd.add_argument("--models", type=Path, required=True)
    cmd.add_argument("--face", type=int, action="append", required=True)
    cmd.add_argument("--look", type=Path, required=True)
    cmd.add_argument("--compare", action="store_true")
    cmd.add_argument("--size", type=int, default=1600)
    cmd = commands.add_parser("retouch-video")
    cmd.add_argument("--master", action="store_true")
    cmd.add_argument("--timeline", type=Path)
    cmd.add_argument("--clip", action="append")
    cmd.add_argument("--limit-mib", type=int)
    cmd.add_argument("source", type=Path)
    cmd.add_argument("directory", type=Path)
    cmd.add_argument("--analysis", type=Path, required=True)
    cmd.add_argument("--models", type=Path, required=True)
    cmd.add_argument("--face", type=int, action="append", required=True)
    cmd.add_argument("--look", type=Path, required=True)
    cmd = commands.add_parser("faces")
    cmd.add_argument("source", type=Path)
    cmd.add_argument("directory", type=Path)
    cmd.add_argument("--models", type=Path, required=True)
    cmd.add_argument("--size", type=int, default=960)
    cmd.add_argument("--details", action="store_true")
    cmd = commands.add_parser("track")
    cmd.add_argument("asset")
    cmd.add_argument("--box", type=float, nargs=4, required=True)
    cmd.add_argument("--start", type=float, default=0)
    cmd.add_argument("--duration", type=float, required=True)
    cmd.add_argument("--rate", type=float, default=6)
    cmd = commands.add_parser("sync")
    cmd.add_argument("asset")
    cmd.add_argument("target")
    cmd.add_argument("--duration", type=float, default=30)
    cmd = commands.add_parser("locate")
    cmd.add_argument("render_id")
    cmd.add_argument("--at", type=float)
    cmd.add_argument("--query")
    cmd = commands.add_parser("screen")
    cmd.add_argument("render_id")
    cmd.add_argument("--at", type=float, action="append")
    cmd = commands.add_parser("verdict")
    cmd.add_argument("render_id")
    cmd.add_argument("decision", choices=("pass", "revise"))
    cmd.add_argument("notes", type=Path)
    cmd = commands.add_parser("revise")
    cmd.add_argument("render_id")
    cmd.add_argument("timeline", type=Path)
    cmd.add_argument("--allow", action="append", required=True)
    cmd.add_argument("--feedback", required=True)
    cmd.add_argument("--resolution")
    cmd = commands.add_parser("produce")
    cmd.add_argument("digest")
    cmd.add_argument("--final", action="store_true")
    cmd = commands.add_parser("deliver")
    cmd.add_argument("render_id")
    cmd.add_argument("--historical", action="store_true")
    cmd = commands.add_parser("pack")
    cmd.add_argument("directory", type=Path)
    cmd.add_argument("--exclude", type=Path)
    cmd = commands.add_parser("color-check")
    cmd.add_argument("render_id")
    cmd.add_argument("--at", type=float, action="append")
    cmd = commands.add_parser("color")
    cmd.add_argument("asset")
    cmd.add_argument("--at", type=float, default=0)
    cmd.add_argument("--look", type=Path, action="append", default=[])
    cmd.add_argument("--time", type=float, default=0)
    cmd.add_argument("--reference")
    cmd.add_argument("--reference-at", type=float, default=0)
    commands.add_parser("lut-import").add_argument("file", type=Path)
    cmd = commands.add_parser("lut-create")
    cmd.add_argument("file", type=Path)
    cmd.add_argument("--size", type=int, choices=[17, 33, 65], default=33)
    commands.add_parser("review")
    commands.add_parser("timeline").add_argument("digest")
    cmd = commands.add_parser("transcript")
    cmd.add_argument("asset")
    cmd.add_argument("segments", type=Path)
    commands.add_parser("init").add_argument("brief")
    commands.add_parser("scan").add_argument("directory", type=Path)
    commands.add_parser("status").add_argument("--verify", action="store_true")
    for name in ("sheet", "audio", "note", "transcribe"):
        cmd = commands.add_parser(name)
        cmd.add_argument("asset", help="SHA-256 ID or unique prefix")
        cmd.add_argument("--start", type=float, default=0)
        cmd.add_argument("--end", type=float)
        if name == "transcribe":
            cmd.add_argument("--model", type=Path, required=True)
            cmd.add_argument("--language", default="auto")
        if name == "sheet":
            cmd.add_argument("--count", type=int, default=6)
        if name == "note":
            cmd.add_argument("text")
            cmd.add_argument("--kind", choices=["observation", "transcript", "idea"],
                             default="observation")
    commands.add_parser("search").add_argument("query", nargs="?", default="")
    cmd = commands.add_parser("propose")
    cmd.add_argument("draft",type=Path)
    cmd.add_argument("--library",type=Path)
    cmd = commands.add_parser("decide")
    cmd.add_argument("revision", type=int)
    cmd.add_argument("action", choices=["approve", "trial", "revise"])
    cmd.add_argument("feedback")
    cmd.add_argument("--scope")
    cmd.add_argument("--trial-plan", type=Path)
    for name in ("validate", "render"):
        cmd = commands.add_parser(name)
        cmd.add_argument("timeline", type=Path)
        if name == "render":
            cmd.add_argument("--final", action="store_true")
    for name in ("render","produce"):
        commands.choices[name].add_argument("--portrait",type=Path,action="append",default=[])
    cmd = commands.add_parser("clean")
    cmd.add_argument("--limit-mib", type=int, required=True)
    cmd.add_argument("--apply", action="store_true")
    commands.choices["tools"].set_defaults(registered=sorted(commands.choices))
    return root


def status(p, verify, folder=None):
    report = {k: p[k] for k in ("brief", "stage", "issues", "active", "events")}
    if p["stage"] == "scanning":
        report["resume_scan"] = p["scan_target"]
    elif p["active"]:
        report["proposal"] = p["plans"][p["active"]-1]
    report["assets"] = {}
    for key, item in p["assets"].items():
        report["assets"][key] = {k: item[k] for k in ("kind", "duration", "paths")}
        if "resource" in item:
            report["assets"][key]["resource"] = item["resource"]
        if verify:
            try:
                project.source(p, key)
            except (OSError, ValueError) as e:
                report["assets"][key]["error"] = str(e)
                report["needs_rescan"] = True
    report["portrait_dependencies"] = bundle.portrait_dependencies(p)
    if verify:
        damaged = {}
        for entry in p.get("deliveries", []):
            key = entry["render_id"]
            try:
                _, task, _, _ = workflow.output(p, folder, key)
                timeline.require(task["sha256"] == entry["sha256"], "delivery digest mismatch")
            except (KeyError, ValueError, OSError) as exc:
                damaged[key] = str(exc)
        report["damaged_deliveries"] = damaged
        report["timeline_requirements"] = {}
        checked = {}
        for digest, draft in p.get("timelines", {}).items():
            keys = {c[k] for c in draft["clips"] for k in ("font","asset") if k in c}
            missing = sorted(k for k in keys if k not in report["assets"] or "error" in report["assets"][k])
            luts = bundle.required_luts(draft)
            for lut in luts - checked.keys():
                path = folder/"luts"/(lut+".cube")
                checked[lut] = (len(lut) == 64 and all(ch in "0123456789abcdef" for ch in lut)
                                and not path.parent.is_symlink() and not path.is_symlink()
                                and path.is_file() and media.digest(path) == lut)
            report["timeline_requirements"][digest] = dict(
                missing_assets=missing, missing_luts=sorted(k for k in luts if not checked[k]),
                external_portraits=report["portrait_dependencies"].get(digest, []))
    report["retry"] = [t["spec"] for t in p["tasks"].values()
                       if t["status"] in ("failed", "running") and t["spec"]["source"] in p["assets"]]
    report["renders"] = p.get("renders", {})
    report["workflow"] = workflow.summary(p)
    return report


def dispatch(a, p, folder, checkpoint):
    if a.command=="craft":
        import craft
        return craft.dispatch(a,p)
    if a.command == "resource":
        import resources
        return resources.dispatch(a,p)
    cmd = a.command
    if cmd == "locate":
        return workflow.locate(p, folder, a.render_id, a.at, a.query)
    if cmd == "screen":
        return workflow.screen(p, folder, a.render_id, a.at)
    if cmd == "verdict":
        return workflow.verdict(p, folder, a.render_id, a.decision, project.read(a.notes))
    if cmd == "revise":
        return workflow.revise(p, folder, a.render_id, project.read(a.timeline),
                               a.allow, a.feedback, a.resolution)
    if cmd == "produce":
        digest = workflow.one(p.get("timelines", {}), a.digest)
        draft = p["timelines"][digest]
        timeline.require(timeline.fingerprint(draft) == digest, "damaged timeline")
        return render.execute(p, folder, draft, not a.final, checkpoint, a.portrait)
    if cmd == "deliver":
        return workflow.deliver(p, folder, a.render_id, a.historical)
    if cmd == "pack":
        return bundle.pack(p, folder, a.directory, project.read(a.exclude) if a.exclude else {})
    if cmd == "color-check":
        return color_review.audit(p, folder, a.render_id, a.at)
    if cmd == "lut-import":
        return grade.import_cube(folder, a.file)
    if cmd == "lut-create":
        layer = grade.normalize(project.read(a.file))
        return grade.store_cube(folder, grade.cube(layer, a.size))
    if cmd == "status":
        return status(p, a.verify, folder)
    if cmd == "scan":
        return project.scan(p, a.directory, folder, checkpoint)
    if cmd == "timeline":
        return p.get("timelines", {})[a.digest]
    if cmd == "review":
        return project.review(p, folder, checkpoint)
    if cmd == "clean":
        return project.clean(p, folder, a.limit_mib, a.apply)
    if cmd == "search":
        return [n for n in p["notes"] if n["asset"] in p["assets"]
                and a.query.casefold() in n["text"].casefold()]
    if cmd == "propose":
        import reference
        draft = project.read(a.draft)
        reference.resolve(p,draft,a.library)
        return project.propose(p,draft)
    if cmd == "decide":
        result = project.decide(p, a.revision, a.action, a.feedback, a.scope)
        if a.trial_plan:
            if a.action != "trial":
                raise ValueError("--trial-plan requires trial")
            plan = timeline.compile_plan(p, project.read(a.trial_plan))
            result["event"]["trial_hash"] = plan["digest"]
        return result
    if cmd in ("validate", "render"):
        draft = project.read(a.timeline)
        if cmd == "validate":
            return render.validate(p, draft)
        return render.execute(p, folder, draft, not a.final, checkpoint, a.portrait)
    keys = [k for k in p["assets"] if k.startswith(a.asset)]
    if len(keys) != 1 or not a.asset:
        raise ValueError("use a unique asset ID")
    key = keys[0]
    if cmd == "track":
        return signals.track(p, key, a)
    if cmd == "sync":
        targets = [k for k in p["assets"] if k.startswith(a.target)]
        timeline.require(a.target and len(targets) == 1 and targets[0] != key, "select a distinct target")
        return signals.sync(p, key, targets[0], a.duration)
    if cmd == "color":
        grade.value(a.time, 0, 86400)
        return color_review.analyze(p, folder, key, a)
    if cmd == "transcribe":
        return project.transcribe(p, folder, key, a.model, a.language, a.start, a.end, checkpoint)
    if cmd == "transcript":
        return project.transcript(p, key, project.read(a.segments))
    if cmd == "note":
        return project.note(p, key, a.start, a.end, a.text, a.kind)
    opts = dict(start=a.start, end=a.end, mode=cmd, count=getattr(a, "count", None))
    return project.inspect(p, folder, key, opts, checkpoint)


def main(a):
    if a.command=="cloud":
        import cloud
        return cloud.dispatch(a)
    if a.command=="tools":
        import toolbox
        return dict(commands=a.registered,extensions=toolbox.catalog(a.check))
    if a.command=="craft" and a.operation not in ("capture","apply") and not getattr(a,"review",None):
        import craft
        return craft.dispatch(a)
    if a.command=="reference":
        import reference
        return reference.dispatch(a)
    if a.command == "resource" and a.operation not in ("use","credits","detach"):
        import resources
        return resources.dispatch(a)
    if a.command == "photos":
        try:
            import photos
            return photos.batch(a)
        except ImportError as exc:
            raise ValueError("photos needs Pillow") from exc
    if a.command == "retouch-video":
        try:
            import video_retouch
            timeline.require(not a.clip or a.timeline,"--clip requires --timeline")
            if a.timeline:
                folder = a.project.resolve()/".cutroom"
                timeline.require(folder.is_dir() and not folder.is_symlink(),"expected project")
                with project.lock(folder):
                    p = project.read(folder/"state.json")
                    draft = project.read(a.timeline)
                    timeline.authorize(p,draft,False)
                    a.plan = timeline.compile_plan(p,draft)
            return video_retouch.preview(a)
        except ImportError as exc:
            raise ValueError("check portrait-doctor for optional dependencies") from exc
    if a.command == "retouch":
        try:
            import retouch
            return retouch.preview(a)
        except ImportError as exc:
            raise ValueError("check portrait-doctor for optional dependencies") from exc
    if a.command == "profile":
        import profiles
        return profiles.dispatch(a)
    if a.command == "faces":
        import face_analysis
        return face_analysis.analyze(a.source.resolve(), a.models, a.directory, a.size, a.details)
    if a.command == "portrait-doctor":
        import portrait
        return portrait.doctor(a.models,a.smoke)
    if a.command == "doctor":
        info = media.doctor()
        if a.smoke:
            info["smoke"] = media.smoke(info)
        return info
    folder = a.project.resolve() / ".cutroom"
    if folder.is_symlink():
        raise ValueError("project directory cannot be a link")
    path = folder / "state.json"
    if a.command == "init":
        folder.mkdir(parents=True, exist_ok=True)
    elif not path.is_file():
        raise ValueError("project not found, use init first")
    with project.lock(folder):
        if a.command == "init":
            if path.exists():
                raise ValueError("project already exists")
            p = project.new(a.brief)
            project.save(path, p)
            return status(p, False)
        p = project.read(path)
        if p["schema"] != 1:
            raise ValueError("unsupported project schema")
        bundle.rebase(p, folder)
        def checkpoint():
            project.save(path, bundle.portable_state(p))
        result = dispatch(a, p, folder, checkpoint)
        if a.command not in ("craft","sync", "track", "status", "locate", "pack", "search", "timeline", "color", "color-check", "lut-create", "lut-import"):
            checkpoint()
        return result


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        args = parser().parse_args()
        result = main(args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        if args.command == "photos" and result["failed"]:
            sys.exit(1)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
