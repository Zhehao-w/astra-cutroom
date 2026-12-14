"""Map source time to a compact, constant-rate portrait intermediate."""
from bisect import bisect_right
import math
from timeline import require


def span(node, fps):
    # Seek to the first sample at or after the in point, as for a full master.
    src = node.get("video_src", node["src"])
    first = math.ceil(src*fps-1e-8)
    end = src + node["speed"]*(node["length"]-node.get("video_gap", 0))
    stop = first+1 if node["freeze"] else max(first+1,math.ceil(end*fps-1e-8))
    return first,stop


def mapping(plan, source, ids, fps, total):
    picked = [n for n in plan["clips"] if n.get("asset")==source and n["visual"]
              and (not ids or n["id"] in ids)]
    require(picked and (not ids or len(picked)==len(ids)), "select distinct video clips of this source")
    ranges = []
    for start,end in sorted(span(n,fps) for n in picked):
        require(start<total and end<=total+1,"clip exceeds portrait video")
        end = min(total,end)
        if ranges and start<=ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1],end)
        else:
            ranges.append([start,end])
    return dict(fps=fps,total=total,ranges=ranges)


def offset(node, layout):
    """Return the local seek time and the exact number of available pictures."""
    fps = layout["fps"]
    start,end = span(node,fps)
    if end==layout["total"]+1:
        end -= 1
    packed = 0
    for lo,hi in layout["ranges"]:
        if lo<=start<end<=hi:
            # Matroska timestamps are rounded to milliseconds.
            return max(0,(packed+start-lo)/fps-.00051),end-start
        packed += hi-lo
    raise ValueError("clip outside portrait ranges, rebuild master")


def selection(times, layout):
    """Use the same nearest-PTS rule as Clock, even for duplicated VFR frames."""
    require(times and all(a<b for a,b in zip(times,times[1:])), "invalid presentation times")
    boundaries = [math.ceil(((a+b)/2-times[0])*layout["fps"]-1e-8)
                  for a,b in zip(times,times[1:])]
    copies = {}
    blocks = []
    for lo,hi in layout["ranges"]:
        first,last = bisect_right(boundaries,lo),bisect_right(boundaries,hi-1)
        for i in range(first,last+1):
            start = max(lo,boundaries[i-1]) if i else lo
            end = min(hi,boundaries[i]) if i<len(boundaries) else hi
            copies[i] = copies.get(i,0)+end-start
        if blocks and first<=blocks[-1][1]+1:
            blocks[-1][1] = last
        else:
            blocks.append([first,last])
    return copies,blocks
