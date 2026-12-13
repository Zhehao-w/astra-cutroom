"""Pose-aware lower face deformation in analysis pixels."""
import cv2
import numpy as np

from timeline import require

ARC = (234,93,132,58,172,136,150,149,176,148,152,377,400,378,379,365,397,288,361,323,454)
SHAPE = ("jaw", "jaw_angle", "cheek", "chin_width", "chin_length")


def smooth(x):
    x = np.clip(x,0,1)
    return x*x*(3-2*x)


def controls(pts, knobs, width, axis, down):
    arc = pts[list(ARC)]
    spans = np.linalg.norm(np.diff(arc,axis=0),axis=1)
    require(np.all((spans > .012*width) & (spans < .22*width)), "unreliable lower contour")
    # Estimate perspective from the projected chin and nose relative to the ears.
    center = (arc[0]+arc[-1])*.5
    yaw = float((.65*arc[10]+.35*pts[1]-center) @ axis / width)
    height = float((arc[10]-center) @ down / width)
    require(abs(yaw)<.34 and .28 < height < 1.1, "extreme pose, disable shaping")
    pitch = np.clip(height/.65,.55,1.)
    q = np.arange(-10,11,dtype=np.float32)/10
    u = np.abs(q)
    side = np.sign(q)
    # Taper toward both ears. Limit the foreshortened side more on a turned face.
    gain = np.clip(1-2*side*yaw,.32,1.08)*pitch
    jaw = np.sin(np.pi*u)**2
    angle = np.maximum(0,1-((u-.59)/.38)**2)**2
    cheek = np.maximum(0,1-((u-.76)/.24)**2)**2
    chin = np.maximum(0,1-((u-.23)/.23)**2)**2
    inward = (.042*knobs["jaw"]*jaw + .03*knobs["jaw_angle"]*angle +
              .024*knobs["cheek"]*cheek + .019*knobs["chin_width"]*chin)
    # Inverse sampling. Move each side laterally and ease into the tangent near the tip.
    horizontal = side*gain*inward
    vertical = (.25*gain*inward - .032*pitch*knobs["chin_length"]*np.maximum(0,1-(u/.52)**2)**2)
    offsets = width*(horizontal[:,None]*axis+vertical[:,None]*down)
    return arc,offsets.astype(np.float32)


def field(pts, knobs, shape, width, axis, down):
    arc,offsets = controls(pts,knobs,width,axis,down)
    h,w = shape
    # Evaluate a compact, smoothly blended field on a bounded grid.
    scale = min(1.,256/width)
    gh,gw = max(2,round(h*scale)),max(2,round(w*scale))
    yy,xx = np.indices((gh,gw),dtype=np.float32)
    xx = (xx+.5)*w/gw-.5
    yy = (yy+.5)*h/gh-.5
    sums = np.zeros_like(xx)
    flow = np.zeros((gh,gw,2),np.float32)
    radius = .193*width
    for (x,y),offset in zip(arc,offsets):
        weight = np.maximum(0,1-((xx-x)**2+(yy-y)**2)/radius**2)**3
        sums += weight
        flow += weight[:,:,None]*offset
    flow /= (sums+.23)[:,:,None]
    # Keep lips fixed, including off-center smiles. Fade before crop edges.
    mouth = cv2.convexHull(pts[[61,291,0,17,37,267,84,314,78,308]].round().astype(np.int32))
    free = cv2.fillConvexPoly(np.ones(shape,np.uint8),mouth,0)
    free[[0,-1],:] = 0
    free[:,[0,-1]] = 0
    distance = cv2.distanceTransform(free,cv2.DIST_L2,5)
    guard = smooth((distance/width-.012)/.105)
    outside = cv2.fillConvexPoly(np.ones(shape,np.uint8),
                                 cv2.convexHull(pts.round().astype(np.int32)),0)
    gap = cv2.distanceTransform(outside,cv2.DIST_L2,5)
    guard *= smooth(1-gap/(.064*width))
    flow = cv2.resize(flow,(w,h),interpolation=cv2.INTER_CUBIC)*guard[:,:,None]
    return checked(flow,arc)


def turning(arc):
    steps = np.diff(arc,axis=0)
    angles = np.unwrap(np.arctan2(steps[:,1],steps[:,0]))
    return np.diff(angles)


def checked(flow,arc):
    """Bound local stretch, then check the forward-mapped contour for new kinks."""
    require(np.isfinite(flow).all(),"invalid contour field")
    gy,gx = np.gradient(flow,axis=(0,1))
    peak = float(np.sqrt((gx*gx+gy*gy).sum(axis=2)).max())
    # A displacement gradient norm below one prevents the inverse map folding.
    # A soft knee keeps medium and stronger calibration choices distinct.
    factor = 1. if peak <= .24 else float((.24+.28*np.tanh((peak-.24)/.28))/peak)
    before = turning(arc)
    for _ in range(5):
        candidate = flow*factor
        moved = arc.copy()
        for _ in range(6):
            mapped = cv2.remap(candidate,moved.astype(np.float32)[:,None,:],None,cv2.INTER_LINEAR)
            moved = arc-mapped[:,0]
        after = turning(moved)
        if (np.max(np.abs(after-before)) < .095 and
                np.max(after-np.maximum(before,0)) < .035):
            return candidate
        factor *= .7
    raise ValueError("unstable contour, reduce shaping or use another frame")
