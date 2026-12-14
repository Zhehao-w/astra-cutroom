"""Validated, optional clip operations. Expressions contain numeric literals only."""
import re

import toolbox

from timeline import fields, number, require


def motion(raw):
    require(isinstance(raw, list) and 2 <= len(raw) <= 64, "expected 2..64 motion keys")
    keys = [[float(number(t)), float(number(x, 0, 1)), float(number(y, 0, 1))]
            for t, x, y in raw]
    require(all(a[0] < b[0] for a, b in zip(keys, keys[1:])), "motion times must increase")
    return keys


def position(keys, axis, clock):
    # Piecewise linear, clamped at both ends. Balanced tree limits evaluator depth.
    def segment(i, j):
        a, b = keys[i], keys[j]
        if j == i+1:
            return f"({a[axis]}+({b[axis]-a[axis]})*clip(({clock}-{a[0]})/{b[0]-a[0]},0,1))"
        mid = (i+j)//2
        return f"if(lt({clock},{keys[mid][0]}),{segment(i,mid)},{segment(mid,j)})"
    return segment(0, len(keys)-1)


def options(raw, limits):
    fields(raw, " ".join(limits))
    return {key: float(number(v, *limits[key])) for key, v in raw.items()}


def compile_clip(c, n):
    import grade
    if "motion" in c:
        require(n["visual"], "motion requires picture")
        n["motion"] = motion(c["motion"])
    if "picture" in c:
        require(n["visual"], "picture requires visual stream")
        raw = c["picture"]
        fields(raw, "stabilize tilt denoise sharpen key matte opacity crop cover background")
        fx = options({k:v for k,v in raw.items() if k not in ("key","matte","stabilize","cover")},
                     dict(background=(.01,1), tilt=(-45,45), denoise=(0,10), sharpen=(0,1.5), opacity=(0,1), crop=(0,.3)))
        if "cover" in raw:
            anchor = raw["cover"]
            require(isinstance(anchor,list) and anchor,"cover needs [x,y] or timed anchors")
            if isinstance(anchor[0],list):
                require(n["kind"]=="video" and not n["freeze"],"moving cover needs moving video")
                fx["cover"] = motion(anchor)
            else:
                require(len(anchor)==2,"expected two cover coordinates")
                fx["cover"] = [float(number(v,0,1)) for v in anchor]
        if "stabilize" in raw:
            require(type(raw["stabilize"]) is bool and n["kind"] == "video" and not n["freeze"],
                    "stabilize requires moving video and a boolean")
            fx["stabilize"] = raw["stabilize"]
        if "background" in raw:
            require(n["kind"] == "video" and not n["freeze"] and "key" not in raw,
                    "static background removal needs video and excludes chromakey")
        if "key" in raw:
            key = raw["key"]
            fields(key, "color similarity blend")
            require(re.fullmatch("[0-9a-fA-F]{6}", key["color"]), "expected key color RRGGBB")
            fx["key"] = dict(color=key["color"], similarity=float(number(key.get("similarity", .1), .01, 1)),
                             blend=float(number(key.get("blend", .06), 0, 1)))
        if "matte" in raw:
            fx["matte"] = grade.normalize({"mask": raw["matte"]})["mask"]
        n["picture"] = fx
    if "mix" in c:
        require(n["audio"], "mix requires audio stream")
        raw = c["mix"]
        fields(raw, "denoise highpass presence compress pan echo center duck dialogue "+" ".join(toolbox.AUDIO))
        fx = options({k:v for k,v in raw.items() if k not in ("duck","center") and k not in toolbox.AUDIO},
                     dict(dialogue=(0,3), denoise=(.01,40), highpass=(20,500), presence=(-12,12),
                          compress=(1,20), pan=(-1,1), echo=(.01,.8)))
        if "center" in raw:
            require(raw["center"] in ("keep","remove","voice"), "expected keep, remove or voice")
            require("dialogue" not in raw, "choose center processing or dialogue enhancement")
            fx["center"] = raw["center"]
        if "duck" in raw:
            require(isinstance(raw["duck"], str), "expected trigger ID")
            fx["duck"] = raw["duck"]
        fx.update(toolbox.compile_audio(raw))
        n["mix"] = fx


def cover(anchor, width, height, speed):
    """Crop in display orientation, before resizing. Traverse only excess pixels."""
    if isinstance(anchor[0],list):
        x,y = (position(anchor,axis,f"(t/{speed})") for axis in (1,2))
    else:
        x,y = anchor
    ratio = f"({width}/{height}/if(gt(sar,0),sar,1))"
    return (f"crop=w='max(2,2*trunc(min(iw,ih*{ratio})/2))':"
            f"h='max(2,2*trunc(min(ih,iw/{ratio})/2))':"
            f"x='(iw-ow)*({x})':y='(ih-oh)*({y})':exact=1")


def repair(fx):
    steps = []
    if fx.get("stabilize"):
        steps.append("deshake=edge=mirror")
    if fx.get("tilt"):
        steps.append(f"rotate={fx['tilt']}*PI/180:fillcolor=black")
    if fx.get("crop"):
        steps.append(f"crop=trunc(iw*{1-fx['crop']}/2)*2:trunc(ih*{1-fx['crop']}/2)*2")
    if fx.get("denoise"):
        steps.append(f"hqdn3d={fx['denoise']}")
    if fx.get("sharpen"):
        steps.append(f"unsharp=5:5:{fx['sharpen']}:5:5:0")
    return steps


def composite(fx, tag, w, h, fps, count):
    import grade
    steps = []
    if "background" in fx:
        steps.append(f"backgroundkey=threshold=1:similarity={fx['background']}:blend=0.04")
    if "key" in fx:
        k = fx["key"]
        steps.append(f"chromakey=0x{k['color']}:{k['similarity']}:{k['blend']}")
    if "matte" in fx:
        # Sample one double-size feathered mask, then animate a crop instead
        # of evaluating every motion key at every pixel of every output frame.
        m = fx["matte"]
        fixed = dict(m, x=.5, y=.5, width=m["width"]/2, height=m["height"]/2)
        keys = fixed.pop("motion", None)
        cx, cy = ((position(keys, axis, "t") for axis in (1, 2)) if keys else (m["x"], m["y"]))
        expr = grade.weight({"mask":fixed}, 0)
        steps.append(
            f"format=yuva444p,split[{tag}src][{tag}alphaIn];"
            f"[{tag}alphaIn]alphaextract[{tag}old];"
            f"nullsrc=size={2*w}x{2*h}:r={fps},format=gray,trim=end_frame=1,"
            f"geq=lum='255*({expr})',loop=loop=-1:size=1:start=0,trim=end_frame={count},"
            f"settb=expr=1/({fps}),setpts=N,crop={w}:{h}:x='round({w}*(1-{cx}))':"
            f"y='round({h}*(1-{cy}))'[{tag}mask];"
            f"[{tag}old][{tag}mask]blend=all_mode=multiply[{tag}matte];"
            f"[{tag}src][{tag}matte]alphamerge")
    if "opacity" in fx:
        steps.append(f"colorchannelmixer=aa={fx['opacity']}")
    return steps


def audio(fx):
    steps = []
    if fx.get("center") in ("keep", "remove"):
        sign = "+" if fx["center"] == "keep" else "-"
        channel = f"0.5*c0{sign}0.5*c1"
        steps.append(f"pan=stereo|c0={channel}|c1={channel}")
    if "highpass" in fx:
        steps.append(f"highpass=f={fx['highpass']}")
    steps.extend(toolbox.filters(fx))
    if "denoise" in fx:
        # 48 kHz impulse measurements. Flush latency before trimming the clip.
        steps.extend(["apad=pad_len=1200", f"afftdn=nr={fx['denoise']}:tn=1",
                      "atrim=start_sample=1200", "asetpts=N/SR/TB"])
    if fx.get("dialogue") or fx.get("center") == "voice":
        pan = "c0=FC|c1=FC" if fx.get("center") == "voice" else "c0=FL+0.5*FC|c1=FR+0.5*FC"
        steps.extend(["apad=pad_len=1536", f"dialoguenhance=original=0:enhance={fx.get('dialogue', 1)}",
                      "pan=stereo|" + pan, "atrim=start_sample=1536", "asetpts=N/SR/TB"])
    if "presence" in fx:
        steps.append(f"equalizer=f=3000:t=q:w=1:g={fx['presence']}")
    if "compress" in fx:
        steps.append(f"acompressor=threshold=0.125:ratio={fx['compress']}:attack=10:release=150")
    if "echo" in fx:
        steps.append(f"aecho=0.8:0.8:45|93:{fx['echo']}|{fx['echo']/2}")
    if "pan" in fx:
        p = fx["pan"]
        steps.append(f"pan=stereo|c0={min(1,1-p)}*c0|c1={min(1,1+p)}*c1")
    return steps


def duck(graph, clips, samples):
    triggers = {}
    for i, n in enumerate(clips):
        key = n.get("mix", {}).get("duck")
        if key is not None:
            triggers.setdefault(key, []).append(i)
    inputs = []
    for i, n in enumerate(clips):
        if not n.get("audio"):
            continue
        label = f"[a{i}]"
        targets = triggers.get(n["id"], [])
        if targets:
            graph.append(label + f"apad=whole_len={samples},asplit={len(targets)+1}[dry{i}]" +
                         "".join(f"[trigger{j}]" for j in targets))
            label = f"[dry{i}]"
        if "duck" in n.get("mix", {}):
            graph.append(label + f"[trigger{i}]sidechaincompress=threshold=0.025:ratio=8:"
                         f"attack=12:release=300[duck{i}]")
            label = f"[duck{i}]"
        inputs.append(label)
    return "".join(inputs)
