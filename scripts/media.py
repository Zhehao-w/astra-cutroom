"""Read-only media inspection and generation of disposable analysis artifacts."""
from fractions import Fraction
import hashlib
import importlib.util
import json
import math
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path


def run(*args, data=None, timeout=120):
    result = subprocess.run(args, input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace")[-800:] or f"{args[0]} failed")
    return result.stdout


def version(tool):
    return run(tool, "-version").decode(errors="replace").splitlines()[0]


def doctor():
    info = {"platform": platform.platform(), "arch": platform.machine(),
            "python": sys.version.split()[0], "interpreter": sys.executable,
            "missing": [], "warnings": []}
    info["numpy_available"] = importlib.util.find_spec("numpy") is not None
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            info["missing"].append(tool)
            continue
        try:
            info[tool] = {"path": shutil.which(tool), "version": version(tool)}
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            info["warnings"].append(str(error))
            info["missing"].append(tool)
    if "ffmpeg" in info:
        for flag, names in {
            "filters": "scale pad tile zscale tonemap lut3d blend gblur noise histogram waveform vectorscope blackdetect freezedetect silencedetect volumedetect chromakey backgroundkey dialoguenhance geq deshake rotate hqdn3d unsharp sidechaincompress afftdn pan acompressor equalizer aecho loudnorm subtitles drawtext",
            "decoders": "h264 hevc aac prores av1 vp9 opus",
            "encoders": "ffv1 png pcm_s16le libx264 libx265 aac h264_nvenc h264_videotoolbox",
        }.items():
            rows = run("ffmpeg", "-hide_banner", "-" + flag).decode(errors="replace")
            found = {line.split()[1] for line in rows.splitlines() if len(line.split()) >= 2}
            info[flag] = {name: name in found for name in names.split()}
        info["compiled_hwaccels"] = run("ffmpeg", "-hide_banner", "-hwaccels").decode().splitlines()[1:]
    for key, cmd in [
        ("gpu", ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"]),
        ("fonts", ["fc-list", ":lang=zh", "family"]),
    ]:
        if key == "gpu" and sys.platform == "darwin":
            cmd = ["system_profiler", "SPDisplaysDataType"]
        elif key == "gpu" and sys.platform == "win32":
            cmd = ["powershell.exe", "-NoProfile", "-Command",
                   "(Get-CimInstance Win32_VideoController).Name"]
        info[key] = None
        if shutil.which(cmd[0]):
            try:
                info[key] = run(*cmd, timeout=15).decode(errors="replace").splitlines()[:20]
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                info["warnings"].append(str(error))
    if info["fonts"] is None:
        import os
        dirs = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
                Path("/System/Library/Fonts"), Path.home() / "Library/Fonts"]
        info["font_files_sample"] = [f.name for d in dirs if d.is_dir()
                                     for f in d.rglob("*") if f.suffix.lower() in (".ttf", ".otf", ".ttc")][:20]
    info["optional_asr"] = shutil.which("whisper-cli")
    return info


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def probe(path):
    raw = json.loads(run("ffprobe", "-v", "error", "-show_format", "-show_streams",
                         "-of", "json", path))
    origin = float(raw["format"].get("start_time", 0))
    tracks = []
    for s in raw.get("streams", []):
        if s["codec_type"] not in ("audio", "video") or s.get("disposition", {}).get("attached_pic"):
            continue
        fields = ("index codec_type codec_name width height pix_fmt color_transfer color_primaries "
                  "color_space avg_frame_rate r_frame_rate time_base duration channels sample_rate start_time")
        t = {k: s[k] for k in fields.split() if k in s}
        if s["codec_type"] == "video":
            angle = next((x["rotation"] for x in s.get("side_data_list", []) if "rotation" in x),
                         s.get("tags", {}).get("rotate", 0))
            t["rotation"] = int(float(angle))
            t["hdr"] = s.get("color_transfer") in ("arib-std-b67", "smpte2084")
        # Matroska DURATION tags contain the stream end timestamp, including its offset.
        if "duration" not in t and "matroska" in raw["format"].get("format_name", ""):
            tag = s.get("tags", {}).get("DURATION", "")
            if re.fullmatch(r"\d+:\d+:\d+(?:\.\d+)?", tag):
                h, m, sec = map(float, tag.split(":"))
                t["duration"] = h*3600 + m*60 + sec - float(t.get("start_time", origin))
        tracks.append(t)
    if not tracks:
        raise ValueError("no playable tracks")
    duration = float(raw["format"].get("duration", 0))
    kind = "video" if any(t["codec_type"] == "video" for t in tracks) else "audio"
    if kind == "video" and not duration and path.suffix.lower() in IMAGE:
        kind = "image"
    elif not math.isfinite(duration) or duration <= 0:
        raise ValueError("unknown duration")
    return {"kind": kind, "duration": duration, "tracks": tracks, "origin": origin}


def packet_end(path, index, origin):
    """Bound memory for long sources without a usable per-stream duration."""
    import tempfile
    with tempfile.TemporaryFile() as rows:
        subprocess.run(["ffprobe", "-v", "error", "-select_streams", str(index),
                        "-show_entries", "packet=pts_time,duration_time", "-of", "csv=p=0",
                        path], stdout=rows, stderr=subprocess.PIPE, check=True, timeout=600)
        rows.seek(0)
        end = None
        for row in rows:
            parts = row.split(b",")
            if len(parts) >= 2 and parts[0] != b"N/A":
                duration = 0 if parts[1].strip() == b"N/A" else float(parts[1])
                end = max(end or 0, float(parts[0]) + duration - origin)
    if end is None or not math.isfinite(end):
        raise ValueError(f"cannot establish duration of stream {index}")
    return end


IMAGE = set(".jpeg .jpg .png .webp .bmp .tif .tiff .heic .avif".split())
MEDIA = IMAGE | set(".mov .mp4 .m4v .mkv .webm .avi .gif .mts .m2ts .mpg .mpeg .ts .3gp "
                    ".mp3 .m4a .wav .flac .opus .ogg .aac .aif .aiff .caf .wma".split())


def interval(asset, start, end):
    duration = asset["duration"]
    end = duration if end is None else end
    if duration == 0 and start == end == 0:
        return start, end
    if not 0 <= start < end <= duration:
        raise ValueError(f"range outside source [0, {duration}]")
    return start, end


def inspect(path, asset, options, dest):
    start, end = interval(asset, options["start"], options["end"])
    audio = options["mode"] == "audio"
    tracks = [t for t in asset["tracks"] if t["codec_type"] == ("audio" if audio else "video")]
    if not tracks:
        raise ValueError("requested stream unavailable")
    track = tracks[0]
    base = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2"]
    mapping = ["-map", f"0:{track['index']}"]
    if audio:
        run(*base, "-ss", str(start), "-i", path, *mapping, "-t", str(end-start),
            "-af","aresample=16000:first_pts=0","-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", dest, timeout=1800)
        log = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", dest,
                              "-af", "volumedetect", "-f", "null", "-"],
                             capture_output=True, timeout=300, check=True).stderr.decode(errors="replace")
        levels = dict(re.findall(r"(mean_volume|max_volume): ([-.0-9]+) dB", log))
        if not levels:
            raise ValueError("audio analysis failed")
        return {"analysis_copy_db": levels, "source_offset": start}

    count = 1 if asset["kind"] == "image" else options["count"]
    if not 1 <= count <= 36:
        raise ValueError("choose 1–36 frames per sheet, repeat for more coverage")
    w, h = (360, 204) if count > 1 else (960, 540)
    width, height = track["width"], track["height"]
    if track["rotation"] % 180:
        width, height = height, width
    if width < height:
        w, h = h, w
    vf = ""
    if track["hdr"]:
        vf = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
              "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")
    vf += f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    frames, times = [], []
    for i in range(count):
        at = start if count == 1 else start + (i + 0.5) * (end-start) / count
        # An accurate forward seek inside the last frame can hit EOF. Back up
        # by a frame for short clips and expose the adjusted sample time.
        try:
            step = float(1 / Fraction(track["avg_frame_rate"]))
        except (ValueError, ZeroDivisionError, KeyError):
            step = 0.04
        for seek_at in dict.fromkeys((at, max(0, at - step))):
            seek = ["-ss", str(seek_at)] if seek_at else []
            frame = run(*base, *seek, "-i", path, *mapping, "-frames:v", "1", "-vf", vf,
                        "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
            if len(frame) == w*h*3:
                break
        else:
            raise ValueError(f"no frame at {at:.3f}s, try an earlier time")
        at = seek_at
        frames.append(frame)
        times.append(round(at, 6))
    cols = math.ceil(math.sqrt(count))
    rows = math.ceil(count / cols)
    run(*base, "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{w}x{h}",
        "-i", "-", "-vf", f"tile={cols}x{rows}:nb_frames={count}", "-frames:v", "1",
        dest, data=b"".join(frames))
    return {"columns": cols, "requested_seconds": times, "hdr_to_sdr": track["hdr"]}


def smoke(info):
    """Probe installed encoders with generated samples. Never choose a device for the user."""
    import tempfile
    import time
    results = {}
    if info["missing"]:
        return {"blocked":info["missing"]}
    with tempfile.TemporaryDirectory() as tmp:
        for codec in ("libx264","h264_nvenc","h264_videotoolbox"):
            if not info["encoders"].get(codec):
                results[codec] = {"status":"unavailable"}
                continue
            path = Path(tmp)/(codec+".mp4")
            start = time.monotonic()
            try:
                run("ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                    "testsrc2=s=1280x720:d=1:r=30","-f","lavfi","-i","sine=d=1:r=48000",
                    "-c:v",codec,"-threads","2","-c:a","aac",path,timeout=60)
                tracks = probe(path)["tracks"]
                if [t["codec_name"] for t in tracks]!=["h264","aac"]:
                    raise ValueError("unexpected output streams")
                run("ffmpeg","-nostdin","-v","error","-xerror","-i",path,"-f","null","-",timeout=60)
                results[codec] = {"status":"ok","bytes":path.stat().st_size,
                                  "seconds":round(time.monotonic()-start,3)}
            except (OSError,ValueError,subprocess.SubprocessError) as error:
                results[codec] = {"status":"failed","error":str(error)[-400:]}
    return results
