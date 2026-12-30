"""Still-image calibration previews. No enrollment, no changes to the source."""
import io
import json
from pathlib import Path
import tempfile

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps, ImageDraw

import contour
import face_analysis
import media
import portrait_privacy
import profiles
import skin_tone
from timeline import require

EYES = ((33,160,158,133,153,144), (362,385,387,263,373,380))
BROWS = ((70,63,105,66,107,55,65,52,53,46), (336,296,334,293,300,276,283,282,295,285))
INNER = (78,191,80,81,82,13,312,311,310,415,308,324,318,402,317,14,87,178,88,95)
OUTER = (61,185,40,39,37,0,267,269,270,409,291,375,321,405,314,17,84,181,91,146)


def feather(mask, width):
    # Interior-only smoothstep keeps eyes, hair and other protected pixels intact.
    d = cv2.distanceTransform((mask>0).astype(np.uint8),cv2.DIST_L2,5)
    a = np.clip(d/max(1,width),0,1)
    return a*a*(3-2*a)


def pose(pts):
    width = float(np.linalg.norm(pts[454]-pts[234]))
    require(width >= 64, "face too small for a reliable preview")
    xaxis = (pts[454]-pts[234])/width
    yaxis = np.array([-xaxis[1],xaxis[0]],np.float32)
    require(yaxis @ (pts[152]-pts[10]) > width*.6, "check face pose")
    return width,xaxis,yaxis


def render_patch(rgb, pts, mask, values, shine=0):
    knobs = dict.fromkeys(profiles.CONTROLS,0.)
    knobs.update(profiles.controls(values))
    if not any(knobs.values()) and not shine:
        return rgb.copy()
    width,xaxis,yaxis = pose(pts)
    h,w = mask.shape
    yy,xx = np.indices((h,w),dtype=np.float32)
    base = rgb.astype(np.float32)
    result = base.copy()
    skin = feather(mask,.061*width)*(mask.astype(np.float32)/255)

    def polygon(indices):
        layer = np.zeros((h,w),np.uint8)
        cv2.fillPoly(layer,[pts[list(indices)].round().astype(np.int32)],255)
        return layer

    def falloff(center,rx,ry):
        dx,dy = xx-center[0],yy-center[1]
        u = (dx*xaxis[0]+dy*xaxis[1])/(width*rx)
        v = (dx*yaxis[0]+dy*yaxis[1])/(width*ry)
        return np.maximum(0,1-u*u-v*v)**2

    def add(weight, color):
        result[:] += weight[:,:,None]*np.asarray(color,dtype=np.float32)

    # Filter only low-contrast residuals. Retain part of the finest texture.
    if knobs["smooth"] or knobs["blemish"]:
        low = cv2.GaussianBlur(base,(0,0),max(.6,.004*width))
        even = cv2.bilateralFilter(low,0,23,max(1,.012*width))
        add(skin*knobs["smooth"], (even-low)+.48*(low-base))
        radius = min(31,2*max(1,round(width*.014))+1)
        median = cv2.medianBlur(rgb,radius).astype(np.float32)
        diff = median-base
        spot = np.clip((diff.mean(axis=2)-3)/15,0,1)
        add(skin*spot*knobs["blemish"]*.8,diff)

    if knobs["evenness"]:
        add(skin*knobs["evenness"],skin_tone.even(base,skin,width))
    if knobs["deyellow"] or knobs["rosy"] or knobs["radiance"]:
        add(skin,skin_tone.correction(result,knobs))

    lum = base.mean(axis=2)
    if shine:
        # Compress the bright end of skin without blurring pores or whitening eyes.
        add(skin*shine*np.clip((lum-165)/90,0,1)**2,[-32,-32,-32])
    add(skin*(1-((lum-128)/128)**2)*knobs["light"],[40,38,37])
    add(skin*knobs["warmth"],[15,2,-13])
    dx = np.zeros_like(xx)
    dy = np.zeros_like(yy)
    for side,eye,brow in zip((-1,1),EYES,BROWS):
        center = pts[list(eye)].mean(axis=0)
        shadow = falloff(center+.085*width*yaxis,.19,.11)
        add(skin*shadow*knobs["under_eye"]*np.clip((215-lum)/100,0,1),[34,32,27])
        cheek = center+width*(.25*yaxis+side*.067*xaxis)
        add(skin*falloff(cheek,.20,.13)*knobs["blush"],[30,-8,1])
        brow_area = feather(polygon(brow),width*.018)
        add(brow_area*knobs["brows"]*np.clip((180-lum)/110,0,1),[-30,-26,-24])
        influence = -.22*knobs["eyes"]*falloff(center,.205,.155)
        dx += (xx-center[0])*influence
        dy += (yy-center[1])*influence
    nose = pts[1]
    across = (xx-nose[0])*xaxis[0]+(yy-nose[1])*xaxis[1]
    narrow = .35*knobs["nose"]*across*falloff(nose,.20,.19)
    dx += narrow*xaxis[0]
    dy += narrow*xaxis[1]
    opening = polygon(INNER)
    lip = feather(polygon(OUTER) & ~opening,.014*width)
    add(lip*knobs["lips"],[32,-9,3])
    white = np.clip((lum-105)/75,0,1)*np.clip((72-np.ptp(base,axis=2))/45,0,1)
    add(feather(opening,.012*width)*white*knobs["teeth"],[16,23,32])

    shaping = any(knobs[key] for key in contour.SHAPE)
    if knobs["eyes"] or knobs["nose"]:
        # Restrict displacements to skin and the interior of the face hull.
        hull = cv2.fillConvexPoly(np.zeros_like(mask),
                                  cv2.convexHull(pts.round().astype(np.int32)),255)
        support = feather(hull,width*.055)
        dx *= support
        dy *= support
    if shaping:
        flow = contour.field(pts,knobs,mask.shape,width,xaxis,yaxis)
        dx += flow[:,:,0]
        dy += flow[:,:,1]
    if shaping or knobs["eyes"] or knobs["nose"]:
        result = cv2.remap(result,xx+dx,yy+dy,cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REFLECT_101)
    return np.clip(result.round(),0,255).astype(np.uint8)


def process(original, faces, chosen, values, people=None):
    output = original.copy()
    require(chosen and chosen <= {f["track"] for f in faces}, "missing selected face")
    for item in faces:
        if item["track"] not in chosen:
            continue
        require(not item["review"], "uncertain face, choose another reference")
        l,t,r,b = item["box"]
        margin = round(max(r-l,b-t)*.22)
        x,y = max(0,l-margin),max(0,t-margin)
        sl = np.s_[y:b+margin,x:r+margin]
        pts = np.asarray(item["points"],np.float32)-np.array([x,y],np.float32)
        overrides = (people or {}).get(str(item["track"]),{})
        controls = {**values,**overrides.get("controls",{})}
        patch = render_patch(original[sl],pts,item["skin"][sl],controls,overrides.get("shine",0))
        for other in faces:
            if other is item:
                continue
            a,c,d,e = other["box"]
            require(not face_analysis.overlap([l,t,r,b],[a,c,d,e]), "overlapping faces need review")
            other_slice = np.s_[max(0,c-y):max(0,e-y+1),max(0,a-x):max(0,d-x+1)]
            patch[other_slice] = original[sl][other_slice]
        changed = (patch!=original[sl]).any(axis=2)
        output[sl][changed] = patch[changed]
    return output


def load_variants(path, compare):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data,dict) and set(data)=={"options"}:
        require(compare and isinstance(data["options"],list) and 1<=len(data["options"])<=3,
                "use --compare with a profile plan")
        variants = []
        for opt in data["options"]:
            require(isinstance(opt,dict) and opt.get("label") in ("lighter","proposed","stronger")
                    and opt["label"] not in [v["label"] for v in variants], "invalid variant")
            variants.append(dict(label=opt["label"],controls=profiles.controls(opt["controls"])))
        return variants
    values = profiles.read_look(path)
    return profiles.variants_for({},values) if compare else [dict(label="proposed",controls=values)]


def preview(a):
    photo = a.photo.resolve()
    require(photo.suffix.lower() in media.IMAGE | {".heif"}, "expected a still portrait")
    require(not a.directory.exists(), "provide a new output directory")
    require(len(set(a.face))==len(a.face) and min(a.face)>0, "choose distinct positive face IDs")
    variants = load_variants(a.look,a.compare)
    digest = media.digest(photo)
    with tempfile.TemporaryDirectory() as temp:
        cache = Path(temp)/"faces"
        face_analysis.analyze(photo,a.models,cache,a.size,details=True,forehead=True)
        record = json.loads((cache/"frames.jsonl").read_text())
        faces = record["faces"]
        for item in faces:
            with Image.open(cache/item["mask"]) as mask:
                item["skin"] = np.array(mask)
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    with Image.open(photo) as source:
        picture = ImageOps.exif_transpose(source).convert("RGB")
        picture.thumbnail((a.size,a.size))
        if source.info.get("icc_profile"):
            icc = ImageCms.ImageCmsProfile(io.BytesIO(source.info["icc_profile"]))
            picture = ImageCms.profileToProfile(picture,icc,srgb,outputMode="RGB")
        original = np.array(picture)
    require(list(picture.size)==record["size"] and digest==media.digest(photo),
            "photo or orientation changed during analysis")
    chosen = set(a.face)
    versions = [(v["label"],process(original,faces,chosen,v["controls"])) for v in variants]
    a.directory.mkdir(mode=0o700,parents=True,exist_ok=False)
    portrait_privacy.mark(a.directory)
    icc = srgb.tobytes()
    for label,frame in versions:
        Image.fromarray(frame).save(a.directory/(label+".png"),icc_profile=icc)
    if a.compare:
        selected = [f["box"] for f in faces if f["track"] in chosen]
        left,top,right,bottom = zip(*selected)
        pad = int(.22*max(b-t for t,b in zip(top,bottom)))
        box = (max(0,min(left)-pad),max(0,min(top)-pad),
               min(picture.width,max(right)+pad),min(picture.height,max(bottom)+pad))
        w,h = box[2]-box[0],box[3]-box[1]
        board = Image.new("RGB",(2*w+24,((len(versions)+2)//2)*(h+44)+8),"#111821")
        draw = ImageDraw.Draw(board)
        for i,(name,frame) in enumerate([("original",original),*versions]):
            x,y = 8+(i%2)*(w+8),8+(i//2)*(h+44)
            board.paste(Image.fromarray(frame).crop(box),(x,y+34))
            draw.text((x+4,y+3),name.upper(),fill="#e8effa",font_size=18)
        board.save(a.directory/"compare.png",icc_profile=icc)
    boxes = {str(f["track"]):f["box"] for f in faces if f["track"] in chosen}
    selection = dict(sha256=digest,size=a.size,faces=sorted(chosen),boxes=boxes)
    return {"directory":str(a.directory),"size":record["size"],"selected":sorted(chosen),
            "selection":selection,
            "variants":variants,"comparison":a.compare}
