"""Read-only suggestions from source media. Never edit a timeline implicitly."""
import media
import project
from timeline import number, require


def numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise ValueError("optional NumPy unavailable, use manual motion keys or audio anchors") from exc
    return np


def stream(p, key, kind):
    path = project.source(p, key)
    for t in p["assets"][key]["tracks"]:
        if t["codec_type"] == kind:
            return str(path), f"0:{t['index']}"
    raise ValueError(f"missing {kind} track")


def track(p, key, args):
    np = numpy()
    path, index = stream(p, key, "video")
    start = float(number(args.start))
    duration = float(number(args.duration, .1, 60))
    rate = float(number(args.rate, 1, 30))
    require(1 < duration*rate <= 64, "select 2..64 samples per tracking pass")
    require(p["assets"][key]["kind"] == "video", "tracking requires video")
    require(start + duration <= float(p["assets"][key]["duration"]) + .00001, "outside source")
    size = 160
    x, y, w, h = [round(number(v, 0, 1)*size) for v in args.box]
    require(min(w, h) >= 6 and x+w <= size and y+h <= size, "invalid or tiny tracking box")
    data = media.run("ffmpeg", "-v", "error", "-ss", str(start), "-t", str(duration),
                     "-i", path, "-map", index, "-vf",
                     f"fps={rate}:round=up,scale={size}:{size},format=gray",
                     "-frames:v", "64", "-f", "rawvideo", "-")
    frames = np.frombuffer(data, dtype=np.uint8).reshape(-1, size, size)
    require(len(frames) >= 2, "not enough frames")
    # Sparse normalized correlation against the original patch, no template drift.
    sy, sx = max(1, h//12), max(1, w//12)
    patch = frames[0, y:y+h:sy, x:x+w:sx].astype("f")
    require(patch.std() >= 4, "low texture, include a distinctive edge or use manual keys")
    patch -= patch.mean()
    patch /= np.linalg.norm(patch)
    keys, lost, scores = [], [], [1.0]
    for i, frame in enumerate(frames):
        t = round(i/rate, 6)
        if i:
            windows = np.lib.stride_tricks.sliding_window_view(frame, (h, w))
            tiles = windows[:, :, ::sy, ::sx].astype("f")
            tiles -= tiles.mean(axis=(2, 3), keepdims=True)
            norm = np.sqrt(np.einsum("ijkl,ijkl->ij", tiles, tiles))
            corr = np.einsum("ijkl,kl->ij", tiles, patch)/np.maximum(norm, 1)
            yy, xx = map(int, np.unravel_index(corr.argmax(), corr.shape))
            score = float(corr[yy, xx])
            scores.append(round(score, 3))
            corr[max(0, yy-h//2):yy+h//2+1, max(0, xx-w//2):xx+w//2+1] = -1
            if score < .72 or score - corr.max() < .055:
                lost.append(t)
                continue
            x, y = xx, yy
        keys.append([t, (x+w/2)/size, (y+h/2)/size])
    return dict(asset=key, start=start, rate=rate, motion=keys, lost=lost, scores=scores,
                status="review" if lost else "candidate")


def sync(p, reference, target, duration):
    np = numpy()
    rate = 8000
    duration = float(number(duration, 1, 120))

    def read(key):
        path, index = stream(p, key, "audio")
        raw = media.run("ffmpeg", "-v", "error", "-i", path, "-map", index, "-t",
                        str(duration), "-ac", "1", "-ar", str(rate), "-f", "f32le", "-")
        return np.diff(np.frombuffer(raw, dtype="<f4").astype(float))

    def match(a, b):
        n = 1 << (len(a)+len(b)-2).bit_length()
        corr = np.fft.irfft(np.fft.rfft(a[::-1], n)*np.fft.rfft(b, n), n)
        corr = np.abs(corr[:len(a)+len(b)-1])
        scale = np.linalg.norm(a)*np.linalg.norm(b)
        if scale < 1e-7:
            return None
        k = int(corr.argmax())
        score = float(corr[k]/scale)
        corr[max(0, k-160):k+161] = 0
        if score < .18 or corr.max() >= score*scale*.85:
            return None
        return k-len(a)+1, round(score, 4)

    a, b = read(reference), read(target)
    require(min(len(a), len(b)) >= rate//2, "need at least 0.5 s of sound")
    result = match(a, b)
    if not result:
        return dict(status="uncertain", reason="silent, ambiguous or no common signal")
    lag, score = result
    ra, rb = max(0, -lag), max(0, lag)
    length = min(len(a)-ra, len(b)-rb)
    window = min(rate*10, length//2)
    checks = []
    if window >= rate//4:
        for i in (0, length-window):
            check = match(a[ra+i:ra+i+window], b[rb+i:rb+i+window])
            checks.append(check[0]/rate if check else None)
    ok = len(checks) == 2 and all(x is not None and abs(x) <= .003 for x in checks)
    return dict(status="candidate" if ok else "review", reference_in=ra/rate,
                target_in=rb/rate, score=score, residual_seconds=checks,
                overlap_seconds=length/rate)
