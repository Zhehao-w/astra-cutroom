"""Optional portrait capability probes. No downloads, user media or project state."""
from importlib.metadata import version, PackageNotFoundError
import io
import platform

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


def doctor(folder=None):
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
    return {"platform": platform.platform(), "versions": versions, "checks": checks}
