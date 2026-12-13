"""Reference evidence and versioned techniques, separate from render assets."""
from array import array
from bisect import bisect_left
import math
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import wave

import media
import portrait_privacy
import project
import resources
from timeline import fields, fingerprint, require
from workflow import one


def register(parser):
    sub = parser.add_subparsers(dest="operation",required=True)
    cmd = sub.add_parser("analyze")
    cmd.add_argument("source",type=Path)
    cmd.add_argument("directory",type=Path)
    cmd.add_argument("--start",type=float,default=0)
    cmd.add_argument("--end",type=float)
    cmd.add_argument("--count",type=int,default=9)
    cmd.add_argument("--threshold",type=float,default=.3)
    for action in ("save","search","show"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--library",type=Path,required=True)
        if action=="save":
            cmd.add_argument("card",type=Path)
            cmd.add_argument("--analysis",type=Path)
        elif action=="search":
            cmd.add_argument("query",nargs="?",default="")
        else:
            cmd.add_argument("id")


def changes(path,track,start,end,threshold):
    chain = f"scale=160:90,format=rgb24,select='gt(scene,{threshold})',showinfo=checksum=0"
    result = subprocess.run(["ffmpeg","-nostdin","-hide_banner","-nostats","-xerror",
        "-ss",str(start),"-t",str(end-start),"-i",str(path),"-map",f"0:{track['index']}",
        "-vf",chain,"-fps_mode","passthrough","-f","null","-"],
        capture_output=True,timeout=1800,check=True)
    pts = re.findall(rb"Parsed_showinfo.*?\bpts_time:([^ ]+)",result.stderr)
    return sorted({round(start+float(t),6) for t in pts if 0<float(t)<end-start})


def attacks(path,start):
    """20 ms RMS rises are listening prompts, not tempo or dialogue labels."""
    found = []
    with wave.open(str(path),"rb") as stream:
        rate = stream.getframerate()
        size = rate//50
        frame = 0
        last = -100.
        while raw := stream.readframes(size):
            samples = array("h",raw)
            if sys.byteorder!="little":
                samples.byteswap()
            rms = math.sqrt(sum(x*x for x in samples)/len(samples))
            level = 20*math.log10(max(1,rms)/32768)
            t = round(start+frame/rate,6)
            if frame and level>-40 and level-last>=9 and (not found or t-found[-1]>=.1):
                found.append(t)
            frame += len(samples)
            last = level
    return found


def analyze(a):
    path = a.source.resolve(strict=True)
    dest = a.directory
    require(not dest.exists() and not dest.is_symlink(),"provide a new evidence directory")
    require(0<a.threshold<1 and 1<=a.count<=36,"invalid threshold or sheet count")
    digest = media.digest(path)
    info = media.probe(path)
    start,end = media.interval(info,a.start,a.end)
    tracks = {t["codec_type"] for t in info["tracks"]}
    report = dict(format="cutroom-evidence-v1",sha256=digest,kind=info["kind"],start=start,end=end)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp)/"ready"
        out.mkdir(mode=0o700)
        portrait_privacy.mark(out)
        if "video" in tracks:
            opts = dict(start=start,end=end,count=a.count,mode="sheet")
            report["sheet"] = media.inspect(path,info,opts,out/"sheet.jpg")
        if "audio" in tracks:
            audio = out/"listen.wav"
            track = next(t for t in info["tracks"] if t["codec_type"]=="audio")
            # Preserve the stream offset, including leading gaps in the requested range.
            media.run("ffmpeg","-nostdin","-v","error","-xerror","-ss",str(start),
                      "-i",path,"-map",f"0:{track['index']}","-t",str(end-start),
                      "-af","aresample=16000:async=1:first_pts=0,apad","-ac","1",
                      "-c:a","pcm_s16le",audio,timeout=1800)
            report["attack_hints"] = attacks(audio,start)
        if info["kind"]=="video":
            video = next(t for t in info["tracks"] if t["codec_type"]=="video")
            cuts = changes(path,video,start,end,a.threshold)
            edges = [start,*cuts,end]
            spans = [round(b-x,6) for x,b in zip(edges,edges[1:])]
            report.update(threshold=a.threshold,cut_hints=cuts,spans=spans,
                          median_span=round(statistics.median(spans),6))
            rises = report.get("attack_hints",[])
            report["sync_hints"] = []
            for t in cuts:
                i = bisect_left(rises,t)
                near = rises[max(0,i-1):i+1]
                if near:
                    delta = min(near,key=lambda x:abs(x-t))-t
                    if abs(delta)<=.5:
                        report["sync_hints"].append(dict(cut=t,audio_minus_cut=round(delta,6)))
        require(media.digest(path)==digest,"source changed during analysis")
        project.save(out/"evidence.json",report)
        out.rename(dest)
    return report


def card_for(a):
    card = project.read(a.card)
    fields(card,"title origin basis context observations technique avoid tags parameters")
    for k in ("title","origin","context","technique","avoid"):
        project.required(card[k])
    origin = card["origin"]
    if card["basis"]=="link":
        require("://" in origin,"link references require a public page")
    if "://" in origin:
        url = urlsplit(origin)
        require(url.scheme in ("http","https") and url.hostname and url.username is None
                and not url.query and not url.fragment,"provide a public source page")
    else:
        require(not origin.startswith(("/","\\")) and origin[1:2]!=":","use a source label")
    tags = card.get("tags",[])
    require(isinstance(tags,list) and all(isinstance(t,str) and t.strip() for t in tags),"invalid tags")
    params = card.get("parameters",{})
    require(isinstance(params,dict) and all(k.strip() and type(v) in (float,int) and math.isfinite(v)
                for k,v in params.items()),"expected finite numeric parameters")
    basis = card["basis"]
    require(basis in ("media","link","idea") and bool(a.analysis)==(basis=="media"),
            "use analysis only for media references")
    notes = card["observations"]
    require(isinstance(notes,list) and notes,"describe reference evidence")
    if a.analysis:
        report = project.read(a.analysis/"evidence.json")
        require(report["format"]=="cutroom-evidence-v1" and re.fullmatch("[a-f0-9]{64}",report["sha256"]),
                "invalid analysis")
        card["source_sha256"] = report["sha256"]
        card["evidence_id"] = fingerprint(report)
    for note in notes:
        fields(note,"text start end")
        project.required(note["text"])
        if basis=="media" or "start" in note or "end" in note:
            lo,hi = note["start"],note["end"]
            require(type(lo) in (float,int) and type(hi) in (float,int) and 0<=lo<=hi
                    and math.isfinite(hi),"invalid observation interval")
            if a.analysis:
                require(report["start"]<=lo<=hi<=report["end"],"outside reference evidence")
                require(hi>lo or report["kind"]=="image","empty observation")
    return dict(card,format="cutroom-technique-v1")


def catalog(root):
    file = root/"techniques.json"
    require(not file.is_symlink(),"invalid technique index")
    cards = project.read(file) if file.exists() else {}
    require(isinstance(cards,dict) and all(fingerprint(v)==k for k,v in cards.items()),
            "damaged technique index")
    return cards


def dispatch(a):
    if a.operation=="analyze":
        return analyze(a)
    saving = a.operation=="save"
    if saving:
        card = card_for(a)
    root = resources.library_root(a.library,saving)
    with project.lock(root):
        cards = catalog(root)
        if saving:
            key = fingerprint(card)
            reused = key in cards
            if not reused:
                cards[key] = card
                project.save(root/"techniques.json",cards)
            return dict(id=key,reused=reused)
        if a.operation=="show":
            key = one(cards,a.id)
            return dict(id=key,**cards[key])
        hits = {}
        for key,c in cards.items():
            text = " ".join([key,c["origin"],c["title"],c["context"],c["technique"],*c.get("tags",[])])
            if all(q in text.casefold() for q in a.query.casefold().split()):
                hits[key] = {k:c[k] for k in ("title","context","technique","avoid","basis")}
        return hits


def resolve(p,draft,library):
    """Bind a transferable idea to current evidence, without importing the reference."""
    require(isinstance(draft,dict),"expected a proposal object")
    uses = draft.get("techniques",[])
    require(isinstance(uses,list),"expected a list of technique adaptations")
    if not uses:
        return
    require(library,"specify --library for technique adaptations")
    root = resources.library_root(library)
    with project.lock(root):
        cards = catalog(root)
    notes = {n["id"] for n in p["notes"] if n["asset"] in p["assets"] and n["kind"]=="observation"}
    resolved = []
    for use in uses:
        fields(use,"id note adapt reason title technique")
        key = one(cards,use["id"])
        require(use["note"] in notes,"adapt to a current observation")
        for field in ("adapt","reason"):
            project.required(use[field])
        card = cards[key]
        resolved.append(dict(use,id=key,title=card["title"],technique=card["technique"]))
    draft["techniques"] = resolved
