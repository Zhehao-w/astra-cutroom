"""Shot-local editing hints. Keep expressions available for editorial review."""
import cv2
import numpy as np


def cues(frame, box, pts):
    h,w = frame.shape[:2]
    l,t,r,b = box
    roi = frame[max(0,t):min(h,b),max(0,l):min(w,r)]
    if not roi.size:
        raise ValueError("empty face crop")
    gray = cv2.cvtColor(cv2.resize(roi,(96,96)),cv2.COLOR_RGB2GRAY)
    sharp = cv2.Laplacian(gray,cv2.CV_32F).var()

    def distance(a,b):
        return float(np.linalg.norm(pts[a]-pts[b]))

    eyes = [distance(a,b)/max(distance(c,d),1.) for a,b,c,d in
            [(159,145,33,133),(386,374,362,263)]]
    return dict(sharpness=round(float(sharp),2),blink_hint=max(eyes)<.16,
                center=[round((l+r)/(2*w),4),round((t+b)/(2*h),4)],
                headroom=round(t/h,4),edge=min(l/w,t/h,1-r/w,1-b/h)<.04)


class Picks:
    def __init__(self):
        self.tracks = {}

    def add(self, row):
        for face in row["faces"]:
            t = row["time"]
            record = self.tracks.setdefault(face["track"],dict(first=t,visible_frames=0,
                                            review_frames=0,blink_frames=0,best=None))
            record["last"] = t
            record["visible_frames"] += 1
            record["review_frames"] += int(face["review"])
            cue = face["cues"]
            record["blink_frames"] += int(cue["blink_hint"])
            if face["review"]:
                continue
            score = cue["sharpness"]*(.65 if cue["edge"] else 1)*(.6 if cue["blink_hint"] else 1)
            if record["best"] is None or score > record["best"]["score"]:
                record["best"] = dict(frame=row["frame"],time=t,score=round(score,3),**cue)
