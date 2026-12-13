"""Local-first shared resource catalog. Downloads only on explicit fetch."""
from http.client import HTTPException
from urllib.request import build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

import media
import portrait_privacy
import project
from timeline import fields, require
from workflow import one

INDEX = "resources.json"
MARKER = ".cutroom-library"
FONTS = {".ttf",".otf",".ttc"}
ROLES = {"music","sound","font","image","video"}
LIMIT = 1_000_000_000


def register(parser):
    cmd = parser.add_subparsers(dest="operation",required=True)
    for name in ("add","fetch","search","use","locate"):
        sub = cmd.add_parser(name)
        sub.add_argument("--library",type=Path,required=True)
        if name in ("add","fetch"):
            sub.add_argument("source")
            sub.add_argument("--info",type=Path,required=True)
        if name=="search":
            sub.add_argument("query",nargs="?",default="")
            sub.add_argument("--role",choices=sorted(ROLES))
            sub.add_argument("--verify",action="store_true")
        if name in ("use","locate"):
            sub.add_argument("id")
    cmd.add_parser("credits").add_argument("--timeline")
    cmd.add_parser("detach").add_argument("id")


def metadata(raw):
    fields(raw,"title role origin license terms usage portable credit tags")
    for name in ("title","origin","license","terms"):
        project.required(raw[name])
    require(raw["role"] in ROLES,"unknown resource role")
    require(raw["usage"] in ("reference","edit"),"choose reference or edit")
    require(type(raw["portable"]) is bool,"declare file redistribution permission")
    require(isinstance(raw.get("credit",""),str),"expected credit text")
    tags = raw.get("tags",[])
    require(isinstance(tags,list) and all(isinstance(t,str) and t.strip() for t in tags),
            "expected a tag list")
    origin = raw["origin"]
    if "://" in origin:
        url = urlsplit(origin)
        require(url.scheme in ("http","https") and url.hostname and not url.query and
                not url.fragment and url.username is None,"use a public source page without credentials or query")
    else:
        require(not Path(origin).is_absolute() and not origin.startswith("\\") and
                origin[1:2]!=":","use a portable source description")
    return raw


def inspect(path,role):
    if role=="font":
        require(path.suffix.lower() in FONTS,"expected TTF, TTC or OTF")
        with path.open("rb") as f:
            require(f.read(4) in (b"\x00\x01\x00\x00",b"OTTO",b"ttcf",b"true"),"unknown font header")
        return dict(kind="font",duration=0,tracks=[])
    require(path.suffix.lower() in media.MEDIA,"unsupported media suffix")
    data = media.probe(path)
    expected = "audio" if role in ("sound","music") else role
    require(data["kind"]==expected,"role does not match file type")
    return data


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download(url,folder):
    parts = urlsplit(url)
    suffix = Path(parts.path).suffix.lower()
    require(parts.scheme=="https" and parts.hostname and parts.username is None
            and parts.port in (None,443) and not parts.fragment and suffix in media.MEDIA|FONTS,
            "provide a direct HTTPS media or font URL")
    client = build_opener(DirectOnly())
    dest = folder/("download"+suffix)
    try:
        with client.open(url,timeout=30) as response, dest.open("xb") as out:
            require(response.status==200,"expected direct download, check source and redirects")
            length = response.getheader("Content-Length")
            require(length is None or 0<int(length)<=LIMIT,"check size and confirm large downloads separately")
            total = 0
            while chunk := response.read(1024*1024):
                total += len(chunk)
                require(total<=LIMIT,"download exceeds 1 GB")
                out.write(chunk)
            require(total and (length is None or total==int(length)),"incomplete download")
    except HTTPError as exc:
        exc.close()
        raise ValueError(f"expected direct media download, HTTP {exc.code}") from None
    except (HTTPException,OSError) as exc:
        raise ValueError("HTTPS download failed") from exc
    return dest


def checked(root,key,entry):
    file = root/entry["file"]
    require(file.is_file() and not file.is_symlink() and not portrait_privacy.private(file.resolve().parent)
            and media.digest(file)==key,"missing, private or changed resource")
    return file.resolve()


def library_root(directory,create=False):
    root = directory.resolve()
    require(not directory.is_symlink() and not portrait_privacy.private(root),"choose a separate library")
    index = root/INDEX
    if not root.exists() and create:
        root.mkdir(mode=0o700,parents=True)
        (root/MARKER).touch()
        (root/".gitignore").write_text("*\n",encoding="utf8")
        project.save(index,{})
    require((root/MARKER).is_file() and index.is_file() and not index.is_symlink()
            and not (root/"lock").is_symlink(),"choose an existing library or a new directory")
    return root


def dispatch(a,p=None):
    if a.operation=="credits":
        entries = {k:item["resource"] for k,item in p["assets"].items() if "resource" in item}
        if a.timeline:
            drafts = p.get("timelines",{})
            draft = drafts[one(drafts,a.timeline)]
            used = {clip.get(k) for clip in draft["clips"] for k in ("asset","font")}
            entries = {k:v for k,v in {**p.get("resource_history",{}),**entries}.items() if k in used}
        return entries
    if a.operation=="detach":
        require(p["stage"]!="scanning","finish scanning first")
        key = one(p["assets"],a.id)
        require("resource" in p["assets"][key],"not a library resource")
        del p["assets"][key]
        p.get("bundled",{}).pop(key,None)
        p.update(active=None,stage="analysis" if p["assets"] else "intake")
        return dict(detached=key,stage=p["stage"])
    root = library_root(a.library,a.operation in ("fetch","add"))
    index = root/INDEX
    with project.lock(root):
        entries = project.read(index)
        if a.operation=="search":
            hits = {}
            for key,entry in entries.items():
                info = entry["info"]
                text = " ".join([key,info["title"],info["origin"],*info.get("tags",[])]).casefold()
                if (a.role and info["role"]!=a.role) or not all(q in text for q in a.query.casefold().split()):
                    continue
                hits[key] = dict(info,duration=entry["duration"])
                if a.verify:
                    try:
                        checked(root,key,entry)
                        hits[key]["available"] = True
                    except (OSError,ValueError):
                        hits[key]["available"] = False
            return hits
        if a.operation in ("use","locate"):
            key = one(entries,a.id)
            entry = entries[key]
            info = metadata(entry["info"])
            if a.operation=="locate":
                return dict(id=key,file=str(checked(root,key,entry)),resource=info)
            require(info["usage"]=="edit","reference only")
            require(p["stage"]!="scanning","finish scanning first")
            path = checked(root,key,entry)
            asset = inspect(path,info["role"])
            old = p["assets"].get(key,{})
            history = p.setdefault("resource_history",{})
            require(history.get(key,old.get("resource",info))==info,"conflicting project terms")
            history[key] = info
            p["assets"][key] = dict(asset,paths=[str(path)],resource=info,tool=media.version("ffprobe"))
            p.get("bundled",{}).pop(key,None)
            if "resource" not in old:
                p.update(stage="analysis",active=None)
            return dict(id=key,resource=info,stage=p["stage"])
        info = metadata(project.read(a.info))
        remote = a.operation=="fetch"
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            if remote:
                require(info["origin"].startswith("https://"),"record the public source page")
                file = download(a.source,Path(tmp))
            else:
                file = Path(a.source).resolve(strict=True)
                require(file.is_file() and not portrait_privacy.private(file.parent),"private or invalid file")
            key = media.digest(file)
            previous = entries.get(key)
            require(not previous or previous["info"]==info,"same bytes with conflicting metadata")
            data = inspect(file,info["role"])
            if remote:
                target = root/(key+file.suffix.lower())
                require(not target.is_symlink(),"unsafe library file")
                if target.exists():
                    require(media.digest(target)==key,"damaged library file")
                else:
                    file.rename(target)
                name = target.name
            else:
                name = str(file)
            entries[key] = dict(file=name,info=info,duration=data["duration"])
            project.save(index,entries)
        return dict(id=key,reused=bool(previous),resource=info)
