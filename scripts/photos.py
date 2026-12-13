"""Independent, versioned SDR stills. No project or persistent face data."""
from functools import lru_cache
import io
import json
from pathlib import Path
import re
import tempfile
import uuid

from PIL import Image, ImageCms, ImageFilter, ImageOps

import grade
import media
import portrait_privacy
import profiles
import project
from timeline import fields, fingerprint, require

SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
OPTIONS = "grade controls crop format quality sdr"
FORMATS = {"png":"PNG","jpg":"JPEG","heic":"HEIF"}


def heif():
    import pillow_heif
    pillow_heif.register_heif_opener()


def decode(path, sdr):
    if path.suffix.lower() in (".heic",".heif"):
        heif()
    with Image.open(path) as src:
        require(src.format in ("JPEG","PNG","HEIF","WEBP"),"unsupported photo format")
        require(getattr(src,"n_frames",1)==1,"expected a single still")
        depth = src.info.get("bit_depth",8)
        if src.format=="PNG":
            with path.open("rb") as raw:
                depth = raw.read(25)[24]
        require(depth<=8 and src.mode in ("RGB","RGBA","L","LA","P"),"unsupported bit depth or mode")
        aux = sorted(src.info.get("aux") or {})
        gain = any("gainmap" in k.lower() for k in aux)
        require(not gain or sdr,"HDR gain map present, explicitly set sdr=true for the base image")
        icc = src.info.get("icc_profile")
        image = ImageOps.exif_transpose(src)
        alpha = image.convert("RGBA").getchannel("A") if (
            "A" in image.getbands() or "transparency" in image.info) else None
        rgb = image.convert("RGB")
        if icc:
            profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            rgb = ImageCms.profileToProfile(rgb,profile,SRGB,outputMode="RGB")
        rgb.info.clear()
        return rgb,alpha,dict(size=list(rgb.size),icc_converted=bool(icc),gain_map_dropped=gain,
                              auxiliary_images_dropped=aux)


@lru_cache(maxsize=8)
def color_table(serialized):
    layer = grade.normalize(json.loads(serialized))
    transform = grade.transfer(layer)
    mix = layer.get("mix",1.)
    def point(r,g,b):
        rgb = (r,g,b)
        return tuple(x+(y-x)*mix for x,y in zip(rgb,transform(rgb)))
    return ImageFilter.Color3DLUT.generate(33,point)


def portrait(path, image, chosen, controls, models, limit, boxes):
    import cv2
    import numpy as np
    import face_analysis
    import retouch

    def capture(row,frame,items):
        sx,sy = (a/b for a,b in zip(image.size,row["size"]))
        require(abs(sx/sy-1)<.01,"analysis orientation mismatch")
        for item in items:
            if item["track"] in chosen:
                expected = boxes[str(item["track"])]
                require(face_analysis.overlap(item["box"],expected)>.9,
                        "face location changed, verify preview again")
            item["points"] = (item["points"]+.5)*np.float32([sx,sy])-.5
            item["box"] = [round(n*k) for n,k in zip(item["box"],(sx,sy,sx,sy))]
            if item["track"] in chosen:
                item["skin"] = cv2.resize(item["skin"],image.size,interpolation=cv2.INTER_LINEAR)
        result.append(retouch.process(np.asarray(image),items,chosen,controls))

    result = []
    with tempfile.TemporaryDirectory() as tmp:
        try:
            face_analysis.analyze(path,models,Path(tmp)/"check",limit,forehead=True,on_frame=capture)
        except cv2.error as exc:
            raise ValueError("portrait processing failed") from exc
    return Image.fromarray(result[0])


def settings(defaults, item):
    fields(item,OPTIONS+" id source faces sha256 size boxes")
    config = dict(format="png",quality=95,sdr=False)
    config.update(defaults)
    config.update(item)
    for key in ("controls","grade"):
        base,over = defaults.get(key,{}),item.get(key,{})
        require(isinstance(base,dict) and isinstance(over,dict),"expected parameter object")
        config[key] = {**base,**over}
    config["controls"] = profiles.controls(config["controls"])
    fields(config["grade"],"exposure temperature tint shadows highlights gamma contrast saturation "
          "vibrance fade skin curves hsl gains lift mix")
    grade.normalize(config["grade"])
    require(config["format"] in FORMATS,"choose png, jpg or heic")
    require(type(config["quality"]) is int and 1<=config["quality"]<=100,"invalid quality")
    require(type(config["sdr"]) is bool,"sdr must be boolean")
    faces = config.get("faces",[])
    require(isinstance(faces,list) and all(type(k) is int and k>0 for k in faces)
            and len(faces)==len(set(faces)),"choose distinct positive face IDs")
    if faces:
        require(config.get("sha256") and type(config.get("size")) is int and
                320<=config["size"]<=2160,"provide faces analysis sha256 and size")
        boxes = config.get("boxes")
        require(isinstance(boxes,dict) and set(boxes)==set(map(str,faces)) and
                all(isinstance(b,list) and len(b)==4 and all(type(v) is int for v in b)
                    for b in boxes.values()),"copy selected boxes from retouch")
        require(any(config["controls"].values()),"missing face controls")
    return config


def export(path, out, config, models):
    image,alpha,info = decode(path,config["sdr"])
    fmt = config["format"]
    require(alpha is None or fmt=="png","use PNG to preserve transparency")
    faces = config.get("faces",[])
    if faces:
        require(models is not None,"selected faces require --models")
        image = portrait(path,image,set(faces),config["controls"],models,config["size"],config["boxes"])
    if config["grade"]:
        image = image.filter(color_table(json.dumps(config["grade"],sort_keys=True)))
    if alpha is not None:
        image.putalpha(alpha)
    crop = config.get("crop")
    if crop is not None:
        require(isinstance(crop,list) and len(crop)==4 and all(type(n) is int for n in crop)
                and 0<=crop[0]<crop[2]<=image.width and 0<=crop[1]<crop[3]<=image.height,
                "crop must be [left,top,right,bottom] inside oriented image")
        image = image.crop(crop)
    options = dict(icc_profile=SRGB.tobytes())
    if fmt!="png":
        options["quality"] = config["quality"]
    if fmt=="heic":
        heif()
        options["chroma"] = "444"
    if fmt=="jpg":
        options["subsampling"] = 0
    image.info.clear()
    image.save(out,format=FORMATS[fmt],**options)
    with Image.open(out) as check:
        check.load()
        require(check.size==image.size and check.info.get("icc_profile")==options["icc_profile"]
                and not check.getexif() and not check.info.get("xmp"),"export verification failed")
    return dict(info,output_size=list(image.size),color="sRGB",faces=faces)


def one(item, defaults, base, directory, models):
    config = settings(defaults,item)
    require(isinstance(config["source"],str) and config["source"],"expected a source path")
    path = (base/config["source"]).resolve(strict=True)
    digest = media.digest(path)
    require(config.get("sha256",digest)==digest,"source changed, check face selection again")
    key = fingerprint(["photo-v1",digest,config])
    prefix = "photo-"+key+"-"
    name = "image."+config["format"]
    for folder in directory.glob(prefix+"*"):
        if folder.is_symlink() or not folder.is_dir():
            continue
        file,receipt = folder/name,folder/"receipt.json"
        if file.is_symlink() or receipt.is_symlink() or not file.is_file():
            continue
        try:
            record = project.read(receipt)
            if (isinstance(record,dict) and record.get("key")==key and
                    record.get("output_sha256")==media.digest(file)):
                return dict(status="reused",file=str(file))
        except (ValueError,OSError):
            continue
    target = directory/(prefix+uuid.uuid4().hex[:12])
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        ready = Path(tmp)/"ready"
        ready.mkdir(mode=0o700)
        portrait_privacy.mark(ready)
        details = export(path,ready/name,config,models)
        require(media.digest(path)==digest,"source changed during export")
        record = dict(key=key,source_sha256=digest,output_sha256=media.digest(ready/name),**details)
        (ready/"receipt.json").write_text(json.dumps(record,indent=2),encoding="utf8")
        ready.rename(target)
    return dict(status="created",file=str(target/name),**details)


def batch(a):
    plan = project.read(a.plan)
    fields(plan,"defaults items")
    defaults = plan.get("defaults",{})
    fields(defaults,OPTIONS)
    items = plan["items"]
    require(isinstance(items,list) and items,"provide at least one photo")
    ids = [item.get("id") if isinstance(item,dict) else None for item in items]
    require(all(isinstance(k,str) and re.fullmatch("[A-Za-z0-9_-]{1,64}",k) for k in ids)
            and len(set(ids))==len(ids),"use unique photo ids")
    require(not a.directory.is_symlink(),"output directory cannot be a link")
    a.directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    results = {}
    for key,item in zip(ids,items):
        try:
            results[key] = one(item,defaults,a.plan.resolve().parent,a.directory,a.models)
        except (OSError,ValueError,TypeError,KeyError,ImportError,ImageCms.PyCMSError,
                Image.DecompressionBombError,RuntimeError,OverflowError,IndexError,SyntaxError) as exc:
            results[key] = dict(status="failed",error=str(exc))
    report = dict(failed=sum(r["status"]=="failed" for r in results.values()),results=results)
    log = a.directory/("batch-"+uuid.uuid4().hex+".json")
    with log.open("x",encoding="utf8") as stream:
        json.dump(report,stream,indent=2)
    return dict(report,report=str(log))
