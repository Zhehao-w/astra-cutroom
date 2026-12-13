"""Versioned creative decisions and opt-in, clip-local style transfers."""
from copy import deepcopy
import json
from pathlib import Path
import re

import effects
import grade
import project
import reference
import resources
import timeline
import toolbox
from timeline import fields, fingerprint, number, require
from workflow import one

KINDS = ("preference","creative","technical","preset")
STYLE = "size y color fade_in fade_out brightness contrast saturation gain grade mix picture motion zoom"


def register(parser):
    parser.add_argument("--library",type=Path,required=True)
    commands = parser.add_subparsers(dest="operation",required=True)
    for op in ("save","capture","show","search","resolve","undo","apply"):
        cmd = commands.add_parser(op)
        if op in ("save","capture"):
            cmd.add_argument("file",type=Path)
            cmd.add_argument("--previous")
            cmd.add_argument("--technique")
        if op=="save":
            cmd.add_argument("--confirm",action="store_true")
            cmd.add_argument("--review")
        if op=="capture":
            cmd.add_argument("--timeline",required=True)
            cmd.add_argument("--fields",nargs="+",required=True)
        if op in ("capture","apply"):
            cmd.add_argument("--clip",required=True)
        if op in ("show","undo","apply"):
            cmd.add_argument("id")
        if op=="search":
            cmd.add_argument("query",nargs="?",default="")
            cmd.add_argument("--kind",choices=KINDS)
            cmd.add_argument("--history",action="store_true")
        if op=="resolve":
            cmd.add_argument("--scene")
            cmd.add_argument("--current",type=Path)
        if op=="apply":
            cmd.add_argument("draft",type=Path)
            cmd.add_argument("output",type=Path)
            cmd.add_argument("--override",type=Path)


def style(raw):
    fields(raw,STYLE)
    require(raw,"empty style")
    if {"size","y","color"} & raw.keys():
        fields(raw,"size y color")
        if "color" in raw:
            require(re.fullmatch("[a-fA-F0-9]{6}",raw["color"]),"expected RRGGBB")
    for key,bounds in dict(size=(.01,.5),y=(0,1),brightness=(-1,1),contrast=(0,3),
                           saturation=(0,3),gain=(0,8),zoom=(1,5),
                           fade_in=(0,86400),fade_out=(0,86400)).items():
        if key in raw:
            number(raw[key],*bounds)
    layers = raw.get("grade",[])
    require(isinstance(layers,list),"expected grade layers")
    for layer in layers:
        grade.normalize(layer)
        require("lut" not in layer,"portable presets cannot depend on project LUTs")
    effects.compile_clip(raw,dict(visual=True,audio=True,kind="video",freeze=False))
    require("duck" not in raw.get("mix",{}),"duck refers to a project clip")
    return raw


def identity(card):
    return fingerprint([card["kind"],card["scene"],card["name"]])


def clip(draft,key):
    matches = [c for c in draft["clips"] if c["id"]==key]
    require(len(matches)==1,"choose a single existing clip")
    return matches[0]


def prepare(a,p,root):
    card = project.read(a.file)
    fields(card,"kind name scene source advice avoid style")
    for k in ("kind","name","source","advice"):
        card[k] = project.required(card[k])
    card["scene"] = project.required(card.get("scene","*"))
    if "avoid" in card:
        project.required(card["avoid"])
    kind = card["kind"]
    require(kind in KINDS,"unknown creative entry")
    if kind=="preference":
        require(getattr(a,"confirm",False),"persist preferences only with explicit user confirmation")
    if a.technique:
        cards = reference.catalog(root)
        card["technique"] = one(cards,a.technique)
    if a.operation=="capture":
        require(kind=="preset" and "style" not in card,"capture needs a preset description only")
        timelines = p.get("timelines",{})
        digest = one(timelines,a.timeline)
        draft = timelines[digest]
        require(fingerprint(draft)==digest,"damaged timeline")
        source = clip(draft,a.clip)
        card["style"] = {key:source[key] for key in a.fields}
        card["timeline"] = digest
    elif a.review:
        require(kind in ("creative","technical"),"review observations are lessons only")
        reviews = {r["render_id"]:r for r in p.get("reviews",[])}
        review = reviews[one(reviews,a.review)]
        card["review_digest"] = fingerprint(review)
    if kind=="preset":
        values = style(card["style"])
        card["extensions"] = {k:spec[0] for k,spec in toolbox.AUDIO.items() if k in values.get("mix",{})}
    else:
        require("style" not in card,"only a preset stores clip settings")
    return card


def merge(base,patch):
    """Explicit fields win. Lists such as grade stacks are indivisible."""
    result = deepcopy(base)
    for k,v in patch.items():
        if isinstance(result.get(k),dict) and isinstance(v,dict):
            result[k] = merge(result[k],v)
        else:
            result[k] = deepcopy(v)
    return result


def apply(a,p,key,card):
    require(card["kind"]=="preset","select a preset")
    for name,version in card["extensions"].items():
        require(name in toolbox.AUDIO and toolbox.AUDIO[name][0]==version,"extension version mismatch")
    draft = project.read(a.draft)
    old = timeline.compile_plan(p,draft)
    target = clip(draft,a.clip)
    before = deepcopy(target)
    values = style(card["style"])
    require(("text" in target)==bool({"size","y","color"} & values.keys()),"incompatible preset target")
    updated = merge(values,target)
    if a.override:
        patch = style(project.read(a.override))
        require(("text" in target)==bool({"size","y","color"} & patch.keys()),"incompatible override target")
        updated = merge(updated,patch)
    target.update(updated)
    new = timeline.compile_plan(p,draft)
    compiled = clip(new,a.clip)
    changes = {k:v for k,v in target.items() if before.get(k)!=v}
    if "text" not in target:
        if {"mix","gain"} & changes.keys():
            require(compiled["audio"],"audio preset needs an audible clip")
        if ({"picture","motion","zoom","brightness","contrast","saturation","grade"} &
                changes.keys()):
            require(compiled["visual"],"visual preset needs a picture")
    require(changes,"no change, existing clip values take priority")
    with a.output.open("x",encoding="utf8") as out:
        json.dump(draft,out,ensure_ascii=False,indent=2,allow_nan=False)
    return dict(preset=key,clip=a.clip,changes=changes,before=old["digest"],after=new["digest"])


def preferences(cards,scene,current):
    chosen = {}
    for scope in dict.fromkeys(["*",scene]):
        for key,card in cards.items():
            if card["kind"]=="preference" and card["scene"]==scope:
                chosen[card["name"]] = dict(advice=card["advice"],scope=scope,id=key,
                                            avoid=card.get("avoid"))
    if current:
        changes = project.read(current)
        require(isinstance(changes,dict),"expected current preference map")
        for name,text in changes.items():
            project.required(name)
            if text is None:
                chosen.pop(name,None)
            else:
                chosen[name] = dict(advice=project.required(text),scope="current")
    return chosen


def dispatch(a,p=None):
    op = a.operation
    save = op in ("save","capture")
    root = resources.library_root(a.library,save)
    with project.lock(root):
        path = root/"craft.json"
        require(not path.is_symlink(),"unsafe creative index")
        db = project.read(path) if path.exists() else dict(format=1,versions={},heads={})
        require(db["format"]==1,"unsupported creative index")
        versions,heads = db["versions"],db["heads"]
        require(all(fingerprint(c)==k for k,c in versions.items()) and
                all(identity(versions[k])==name for name,k in heads.items()),"damaged creative index")
        active = {key:versions[key] for key in heads.values()}
        if op=="resolve":
            return preferences(active,a.scene,a.current)
        if op=="search":
            return {k:dict(kind=c["kind"],name=c["name"],scene=c["scene"],version=c["version"],
                           active=k in active,advice=c["advice"])
                    for k,c in (versions if a.history else active).items()
                    if (not a.kind or c["kind"]==a.kind) and
                    all(q in " ".join(c.get(f,"") for f in ("name","scene","advice","avoid","source")).casefold()
                        for q in a.query.casefold().split())}
        if save:
            card = prepare(a,p,root)
            name = identity(card)
            old = heads.get(name)
            expected = one(versions,a.previous) if a.previous else None
            require(old==expected,"entry exists or changed, provide current --previous ID")
            card.update(previous=old,version=versions[old]["version"]+1 if old else 1)
            key = fingerprint(card)
            versions[key] = card
            heads[name] = key
        else:
            key = one(versions,a.id)
            card = versions[key]
            if op=="show":
                return dict(card,id=key,active=key in active)
            require(key in active,"inactive or superseded entry")
            if op=="apply":
                return apply(a,p,key,card)
            require(op=="undo","unknown operation")
            name = identity(card)
            key = card["previous"]
            if key:
                heads[name] = key
            else:
                del heads[name]
        project.save(path,db)
        return dict(active=key,version=versions[key]["version"] if key else None)
