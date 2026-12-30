"""Explicit local portrait profiles. Exports use a separate numeric schema."""
import json
import math
import os
from pathlib import Path
import tempfile
import uuid

import media
import portrait_privacy
import project
from portrait import MODELS
from timeline import fingerprint, require

CONTROLS = ("smooth", "blemish", "light", "warmth", "under_eye", "teeth", "eyes",
            "jaw", "jaw_angle", "cheek", "chin_width", "chin_length", "nose", "lips", "blush", "brows",
            "deyellow", "rosy", "radiance", "evenness")
SIGNED = {"light", "warmth", "eyes", "jaw", "jaw_angle", "cheek", "chin_width", "chin_length", "nose"}
FORMAT = "cutroom-look-v1"
SCHEMA = "cutroom-private-v1"
FILE = portrait_privacy.VAULT


def register(parser):
    parser.add_argument("--vault", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    cmd = commands.add_parser("temporary")
    for arg in ("look","override","photo","after","models","output"):
        cmd.add_argument("--"+arg,type=Path)
    cmd.add_argument("--face",type=int)
    cmd.add_argument("--after-face",type=int)
    commands.add_parser("init")
    commands.add_parser("list")
    commands.add_parser("check").add_argument("file", type=Path)
    commands.add_parser("preview").add_argument("file", type=Path)
    for action in ("create", "show", "plan", "confirm", "export", "delete", "detach"):
        cmd = commands.add_parser(action)
        cmd.add_argument("name")
        if action in ("show", "plan", "confirm", "export"):
            cmd.add_argument("--scene", default="default")
        if action in ("plan", "confirm", "show"):
            cmd.add_argument("--look", type=Path)
        if action == "confirm":
            cmd.add_argument("choice")
        if action == "export":
            cmd.add_argument("file", type=Path)
        if action in ("delete", "detach"):
            cmd.add_argument("--confirm", required=True)
    for action in ("reference", "attach", "match"):
        cmd = commands.add_parser(action)
        if action == "attach":
            cmd.add_argument("name")
            cmd.add_argument("--consent", required=True, help="confirmed reference selection token")
        cmd.add_argument("photo", type=Path)
        cmd.add_argument("--face", type=int, required=True)
        cmd.add_argument("--models", type=Path, required=True)
        if action == "reference":
            cmd.add_argument("--after", type=Path)
            cmd.add_argument("--after-face", type=int)


def controls(raw):
    require(type(raw) is dict and set(raw) <= set(CONTROLS), "unrecognized look controls")
    output = {}
    for key,value in raw.items():
        low = -1 if key in SIGNED else 0
        require(type(value) in (int,float) and low <= value <= 1, f"invalid {key}")
        output[key] = round(float(value), 4)
    return output


def read_look(path):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj)==len(pairs),"duplicate preference fields")
        return obj
    obj = json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    require(type(obj) is dict and set(obj) == {"format","controls"} and obj["format"] == FORMAT,
            "expected a preferences-only file")
    return controls(obj["controls"])


def write_look(path, values):
    # Reconstruct rather than redact. Never replace an existing or linked destination.
    clean = {"format":FORMAT, "controls":controls(values)}
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w",
                   encoding="utf8") as stream:
        json.dump(clean, stream, allow_nan=False, indent=2)


def vector(data):
    require(type(data) is list and len(data)==128 and
            all(type(x) in (int,float) and -1 <= x <= 1 for x in data)
            and abs(math.hypot(*data)-1) < .001, "invalid matching descriptor")
    return data


def reference(photo, face, models):
    """Only retain the selected sample. Temp report never contains descriptors."""
    import face_analysis
    require(face > 0 and photo.suffix.lower() in media.IMAGE | {".heif"},
            "select a positive face number in a still photo")
    require(photo.is_file(), "reference photo unavailable")
    digest = media.digest(photo)
    selected = {}

    def capture(item, feature, frame, mask):
        if item["track"] != face:
            return
        require(not item["review"], "unreliable reference, select a clearer isolated face")
        pixels = frame[mask != 0]
        means = pixels.mean(axis=0)
        selected.update(vector=vector(feature.tolist()), box=item["box"],
                        size=list(frame.shape[1::-1]),
                        rgb=[round(float(x),1) for x in means],
                        contrast=round(float(pixels.mean(axis=1).std()),1))

    with tempfile.TemporaryDirectory() as directory:
        face_analysis.analyze(photo.resolve(), models, Path(directory)/"check", 1600, observe=capture)
    require(selected and digest == media.digest(photo), "selected face missing or photo changed")
    selected["token"] = fingerprint([digest,face,selected["box"],MODELS["matching"][1]])
    return selected


def similarity(a,b):
    return sum(x*y for x,y in zip(vector(a),vector(b)))


def identify(people, feature):
    scores = sorted(((similarity(p["vector"],feature),name) for name,p in people.items()
                     if p["vector"] is not None), reverse=True)
    if not scores or scores[0][0] < .62:
        return {"status":"unknown"}
    if len(scores)>1 and scores[0][0]-scores[1][0] < .08:
        return {"status":"ambiguous"}
    return {"status":"candidate", "name":scores[0][1], "score":round(scores[0][0],4)}


def inspect_reference(a):
    first = reference(a.photo,a.face,a.models)
    report = {key:first[key] for key in ("box","size","token","rgb","contrast")}
    require(bool(a.after) == (a.after_face is not None), "supply both after photo and face")
    if a.after:
        second = reference(a.after,a.after_face,a.models)
        require(similarity(first["vector"],second["vector"]) >= .62,
                "uncertain reference pair, review manually")
        report["rgb_delta"] = [round(y-x,1) for x,y in zip(first["rgb"],second["rgb"])]
        report["contrast_delta"] = round(second["contrast"]-first["contrast"],1)
    return report


def variants_for(base, patch):
    variants = []
    target = {**base, **patch}
    require(target, "provide a look for initial calibration")
    for kind, scale in (("lighter",.6),("proposed",1),("stronger",1.3)):
        values = {**base, **{k:min(1,max(-1,round(v*scale,4)))
                             for k,v in (patch or target).items()}}
        if any(opt["controls"]==values for opt in variants):
            continue
        variants.append(dict(label=kind,controls=values))
    return variants


def load(path):
    require(path.is_file() and not path.is_symlink(), "missing private vault")
    obj = project.read(path)
    require(isinstance(obj,dict) and obj.get("format")==SCHEMA and
            obj.get("model")==MODELS["matching"][1] and type(obj.get("people")) is dict,
            "incompatible vault or model")
    for name, person in obj["people"].items():
        project.required(name)
        require(type(person) is dict and type(person["id"]) is str and type(person["looks"]) is dict and
                type(person["revision"]) is int, "invalid profile")
        for values in person["looks"].values():
            controls(values)
        if person["vector"] is not None:
            vector(person["vector"])
    return obj


def temporary(a):
    """Use session inputs only. Never open the vault or emit an enrollment token."""
    require(a.vault is None,"temporary mode does not use a vault")
    require(a.look or a.override or a.photo,"provide preferences or a temporary reference")
    require(bool(a.photo)==(a.face is not None)==bool(a.models),
            "provide photo, face and models together")
    require(bool(a.after)==(a.after_face is not None) and (not a.after or a.photo),
            "provide a complete before/after pair")
    base = read_look(a.look) if a.look else {}
    patch = read_look(a.override) if a.override else {}
    values = {**base,**patch}
    require(values or not a.output,"no preferences to export")
    report = {}
    if a.photo:
        stats = inspect_reference(a)
        report["reference"] = {k:stats[k] for k in ("rgb","contrast","rgb_delta","contrast_delta")
                               if k in stats}
    if values:
        report["controls"] = values
        report["options"] = variants_for(base,patch)
    if a.output:
        write_look(a.output,values)
    return report


def dispatch(a):
    op = a.action
    if op == "temporary":
        return temporary(a)
    if op == "reference":
        return inspect_reference(a)
    if op == "preview":
        return {"options":variants_for({},read_look(a.file))}
    if op == "check":
        return {"controls":read_look(a.file)}
    require(a.vault is not None and not a.vault.is_symlink(), "specify a private --vault directory")
    directory = a.vault.resolve()
    for parent in (directory,*directory.parents):
        require(parent.name != ".cutroom" and not (parent/".git").is_file() and
                not (parent/".git"/"HEAD").exists() and
                not (parent/".cutroom").exists(), "keep profiles outside repositories and projects")
    path = directory/FILE
    if op == "init":
        directory.mkdir(mode=0o700,parents=True,exist_ok=False)
        portrait_privacy.mark(directory)
        project.save(path,dict(format=SCHEMA,model=MODELS["matching"][1],people={}))
        return {"initialized":True}
    require(not (directory/"lock").is_symlink(), "invalid vault lock")
    with project.lock(directory):
        obj = load(path)
        people = obj["people"]
        if op == "list":
            return [{"name":k,"scenes":list(v["looks"]),"linked":v["vector"] is not None}
                    for k,v in people.items()]
        if op == "match":
            return identify(people,reference(a.photo,a.face,a.models)["vector"])
        name = project.required(a.name)
        if op == "create":
            require(name not in people, "already exists")
            people[name] = dict(id=uuid.uuid4().hex,looks={},revision=0,vector=None)
        require(name in people, "unknown profile")
        person = people[name]
        if op in ("delete","detach"):
            require(a.confirm==name, "repeat profile name to confirm")
            if op == "delete":
                del people[name]
            else:
                person["vector"] = None
        elif op == "attach":
            require(person["vector"] is None, "detach previous reference first")
            ref = reference(a.photo,a.face,a.models)
            require(a.consent == ref["token"], "confirm the exact photo and selected face")
            person["vector"] = ref["vector"]
        elif op != "create":
            scene = project.required(a.scene)
            looks = person["looks"]
            patch = read_look(a.look) if getattr(a,"look",None) else {}
            if op in ("show","export"):
                values = looks.get(scene,looks.get("default"))
                require(values is not None, "no confirmed calibration")
                if op=="export":
                    write_look(a.file,values)
                    return {"exported":True}
                return dict(controls={**values,**patch},temporary=bool(patch),
                            scene=scene if scene in looks else "default")
            base = looks.get(scene,looks.get("default", {}))
            choices = variants_for(base,patch)
            for item in choices:
                item["choice"] = fingerprint([person["id"],name,scene,person["revision"],patch,item])
            if op=="plan":
                return {"options":choices}
            chosen = next((v for v in choices if v["choice"]==a.choice),None)
            require(chosen is not None, "unknown or stale calibration choice")
            looks[scene] = chosen["controls"]
        person["revision"] += 1
        project.save(path,obj)
        return {"action":op,"saved":True}
