"""Portable display-referred looks, sampled once into a cube for FFmpeg."""
import colorsys
import hashlib
import math
import json
import re

import media
import effects
from timeline import fields, number, require


def unit(x):
    return max(0., min(1., x))


def value(x, lo=0, hi=1):
    return float(number(x, lo, hi))


def curve(points):
    require(isinstance(points, list) and 2 <= len(points) <= 64, "curve needs 2..64 points")
    pts = [(value(x), value(y)) for x, y in points]
    require(pts[0][0] == 0 and pts[-1][0] == 1 and
            all(a[0] < b[0] for a, b in zip(pts, pts[1:])), "curve x must increase from 0 to 1")
    return pts


def sample(points, x):
    for (a, b), (c, d) in zip(points, points[1:]):
        if x <= c:
            return b + (x-a)*(d-b)/(c-a)
    return points[-1][1]


def normalize(raw, when=None):
    fields(raw, "exposure temperature tint shadows highlights gamma contrast saturation vibrance "
           "fade skin curves hsl gains lift lut mix keys mask glow grain")
    layer = {}
    for k, limits in {
        "exposure": (-5, 5), "temperature": (-1, 1), "tint": (-1, 1),
        "shadows": (-1, 1), "highlights": (-1, 1), "gamma": (.2, 5),
        "contrast": (0, 3), "saturation": (0, 3), "vibrance": (-1, 1),
        "fade": (0, 1), "skin": (0, 1), "mix": (0, 1), "glow": (0, 1), "grain": (0, 1)
    }.items():
        if k in raw:
            layer[k] = value(raw[k], *limits)
    for k, limits in (("gains", (0, 4)), ("lift", (-1, 1))):
        if k in raw:
            require(isinstance(raw[k], list) and len(raw[k]) == 3, f"{k} requires RGB")
            layer[k] = [value(x, *limits) for x in raw[k]]
    if "lut" in raw:
        require(re.fullmatch("[0-9a-f]{64}", raw["lut"]), "use the imported LUT digest")
        layer["lut"] = raw["lut"]
    if "curves" in raw:
        fields(raw["curves"], "rgb r g b")
        layer["curves"] = {k: curve(v) for k, v in raw["curves"].items()}
    if "hsl" in raw:
        layer["hsl"] = []
        for band in raw["hsl"]:
            fields(band, "hue width shift saturation lightness")
            layer["hsl"].append(dict(hue=value(band["hue"], 0, 360),
                width=value(band["width"], 1, 180), shift=value(band.get("shift", 0), -180, 180),
                saturation=value(band.get("saturation", 1), 0, 3),
                lightness=value(band.get("lightness", 0), -1, 1)))
    if "mask" in raw:
        m = raw["mask"]
        fields(m, "shape x y width height feather invert motion")
        require(m["shape"] in ("ellipse", "box", "linear"), "unknown mask")
        require(type(m.get("invert", False)) is bool, "invert must be boolean")
        layer["mask"] = dict(shape=m["shape"], x=value(m.get("x", .5)), y=value(m.get("y", .5)),
                             width=value(m["width"], .001, 2), height=value(m.get("height", 1), .001, 2),
                             feather=value(m.get("feather", .2), .001, 1), invert=m.get("invert", False))
        if "motion" in m:
            layer["mask"]["motion"] = effects.motion(m["motion"])
    if "keys" in raw:
        require(when is not None, "keys need timeline context")
        keys = [(float(when(at)), value(mix)) for at, mix in raw["keys"]]
        require(2 <= len(keys) <= 64 and all(a[0] < b[0] for a, b in zip(keys, keys[1:])),
                "provide 2..64 increasing key times")
        layer["keys"] = keys
    return layer


def transfer(layer):
    """Build a point transformation in normalized Rec.709 display RGB."""
    ev = 2 ** layer.get("exposure", 0)
    temp, tint = layer.get("temperature", 0), layer.get("tint", 0)
    gains = [g * 2**bias for g, bias in zip(layer.get("gains", [1]*3),
                                            (temp*.55+tint*.2, -tint*.35, -temp*.55+tint*.2))]
    lift = layer.get("lift", [0]*3)
    shadows, highlights = layer.get("shadows", 0), layer.get("highlights", 0)
    gamma, contrast = 1 / layer.get("gamma", 1), layer.get("contrast", 1)
    fade, skin = layer.get("fade", 0), layer.get("skin", 0)
    curves, bands = layer.get("curves", {}), layer.get("hsl", [])
    sat, vibrance = layer.get("saturation", 1), layer.get("vibrance", 0)

    def channel(x, i):
        if ev != 1:
            linear = x/4.5 if x < .081 else ((x+.099)/1.099)**(1/.45)
            linear *= ev
            x = 4.5*linear if linear < .018 else 1.099*linear**.45-.099
        x = unit(x*gains[i]+lift[i])
        x = unit(x + 2*x*(1-x)*(shadows*(1-x) + highlights*x))
        x = unit((x**gamma-.5)*contrast+.5)
        for key in ("rgb", "rgb"[i]):
            if key in curves:
                x = sample(curves[key], x)
        return x*(1-.3*fade)+.18*fade

    def transform(rgb):
        result = tuple(channel(x, i) for i, x in enumerate(rgb))
        if bands or sat != 1 or vibrance:
            h, light, s = colorsys.rgb_to_hls(*result)
            shift, dl = 0., 0.
            mul = sat * (1+vibrance*(1-s))
            for band in bands:
                distance = abs((h*360-band["hue"]+180) % 360-180)
                weight = unit(1-distance/band["width"])*unit(s*8)
                shift += band["shift"]*weight/360
                dl += band["lightness"]*weight
                mul *= 1+(band["saturation"]-1)*weight
            result = colorsys.hls_to_rgb((h+shift) % 1, unit(light+dl), unit(s*mul))
        if skin:
            h, light, s = colorsys.rgb_to_hls(*rgb)
            protect = skin*unit(1-abs(h*360-26)/32)*unit(s*7)*unit((1-s)*4)*unit(light*6)
            result = tuple(a+(b-a)*protect for a, b in zip(result, rgb))
        return result
    return transform


def cube(layer, size=33):
    require(not set(layer).intersection({"lut", "keys", "mask", "grain", "glow"}),
            "export only a point transform, no imported LUT or spatial/temporal effects")
    transform = transfer(layer)
    axis = [i/(size-1) for i in range(size)]
    mix = layer.get("mix", 1)
    rows = [f"LUT_3D_SIZE {size}"]
    for b in axis:
        for g in axis:
            for r in axis:
                rgb = (r, g, b)
                out = transform(rgb)
                rows.append(" ".join(f"{x+(y-x)*mix:.8f}" for x, y in zip(rgb, out)))
    return ("\n".join(rows)+"\n").encode("ascii")


def lut_store(folder):
    store = folder / "luts"
    require(not store.is_symlink(), "unsafe LUT directory")
    store.mkdir(exist_ok=True)
    return store


def store_cube(folder, data):
    name = hashlib.sha256(data).hexdigest()
    path = lut_store(folder) / (name+".cube")
    require(not path.is_symlink(), "unsafe LUT filename")
    if not path.exists():
        with path.open("xb") as f:
            f.write(data)
    require(media.digest(path) == name, "damaged stored LUT")
    return {"lut": name, "file": str(path)}


def read_cube(path):
    require(path.stat().st_size <= 32*1024**2, "LUT exceeds 32 MiB")
    size, rows = None, []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        parts = line.split("#")[0].split()
        if not parts or parts[0] == "TITLE":
            continue
        if parts[0] == "LUT_3D_SIZE":
            require(size is None and len(parts) == 2, "invalid cube header")
            size = int(parts[1])
            require(2 <= size <= 65, "supported cube size 2..65")
            continue
        if parts[0] in ("DOMAIN_MIN", "DOMAIN_MAX"):
            require(list(map(float, parts[1:])) == [int(parts[0] == "DOMAIN_MAX")]*3,
                    "only normalized RGB domains supported")
            continue
        require(size and len(parts) == 3 and len(rows) < size**3, "invalid cube row")
        cols = list(map(float, parts))
        require(all(math.isfinite(x) and -16 <= x <= 16 for x in cols), "invalid cube values")
        rows.append(" ".join(map(str, cols)))
    require(size and len(rows) == size**3, "incomplete cube")
    return size, rows


def import_cube(folder, path):
    size, rows = read_cube(path)
    return store_cube(folder, (f"LUT_3D_SIZE {size}\n"+"\n".join(rows)+"\n").encode())


def weight(layer, offset, local=0):
    terms = [str(layer.get("mix", 1))]
    if "keys" in layer:
        keys = layer["keys"]
        expr = str(keys[0][1])
        for (a, x), (b, y) in zip(keys, keys[1:]):
            expr += f"+({y-x})*clip((T+{offset}-{a})/{b-a},0,1)"
        terms.append(f"({expr})")
    if "mask" in layer:
        m = layer["mask"]
        cx, cy = m["x"], m["y"]
        if "motion" in m:
            cx, cy = (effects.position(m["motion"], axis, f"T+{local}") for axis in (1,2))
        x = f"((X/W-{cx})*2/{m['width']})"
        y = f"((Y/H-{cy})*2/{m['height']})"
        if m["shape"] == "linear":
            expr = f"clip((1+{x})/2,0,1)"
        else:
            radius = f"hypot({x},{y})" if m["shape"] == "ellipse" else f"max(abs({x}),abs({y}))"
            expr = f"clip((1-{radius})/{m['feather']},0,1)"
        terms.append(f"(1-{expr})" if m["invert"] else expr)
    return "*".join(terms)


def graph(layers, folder, work, prefix, offset=0, rgb_only=False):
    """Produce a filter chain with local labels, preserving alpha outside RGB operations."""
    steps = []
    current = "format=gbrp16le"
    if not rgb_only:
        steps = [f"format=gbrap16le,split[{prefix}rgb][{prefix}a]",
                 f"[{prefix}a]alphaextract[{prefix}alpha]"]
        current = f"[{prefix}rgb]" + current
    for i, layer in enumerate(layers):
        tag = f"{prefix}l{i}"
        fx = []
        if "lut" in layer:
            path = lut_store(folder) / (layer["lut"] + ".cube")
            require(not path.is_symlink() and path.is_file(), "missing LUT")
            data = path.read_bytes()
            require(hashlib.sha256(data).hexdigest() == layer["lut"], "LUT checksum mismatch")
            (work / (tag+".cube")).write_bytes(data)
            fx.append(f"lut3d=file={tag}.cube:interp=tetrahedral")
        point = {k:v for k,v in layer.items() if k not in ("mix","mask","keys","lut","grain","glow")}
        if point:
            key = hashlib.sha256(json.dumps(point, sort_keys=True).encode()).hexdigest()
            path = work / (key+".cube")
            if not path.exists():
                path.write_bytes(cube(point))
            fx.append(f"lut3d=file={path.name}:interp=tetrahedral")
        steps.append(f"{current},split[{tag}raw][{tag}fx]")
        current = f"[{tag}fx]" + (",".join(fx) or "null")
        if layer.get("glow"):
            steps.append(f"{current},split[{tag}base][{tag}blur]")
            steps.append(f"[{tag}blur]gblur=sigma=8[{tag}soft]")
            current = f"[{tag}base][{tag}soft]blend=all_mode=screen:all_opacity={layer['glow']}"
        if layer.get("grain"):
            current += f",noise=alls={max(1,round(layer['grain']*24))}:allf=t+u:all_seed=17"
        steps.append(f"{current},format=gbrp16le[{tag}done]")
        current = f"[{tag}raw][{tag}done]blend=all_expr='A+(B-A)*({weight(layer,offset,offset if rgb_only else 0)})'"
    if rgb_only:
        steps.append(current + ",format=gbrp16le")
    else:
        steps += [f"{current}[{prefix}result]", f"[{prefix}result][{prefix}alpha]alphamerge"]
    return ";".join(steps)


def hdr_filters():
    return ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
            "tonemap=tonemap=hable:desat=0", "zscale=t=bt709:m=bt709:r=tv",
            "format=yuv444p16le"]
