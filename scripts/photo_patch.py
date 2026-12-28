"""Prepare a private editing region or apply an explicitly supplied candidate offline."""
import hashlib

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageOps

import media
from grade import value
from photo_edit import rect, selection
from timeline import fields, fingerprint, integer, require


def region(image, spec, base):
    w,h = image.size
    require(("mask" in spec)!=("expand" in spec),"choose either mask or expand")
    if "expand" in spec:
        require("protect" not in spec,"expansion already protects the entire original")
        border = tuple(integer(n,0,4096) for n in spec["expand"])
        require(len(border)==4 and any(border),"expand needs left, top, right, bottom")
        l,t,r,b = border
        require(not Image.MAX_IMAGE_PIXELS or (w+l+r)*(h+t+b)<=Image.MAX_IMAGE_PIXELS,
                "expanded image too large")
        mask = Image.new("L",(w+l+r,h+t+b),255)
        mask.paste(0,(l,t,l+w,t+h))
        canvas = ImageOps.expand(image,border)
    else:
        rgb = np.asarray(image)
        coverage = selection(spec["mask"],rgb,base)
        if "protect" in spec:
            coverage[selection(spec["protect"],rgb,base)>0] = 0
        require(coverage.any() and not coverage.all(),"select a nonempty, partial region")
        mask = Image.fromarray(coverage)
        canvas = image
    padding = integer(spec.get("padding",128),0,max(4096,*canvas.size))
    x,y,r,b = mask.getbbox()
    box = (max(0,x-padding),max(0,y-padding),min(canvas.width,r+padding),min(canvas.height,b+padding))
    return canvas,box,mask.crop(box)


def align(candidate, target, mask, spec):
    if "candidate_crop" in spec:
        candidate = candidate.crop(rect(spec["candidate_crop"],candidate.size))
    resize = spec.get("resize",False)
    require(type(resize) is bool,"resize must be boolean")
    if candidate.size!=target.size:
        require(resize,"candidate must match the context size, or explicitly resize")
        candidate = candidate.resize(target.size,Image.Resampling.LANCZOS)
    dx,dy = spec.get("offset",[0,0])
    w,h = target.size
    integer(dx,-w,w)
    integer(dy,-h,h)
    x,y,r,b = mask.getbbox()
    require(dx<=x and dy<=y and r<=w+dx and b<=h+dy,"offset leaves uncovered pixels")
    candidate = candidate.crop((-dx,-dy,w-dx,h-dy))
    strength = value(spec.get("match",0))
    if strength:
        # Estimate a bounded RGB correction from unmodified pixels just outside the mask.
        coverage = np.asarray(mask)
        ring = (cv2.dilate(coverage,np.ones((17,17),np.uint8))>0)&(coverage==0)
        ring[:max(0,dy)] = False
        ring[max(0,h+dy):] = False
        ring[:,:max(0,dx)] = False
        ring[:,max(0,w+dx):] = False
        require(ring.sum()>=16,"insufficient context for color matching")
        diff = np.asarray(target)[ring].astype(np.float32)-np.asarray(candidate)[ring]
        correction = np.clip(np.median(diff,axis=0),-32,32)*strength
        candidate = candidate.point([int(np.clip(round(n+d),0,255)) for d in correction for n in range(256)])
    return candidate


def run(image, spec, base, directory, source_digest, decode, info):
    require(image.mode=="RGB","patch needs an opaque RGB base")
    fields(spec,"mode mask protect expand padding binding candidate candidate_crop resize offset match opacity")
    mode = spec["mode"]
    require(mode in ("prepare","apply"),"choose prepare or apply")
    if mode=="prepare":
        fields(spec,"mode mask protect expand padding")
    canvas,box,mask = region(image,spec,base)
    context = canvas.crop(box)
    binding = fingerprint(["patch-v1",source_digest,canvas.size,box,
                           hashlib.sha256(canvas.tobytes()).hexdigest(),
                           hashlib.sha256(mask.tobytes()).hexdigest()])
    report = dict(mode=mode,binding=binding,box=list(box),size=list(context.size))
    info["patch"] = report
    mask.save(directory/"mask.png")
    if mode=="prepare":
        context.save(directory/"input.png")
        tint = Image.new("RGB",context.size,(243,48,126))
        Image.composite(tint,context,mask.point(lambda v:v*.5)).save(directory/"selection.png")
        return image

    require(spec.get("binding")==binding,"patch binding changed, prepare and inspect the region again")
    candidate,alpha,_ = decode(base/spec["candidate"],False)
    require(alpha is None or alpha.getextrema()==(255,255),"provide an opaque candidate")
    candidate = align(candidate,context,mask,spec)
    opacity = value(spec.get("opacity",1))
    require("expand" not in spec or opacity==1,"expansion needs full opacity")
    weight = mask.point(lambda v:v*opacity)
    require(weight.getbbox(),"zero effective patch opacity")
    merged = Image.composite(candidate,context,weight)
    delta = ImageChops.difference(merged,context)
    outside = mask.point(lambda v:0 if v else 255)
    require(not any(ImageChops.multiply(channel,outside).getbbox() for channel in delta.split()),
            "changed pixels outside mask")
    report["changed_box"] = delta.getbbox()
    del delta, outside, candidate
    report["candidate_sha256"] = media.digest(base/spec["candidate"])
    output = canvas.copy()
    output.paste(merged,box)
    # Keep large outpaint comparisons portable. Full pixels stay in the verified output.
    context.thumbnail((2400,2400))
    merged.thumbnail((2400,2400))
    comparison = Image.new("RGB",(2*context.width,context.height))
    comparison.paste(context)
    comparison.paste(merged,(context.width,0))
    comparison.save(directory/"patch-review.png")
    return output
