"""Optional portrait capability probes. No downloads, user media or project state."""
from importlib.metadata import version, PackageNotFoundError
import io
import platform
import subprocess
import tempfile
from pathlib import Path

import media


MODELS = {
    "landmarks": ("face_landmarker.task",
                  "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"),
    "segments": ("selfie_multiclass_256x256.tflite",
                 "c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0"),
    "matching": ("face_recognition_sface_2021dec.onnx",
                 "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}


def verified(folder, name):
    filename, expected = MODELS[name]
    path = folder / filename
    if not path.is_file():
        raise FileNotFoundError(filename)
    if media.digest(path) != expected:
        raise ValueError(f"unexpected SHA-256 for {filename}")
    return path


def photo_check(fmt):
    from PIL import Image, ImageOps, ImageCms
    if fmt == "HEIF":
        import pillow_heif
        pillow_heif.register_heif_opener()
    sample = Image.new("RGB", (96, 64), (75, 142, 189))
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    exif = Image.Exif()
    exif[274] = 6
    exif[36867] = "2026:01:02 03:04:05"
    buf = io.BytesIO()
    sample.save(buf, format=fmt, icc_profile=icc, exif=exif.tobytes())
    buf.seek(0)
    with Image.open(buf) as decoded:
        picture = ImageOps.exif_transpose(decoded)
        return {"upright": picture.size == (64, 96),
                "icc": decoded.info.get("icc_profile") == icc,
                "date": decoded.getexif().get(36867) == exif[36867]}


def model_check(name, path):
    import numpy as np
    if name == "matching":
        import cv2
        engine = cv2.FaceRecognizerSF.create(str(path), "")
        result = engine.feature(np.full((112, 112, 3), 128, np.uint8))
        return {"dimensions": int(result.size), "finite": bool(np.isfinite(result).all())}
    import mediapipe as mp
    vision = mp.tasks.vision
    sample = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.zeros((256, 256, 3), np.uint8))
    opts = mp.tasks.BaseOptions(model_asset_path=str(path))
    if name == "segments":
        config = vision.ImageSegmenterOptions(base_options=opts, output_category_mask=True,
                                              output_confidence_masks=False)
        with vision.ImageSegmenter.create_from_options(config) as engine:
            result = engine.segment(sample)
            return {"labels": list(engine.labels), "size": list(result.category_mask.numpy_view().squeeze().shape)}
    config = vision.FaceLandmarkerOptions(base_options=opts, running_mode=vision.RunningMode.VIDEO,
                                          num_faces=3, output_face_blendshapes=True)
    with vision.FaceLandmarker.create_from_options(config) as engine:
        return {"blank_detections": [len(engine.detect_for_video(sample, t).face_landmarks)
                                     for t in (0, 40)]}


def doctor(folder=None, smoke=False):
    versions = {}
    for package in ("numpy", "mediapipe", "opencv-contrib-python", "Pillow", "pillow-heif"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = None
    checks = {}
    for name in ("JPEG", "PNG", "HEIF", *MODELS):
        try:
            if name in MODELS:
                if folder is None:
                    checks[name] = {"status": "not_requested"}
                    continue
                data = model_check(name, verified(folder, name))
                passed = (data.get("blank_detections") == [0, 0] or
                          (data.get("dimensions") == 128 and data.get("finite")) or
                          (data.get("size") == [256, 256] and data["labels"] == ["background", "hair", "body-skin", "face-skin", "clothes", "others"]))
            else:
                data = photo_check(name)
                passed = all(data.values())
            checks[name] = {"status": "ok" if passed else "review", **data}
        except (FileNotFoundError, ImportError) as error:
            checks[name] = {"status": "missing", "error": str(error)}
        except Exception as error:
            # Native packages raise different exception types on different platforms.
            checks[name] = {"status": "failed", "error": str(error)[:300]}
    if smoke:
        for key,fn in (("photo_io",photo_io),("video_io",video_io)):
            try:
                data = fn()
                checks[key] = dict(status="ok" if all(data.values()) else "review",**data)
            except (FileNotFoundError,ImportError):
                checks[key] = dict(status="missing")
            except Exception as exc:
                checks[key] = dict(status="failed",error=type(exc).__name__)
    return {"platform": platform.platform(), "machine":platform.machine(),
            "python":platform.python_version(),"versions":versions,"checks":checks}


def photo_io():
    from PIL import Image
    import photos
    import profiles
    import portrait_privacy
    from types import SimpleNamespace
    import json

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)/"本地 审片"
        root.mkdir()
        look = root/"偏好.json"
        profiles.write_look(look,{"light":.1})
        src = root/"实测 样例.png"
        Image.new("RGB",(128,96),(70,110,130)).save(src)
        args = SimpleNamespace(plan=root/"清单.json",directory=root/"输出",models=None)
        args.plan.write_text(json.dumps(dict(items=[dict(id="one",source=src.name,
                             grade=dict(temperature=.1))]),ensure_ascii=False),encoding="utf8")
        first = photos.batch(args)["results"]["one"]
        second = photos.batch(args)["results"]["one"]
        return dict(preferences=profiles.read_look(look)=={"light":.1},
                    exported=first["status"]=="created",reuse=second["status"]=="reused",
                    isolated=portrait_privacy.private(Path(first["file"]).parent))


def video_io():
    import face_analysis
    import video_retouch
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp)/"视频 样例.mp4"
        out = src.with_name("预览.mp4")
        subprocess.run(["ffmpeg","-v","error","-nostdin","-f","lavfi","-i",
                        "color=s=160x90:r=10:d=0.5","-f","lavfi","-i","sine=d=0.5",
                        "-c:v","libx264","-c:a","aac",str(src)],check=True,capture_output=True)
        silent = src.with_name("silent.mp4")
        with video_retouch.encoder(silent,[160,90],10) as pipe:
            clock = video_retouch.Clock(pipe,10)
            for t,frame in face_analysis.frames(src,320):
                clock.push(t,frame)
            clock.until(.5)
        video_retouch.mux(silent,src,out,media.probe(src),.5)
        result = media.probe(out)
        return dict(frames=clock.count==5,duration=abs(result["duration"]-.5)<.04,
                    tracks={s["codec_type"] for s in result["tracks"]}=={"audio","video"})
