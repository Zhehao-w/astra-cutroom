"""Cloud workspace setup and handoff. Drive transport belongs to the agent."""
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import bundle
import media
import project
from timeline import fields, require

MIB = 1024**2
REPO = Path(__file__).resolve().parents[1]
PACKAGES = {"PIL":"Pillow", "numpy":"numpy", "cv2":"opencv-contrib-python",
            "pillow_heif":"pillow-heif", "mediapipe":"mediapipe"}


def register(cmd):
    commands = cmd.add_subparsers(dest="operation",required=True)
    for name in ("check","setup"):
        sub = commands.add_parser(name)
        sub.add_argument("--profile",choices=["video","photo","portrait"],default="video")
        sub.add_argument("--models",type=Path)
        sub.add_argument("--remote",action="store_true")
        sub.add_argument("--smoke",action="store_true")
    plan = commands.add_parser("plan")
    plan.add_argument("--reserve-mib",type=int,default=1024)
    plan.add_argument("--budget-mib",type=int)
    stage = commands.add_parser("stage")
    stage.add_argument("id")
    stage.add_argument("file",type=Path)
    stage.add_argument("--reserve-mib",type=int,default=1024)
    snapshot = commands.add_parser("snapshot")
    snapshot.add_argument("output",type=Path)
    snapshot.add_argument("--photos",action="store_true")
    restore = commands.add_parser("restore")
    restore.add_argument("snapshot",type=Path)
    restore.add_argument("--sha256",required=True)


def revision(remote=False):
    def git(*args):
        return media.run("git","-C",REPO,*args,timeout=20).decode().strip()
    result = {}
    try:
        result["commit"] = git("rev-parse","HEAD")
        result["dirty"] = bool(git("status","--porcelain"))
        if remote:
            head = git("ls-remote","--exit-code","origin","refs/heads/main").split()[0]
            result.update(main=head,same_commit=head==result["commit"])
    except (OSError,ValueError,subprocess.SubprocessError,IndexError):
        result["unavailable"] = True
    return result


def resources(root):
    cpu = len(os.sched_getaffinity(0)) if hasattr(os,"sched_getaffinity") else os.cpu_count() or 1
    memory = None
    try:
        memory = os.sysconf("SC_PHYS_PAGES")*os.sysconf("SC_PAGE_SIZE")
    except (AttributeError,OSError,ValueError):
        pass
    # Host totals alone frequently overstate a container's limits.
    group = Path("/sys/fs/cgroup")
    try:
        quota,period = (group/"cpu.max").read_text().split()
        cpu = min(cpu,int(quota)/int(period))
    except (OSError,ValueError,ZeroDivisionError):
        pass
    try:
        limit = int((group/"memory.max").read_text())
        memory = min(memory or limit,limit)
    except (OSError,ValueError):
        pass
    while not root.exists():
        root = root.parent
    free = shutil.disk_usage(root).free
    parallel = max(1,min(4,math.floor(cpu/2),(memory or 0)//(4*1024*MIB)))
    return dict(cpu=cpu,memory_mib=memory//MIB if memory else None,free_bytes=free,
                suggested_workers=parallel,cache_mib=min(1024,free//(10*MIB)))


def missing_modules(profile):
    missing = {}
    if profile!="video":
        for mod,package in PACKAGES.items():
            if mod=="mediapipe" and profile!="portrait":
                continue
            try:
                importlib.import_module(mod)
            except (ImportError,OSError,RuntimeError) as exc:
                missing[package] = str(exc)
    return missing


def check(a,root):
    video = a.profile!="photo"
    missing = missing_modules(a.profile)
    result = dict(profile=a.profile,python=sys.executable,resources=resources(root),
                  version=revision(a.remote),missing_packages=missing)
    ready = not missing
    if video:
        tools = media.doctor()
        result["missing_tools"] = tools["missing"]
        ready &= not tools["missing"]
        if a.smoke:
            result["smoke"] = media.smoke(tools)
            ready &= result["smoke"].get("libx264",{}).get("status")=="ok"
    if a.profile!="video":
        import portrait
        checks = portrait.doctor(a.models,a.smoke)["checks"]
        result["checks"] = {key:item["status"] for key,item in checks.items()}
        required = ["JPEG","PNG","HEIF"]
        if a.profile=="portrait":
            required.extend(["landmarks","segments","matching"])
        if a.smoke:
            required.append("photo_io")
            if video:
                required.append("video_io")
        ready &= all(result["checks"][k]=="ok" for k in required)
    return dict(result,ready=ready)


def setup(a,root):
    # Only an explicit setup may install. Never alter the active/global interpreter.
    if not missing_modules(a.profile):
        return check(a,root)
    import venv
    env = root/(".venv-"+a.profile)
    require(not env.is_symlink(),"unsafe environment path")
    python = env/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    fresh = not env.exists()
    if fresh:
        venv.create(env,with_pip=True)
    require(python.is_file() and (env/"pyvenv.cfg").is_file(),"expected an isolated environment")
    args = [python,REPO/"scripts/cutroom.py","-p",root,"cloud","check","--profile",a.profile]
    if a.models:
        args.extend(["--models",a.models])
    if a.remote:
        args.append("--remote")
    if a.smoke:
        args.append("--smoke")
    if not fresh:
        report = json.loads(media.run(*args,timeout=240))
        if not report["missing_packages"]:
            return report
    packages = [p for k,p in PACKAGES.items() if k!="mediapipe" or a.profile=="portrait"]
    subprocess.run([python,"-m","pip","--require-virtualenv","install","--only-binary=:all:",
                    "--disable-pip-version-check",*packages],stdout=sys.stderr,check=True,timeout=600)
    return json.loads(media.run(*args,timeout=240))


def dispatch(a):
    root = a.project.resolve()
    if a.operation=="check":
        return check(a,root)
    require(not root.is_relative_to(REPO),"choose a workspace outside the Cutroom repository with -p")
    if a.operation=="setup":
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        return setup(a,root)
    if a.operation=="restore":
        return restore(a,root)
    require(root.is_dir(),"choose an existing workspace")
    require(not (root/"media").is_symlink(),"linked media directory")
    path = root/"drive.json"
    require(not path.is_symlink(),"linked inventory")
    if a.operation=="plan":
        return plan(a,root,inventory(project.read(path)))
    # Serialize updates to the inventory so concurrent imports cannot lose bindings.
    lock = root/".cloud-lock"
    require(not lock.is_symlink(),"linked lock directory")
    lock.mkdir(mode=0o700,exist_ok=True)
    with project.lock(lock):
        files = inventory(project.read(path))
        if a.operation=="stage":
            return stage(a,root,files)
        return snapshot(a,root,files)


def inventory(data):
    fields(data,"files")
    files = data["files"]
    require(isinstance(files,list) and files,"provide Drive file metadata")
    ids = set()
    for item in files:
        fields(item,"id name size sha256 md5")
        key = item["id"]
        require(isinstance(key,str) and re.fullmatch(r"[a-zA-Z0-9_-]+",key) and key not in ids,
                "invalid or duplicate Drive ID")
        ids.add(key)
        name = project.required(item["name"])
        require("/" not in name and "\\" not in name,"use a filename, not a path")
        require(Path(name).suffix.lower() in media.MEDIA | {".heif",".cube",".ttf",".otf",".ttc"},
                "unsupported media or resource")
        require(re.fullmatch("[0-9]+",str(item["size"])) and int(item["size"])>0,"invalid file size")
        item["size"] = int(item["size"])
        for field,length in (("sha256",64),("md5",32)):
            if field in item:
                require(re.fullmatch("[0-9a-f]{"+str(length)+"}",item[field]),"invalid "+field)
    return files


def relative(item):
    return "media/"+item["sha256"]+Path(item["name"].strip()).suffix.lower()


def budget(root,reserve):
    require(reserve>=0,"negative reserve")
    info = resources(root)
    return info,max(0,info["free_bytes"]-reserve*MIB)


def plan(a,root,files):
    info,space = budget(root,a.reserve_mib)
    # Keep room for both connector staging and a verified local copy.
    limit = space//2
    if a.budget_mib is not None:
        require(a.budget_mib>0,"invalid batch budget")
        limit = min(limit,a.budget_mib*MIB)
    ready,damaged,blocked,batches = {},[],[],[]
    total = used = 0
    for item in files:
        key,size = item["id"],item["size"]
        if "sha256" in item:
            path = root/relative(item)
            if path.exists() or path.is_symlink():
                if (path.is_symlink() or not path.is_file() or path.stat().st_size!=size or
                        media.digest(path)!=item["sha256"]):
                    damaged.append(key)
                else:
                    ready[key] = relative(item)
                continue
        total += size
        if size>limit:
            blocked.append(key)
            continue
        if not batches or used+size>limit:
            batches.append([])
            used = 0
        batches[-1].append(key)
        used += size
    return dict(resources=info,batch_bytes=limit,pending_bytes=total,ready=ready,
                damaged=damaged,blocked=blocked,batches=batches,
                fits_together=not (blocked or damaged) and space>0 and total<=space//2)


def stage(a,root,files):
    item = next((i for i in files if i["id"]==a.id),None)
    require(item is not None,"unknown Drive ID")
    src = a.file
    require(not src.is_symlink() and src.is_file() and src.stat().st_size==item["size"],
            "expected complete downloaded file")
    if "md5" in item:
        checksum = hashlib.md5(usedforsecurity=False)
        with src.open("rb") as f:
            for chunk in iter(lambda:f.read(MIB),b""):
                checksum.update(chunk)
        require(checksum.hexdigest()==item["md5"],"Drive MD5 mismatch")
    had_sha256 = "sha256" in item
    digest = media.digest(src)
    require(item.get("sha256",digest)==digest,"source changed, check Drive revision")
    item["sha256"] = digest
    target = root/relative(item)
    target.parent.mkdir(mode=0o700,exist_ok=True)
    require(not target.is_symlink(),"linked destination")
    reused = target.exists()
    if reused:
        require(target.is_file() and media.digest(target)==digest,"damaged destination, do not overwrite")
    else:
        require(budget(root,a.reserve_mib)[1]>=item["size"],"insufficient staging space")
        with tempfile.TemporaryDirectory(dir=root) as temp:
            copy = Path(temp)/"copy"
            shutil.copyfile(src,copy)
            require(media.digest(copy)==digest,"changed during staging")
            os.link(copy,target)  # exclusive publication, never link the download itself
    project.save(root/"drive.json",dict(files=files))
    return dict(id=a.id,path=relative(item),sha256=digest,reused=reused,
                checked_against_inventory="md5" in item or had_sha256)


def portable_photos(plan,available):
    fields(plan,"defaults items")
    require(isinstance(plan["items"],list) and plan["items"],"empty photo plan")
    def visit(node):
        if isinstance(node,list):
            for child in node:
                visit(child)
        if isinstance(node,dict):
            for key,child in node.items():
                if key in {"source","reference","png","candidate","cube"}:
                    require(child in available,"photo input must use the staged media/ path")
                else:
                    visit(child)
    visit(plan)


def video_state(root):
    folder = root/".cutroom"
    require(not folder.is_symlink() and not (folder/"state.json").is_symlink(),"linked project")
    with project.lock(folder):
        p = project.read(folder/"state.json")
        require(p["schema"]==1 and p["stage"]!="scanning","finish scanning before snapshot")
        state = bundle.export_state(p)
        for key,item in state["assets"].items():
            state["bundled"][key] = bundle.media_name(key,item)
        for delivery in state.get("deliveries",[]):
            token = delivery["render_id"]
            if token in p.get("renders",{}):
                state["renders"][token] = p["renders"][token]
        return bundle.portable_state(state)


def dependencies(state,available):
    if state is None:
        return {}
    from timeline import fingerprint
    luts = set()
    for key,draft in state.get("timelines",{}).items():
        require(fingerprint(draft)==key,"damaged timeline")
        luts.update(bundle.required_luts(draft))
    return dict(unmapped=sorted(key for key,name in state["bundled"].items()
                                if "media/"+name not in available),
                luts=sorted(luts),portraits=bundle.portrait_dependencies(state),
                deliveries=[d["sha256"] for d in state.get("deliveries",[])])


def snapshot(a,root,files):
    available = {relative(i) for i in files if "sha256" in i}
    data = dict(schema="cutroom-cloud-1",version=revision(),drive=dict(files=files))
    if (root/".cutroom").exists():
        data["video"] = video_state(root)
    if a.photos:
        require(not (root/"photos.json").is_symlink(),"linked recipe")
        data["photos"] = project.read(root/"photos.json")
        portable_photos(data["photos"],available)
    external = dependencies(data.get("video"),available)
    require(not a.output.resolve().is_relative_to(REPO) and
            not a.output.resolve().is_relative_to(root/"media"),"keep snapshot outside repository and media")
    payload = json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2).encode()
    with a.output.open("xb") as f:
        f.write(payload)
    return dict(file=str(a.output),sha256=media.digest(a.output),external=external,
                video="video" in data,photos="photos" in data,version=data["version"])


def restore(a,root):
    require(not a.project.is_symlink() and not root.exists(),"restore into a new directory")
    payload = a.snapshot.read_bytes()
    require(hashlib.sha256(payload).hexdigest()==a.sha256,"snapshot SHA-256 mismatch")
    data = json.loads(payload)
    fields(data,"schema version drive video photos")
    require(data["schema"]=="cutroom-cloud-1","unsupported snapshot")
    files = inventory(data["drive"])
    available = {relative(i) for i in files if "sha256" in i}
    external = dependencies(data.get("video"),available)
    if "photos" in data:
        portable_photos(data["photos"],available)
    root.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        staging = Path(temp)/"work"
        (staging/"media").mkdir(parents=True)
        project.save(staging/"drive.json",data["drive"])
        if "photos" in data:
            project.save(staging/"photos.json",data["photos"])
        if "video" in data:
            state = data["video"]
            require(state["schema"]==1 and state["assets"].keys()==state["bundled"].keys(),
                    "incomplete video snapshot")
            for key,item in state["assets"].items():
                name = bundle.media_name(key,item)
                require(state["bundled"][key]==name and item["paths"]==["media/"+name],
                        "unexpected media binding")
            (staging/".cutroom").mkdir()
            project.save(staging/".cutroom/state.json",state)
        require(not root.exists(),"destination appeared during restore")
        staging.rename(root)
    return dict(directory=str(root),external=external,version=data["version"],
                video="video" in data,photos="photos" in data,fetch=[i["id"] for i in files])
