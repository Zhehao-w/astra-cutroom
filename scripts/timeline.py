"""Compile creative timing relationships into a frame/sample plan."""
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
import re

import media
import project


def fingerprint(data):
    raw = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(obj, allowed):
    require(isinstance(obj, dict), "expected an object")
    extra = set(obj) - set(allowed.split())
    require(not extra, f"unknown fields: {sorted(extra)}")


def number(value, low=0, high=86400):
    try:
        n = Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        raise ValueError(f"invalid number: {value}") from None
    require(low <= n <= high, f"{value} outside [{low}, {high}]")
    return n


def integer(value, low, high):
    require(type(value) is int and low <= value <= high, f"expected integer {low}..{high}")
    return value


def authorize(p, draft, preview):
    revision = integer(draft["revision"], 1, len(p["plans"]))
    require(revision == p["active"], "proposal revision is stale")
    if p["stage"] == "trial_only":
        require(preview and p["events"][-1].get("trial_hash") == fingerprint(draft),
                "trial requires the exact approved preview timeline")
    else:
        require(p["stage"] == "approved", "proposal not approved")


def track_window(p, key, kind, windows):
    if (key, kind) not in windows:
        asset = p["assets"][key]
        if "origin" not in asset:
            # Upgrade metadata for projects scanned before per-stream checks.
            asset.update(media.probe(project.source(p, key)))
        track = next(t for t in asset["tracks"] if t["codec_type"] == kind)
        origin = asset["origin"]
        start = Fraction(str(track.get("start_time", origin))) - Fraction(str(origin))
        duration = Fraction(str(track.get("duration", 0)))
        if duration > 0:
            end = start + duration
        else:
            end = Fraction(str(media.packet_end(project.source(p, key), track["index"], origin)))
        windows[key, kind] = (max(0, start), end)
    return windows[key, kind]


def compile_plan(p, draft):
    import effects
    from grade import normalize
    fields(draft, "revision width height fps beats clips grade asset_grades scene_grades loudness")
    revision = integer(draft["revision"], 1, len(p["plans"]))
    require(revision == p["active"], "inactive proposal")
    w, h = (integer(draft[k], 16, 8192) for k in ("width", "height"))
    require(not (w % 2 or h % 2), "even dimensions required")
    fps = number(draft["fps"], 1, 120)
    beats = [number(x) for x in draft.get("beats", [])]
    require(beats == sorted(set(beats)), "beat times must increase")
    clips = draft["clips"]
    require(isinstance(clips, list) and clips, "expected nonempty clips")
    nodes, starts, windows = {}, {}, {}
    warnings = []
    for c in clips:
        fields(c, "id start duration asset in speed freeze box zoom gain fade_in fade_out "
                  "brightness contrast saturation text font size y color stream grade scene motion picture mix portrait")
        k = project.required(c["id"])
        require(k == c["id"] and k not in nodes, f"invalid or duplicate ID {k}")
        length = number(c["duration"], 1 / fps)
        node = {"id": k, "length": length}
        for side in ("fade_in", "fade_out"):
            node[side] = number(c.get(side, 0))
        require(node["fade_in"] + node["fade_out"] <= length, f"{k}: fades exceed duration")
        if "text" in c:
            fields(c, "id start duration text font size y color")
            if "font" in c:
                font = c["font"]
                require(font in p["plans"][revision-1]["sources"] and
                        p["assets"].get(font,{}).get("kind")=="font","unknown proposal font")
                node["font"] = font
            color = c.get("color", "FFFFFF")
            require(re.fullmatch("[0-9a-fA-F]{6}", color), "expected RRGGBB")
            node.update(kind="text", text=project.required(c["text"]), color=color,
                        size=float(number(c.get("size", .06), .01, .5)),
                        y=float(number(c.get("y", .85), 0, 1)))
        else:
            key = c["asset"]
            require(key in p["plans"][revision-1]["sources"] and key in p["assets"],
                    f"{k}: asset not in proposal")
            asset = p["assets"][key]
            require("font" not in c and asset["kind"]!="font","fonts belong on titles")
            kind = asset["kind"]
            stream = c.get("stream", "audio" if kind == "audio" else "both")
            require(stream in ("audio", "video", "both"), "invalid stream")
            audio = any(t["codec_type"] == "audio" for t in asset["tracks"])
            require(stream != "audio" or audio, f"{k}: missing sound")
            require(kind != "audio" or stream == "audio", f"{k}: audio only")
            speed = number(c.get("speed", 1), .25, 4)
            src = number(c.get("in", 0))
            freeze = c.get("freeze", False)
            require(type(freeze) is bool, "freeze must be boolean")
            if kind == "image":
                require(src == 0 and speed == 1 and not freeze, "still uses duration only")
            else:
                limit = number(asset["duration"], 0, 10**9)
                require(src < limit and (freeze or src + length * speed <= limit),
                        f"{k}: source range outside duration")
            if freeze:
                require(stream != "audio" and speed == 1, "freeze requires a video frame")
            box = [number(x, 0, 1) for x in c.get("box", [0, 0, 1, 1])]
            require(len(box) == 4, "expected x,y,width,height")
            x, y, bw, bh = box
            require(x+bw <= 1 and y+bh <= 1 and bw*w >= 2 and bh*h >= 2,
                    f"{k}: invalid box")
            zoom = number(c.get("zoom", 1), 1, 5)
            require(zoom == 1 or kind == "image", "zoom currently requires a still")
            node.update(kind=kind, asset=key, src=src, speed=speed, freeze=freeze,
                        visual=stream != "audio", audio=audio and stream != "video" and not freeze,
                        gain=float(number(c.get("gain", 1), 0, 8)), box=list(map(float, box)),
                        zoom=float(zoom), brightness=float(number(c.get("brightness", 0), -1, 1)),
                        contrast=float(number(c.get("contrast", 1), 0, 3)),
                        saturation=float(number(c.get("saturation", 1), 0, 3)))
            end = src + length * speed
            if node["visual"] and kind == "video":
                lo, hi = track_window(p, key, "video", windows)
                # Sub-frame encoder offsets must not rule out the very first freeze frame.
                valid = src + 1/(2*fps) >= lo if freeze else end > lo and end <= hi + speed/fps
                require(src < hi and valid,
                        f"{k}: outside video track [{float(lo):.6f}, {float(hi):.6f})")
                node["video_src"] = max(0, src-lo)
                node["video_gap"] = 0 if freeze else max(0, lo-src)/speed
                if node["video_gap"]*fps >= Fraction(1,2):
                    warnings.append(f"{k}: picture starts {float(node['video_gap']):.6f}s into clip")
            if node["audio"]:
                lo, hi = track_window(p, key, "audio", windows)
                if src >= hi or end <= lo:
                    require(stream != "audio" and kind != "audio", f"{k}: outside audio track")
                    node["audio"] = False
                    warnings.append(f"{k}: no overlapping audio, video only")
                elif lo-src > speed/(2*fps) or end > hi + speed/fps:
                    warnings.append(f"{k}: partial audio track, check silence")
            if "portrait" in c:
                require(kind=="video" and node["visual"] and isinstance(c["portrait"],str)
                        and re.fullmatch("[0-9a-f]{64}",c["portrait"]),"invalid portrait video binding")
                node["portrait"] = c["portrait"]
            effects.compile_clip(c, node)
        nodes[k] = node
        starts[k] = c["start"]

    def when(a):
        if not isinstance(a, dict):
            t = number(a)
        else:
            offset = number(a.get("offset", 0), -86400)
            if "beat" in a:
                fields(a, "beat offset")
                t = beats[integer(a["beat"], 0, len(beats)-1)]
            else:
                fields(a, "clip edge source offset")
                ref = a["clip"]
                require(ref in nodes, f"missing anchor {ref}")
                parent = nodes[ref]
                t = parent["time"]
                if "source" in a:
                    require("edge" not in a and parent["kind"] in ("video", "audio")
                            and not parent["freeze"], "invalid source anchor")
                    rel = (number(a["source"]) - parent["src"]) / parent["speed"]
                    require(0 <= rel < parent["length"], "source anchor cropped out")
                    t += rel
                else:
                    edge = a.get("edge", "start")
                    require(edge in ("start", "end"), "invalid edge")
                    if edge == "end":
                        t += parent["length"]
            t += offset
        require(0 <= t < 86400, "invalid start")
        return t

    graph = TopologicalSorter()
    for k, anchor in starts.items():
        if isinstance(anchor, dict) and "clip" in anchor:
            ref = anchor["clip"]
            require(ref in nodes, f"missing anchor {ref}")
            graph.add(k, ref)
        else:
            graph.add(k)
    try:
        for k in graph.static_order():
            n = nodes[k]
            t = n["time"] = when(starts[k])
            n["first"] = round(t * fps)
            n["stop"] = round((t + n["length"]) * fps)
            n["sample"] = round(t * 48000)
            n["samples"] = round((t + n["length"]) * 48000) - n["sample"]
            if n.get("video_gap"):
                n["picture_first"] = round((t + n["video_gap"]) * fps)
                require(n["picture_first"] < n["stop"], f"{k}: no video frame in selection")
    except CycleError as exc:
        raise ValueError(f"cyclic anchor {exc.args[1][0]}") from None
    asset_grades = draft.get("asset_grades", {})
    scene_grades = draft.get("scene_grades", {})
    require(isinstance(asset_grades, dict) and isinstance(scene_grades, dict), "expected grade maps")
    used_assets, used_scenes = set(), set()
    for c in clips:
        n = nodes[c["id"]]
        if not n.get("visual"):
            require(not ({"scene", "grade"} & c.keys()), "only picture clips support grading")
            continue
        used_assets.add(n["asset"])
        scene = c.get("scene")
        if scene is not None:
            used_scenes.add(project.required(scene))
        n["layers"] = []
        for layers in (asset_grades.get(n["asset"], []), c.get("grade", []),
                       scene_grades.get(scene, []), draft.get("grade", [])):
            require(isinstance(layers, list), "grade must be an ordered layer list")
            n["layers"].extend(normalize(layer, when) for layer in layers)
    require(set(asset_grades) <= used_assets, "unused grade asset")
    require(set(scene_grades) <= used_scenes, "unused grade scene")
    require(any(n.get("visual") or n["kind"] == "text" for n in nodes.values()),
            "add an image, video or title to the audio")
    for k, n in nodes.items():
        trigger = n.get("mix", {}).get("duck")
        if trigger is not None:
            require(trigger != k and trigger in nodes and nodes[trigger].get("audio"),
                    "duck requires a different audio clip")
            require("duck" not in nodes[trigger].get("mix", {}), "use a dry duck trigger")
            t = nodes[trigger]
            require(max(t["sample"], n["sample"]) < min(t["sample"]+t["samples"], n["sample"]+n["samples"]),
                    "duck clips do not overlap")
    master = {}
    if "loudness" in draft:
        require(any(n.get("audio") for n in nodes.values()), "loudness requires audio")
        master["loudness"] = float(number(draft["loudness"], -36, -10))
    for k, n in nodes.items():
        if n["kind"] == "text" and not any(
            v.get("visual") and v.get("picture_first", v["first"]) <= n["first"] < v["stop"] for v in nodes.values()
        ):
            warnings.append(f"{k}: title starts outside picture, verify intentional black background")
    return {**master, "warnings": warnings, "revision": revision, "width": w, "height": h, "fps": str(fps),
            "frames": max(n["stop"] for n in nodes.values()), "digest": fingerprint(draft),
            "clips": [{k: float(v) if isinstance(v, Fraction) else v for k, v in n.items()}
                      for n in nodes.values()]}
