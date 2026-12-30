"""Local sRGB skin corrections. Callers supply skin coverage, never identity."""
import cv2
import numpy as np

from timeline import require


def even(rgb, coverage, width):
    """Correct blotches between two face-relative scales, retaining fine detail."""
    def average(sigma):
        # Normalize both filters inside the mask to exclude hair, eyes and lips.
        weight = cv2.GaussianBlur(coverage,(0,0),sigma)
        total = cv2.GaussianBlur(rgb*coverage[:,:,None],(0,0),sigma)
        return total/np.maximum(weight[:,:,None],1e-6)

    diff = average(max(1.6,width*.033))-average(max(.65,width*.005))
    # Attenuate strong edges and keep more luminance structure than chroma.
    light = cv2.cvtColor(diff,cv2.COLOR_RGB2GRAY)
    gain = .92/(1+(np.max(abs(diff),axis=2)/24)**4)
    y = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    gain *= np.clip((y-18)/45,0,1)*np.clip((250-y)/35,0,1)
    return (diff-.55*light[:,:,None])*gain[:,:,None]


def chroma(pixels):
    """Robust red and blue offsets from luma for an explicit skin sample."""
    colors = pixels.reshape(-1,3).astype(np.float32)
    colors = colors[(colors.min(axis=1)>8) & (colors.max(axis=1)<248)]
    require(len(colors)>=16,"choose at least 16 unclipped skin pixels")
    y = colors @ np.float32([.299,.587,.114])
    return np.median(colors[:,::2]-y[:,None],axis=0)


def correction(rgb, knobs, offset=(0.,0.)):
    """Return an additive RGB delta, tapering colour and lift near clipping."""
    y = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    red = rgb[:,:,0]-y
    yellow = y-rgb[:,:,2]
    # Suppress yellow only where present. Ease off on already rosy skin.
    dr = offset[0]+knobs.get("rosy",0)*np.clip((42-red)*.55,0,13)
    db = offset[1]+knobs.get("deyellow",0)*np.clip((yellow-3)*.72,0,22)
    dg = -(.299*dr+.114*db)/.587
    delta = np.stack((dr,dg,db),axis=2)
    delta += 34*knobs.get("radiance",0)
    weight = np.clip((y-18)/72,0,1)*np.clip((255-rgb.max(axis=2))/70,0,1)
    return delta*weight[:,:,None]
