"""SDR photo development. Selections refer to upright pixels before framing."""
import cv2
import numpy as np
from PIL import Image, ImageFilter

import grade
import skin_tone
from grade import value
from timeline import fields, integer, require


def rect(box, size):
    w,h = size
    require(isinstance(box,list) and len(box)==4 and all(type(n) is int for n in box)
            and 0<=box[0]<box[2]<=w and 0<=box[1]<box[3]<=h, "box outside image")
    return box


def byte(x):
    return np.clip(np.rint(x),0,255).astype(np.uint8)


def selection(spec, rgb, base):
    """8-bit coverage. Feathering always stays inside the selected region."""
    h,w = rgb.shape[:2]
    shapes = ("box","ellipse","radial","linear","polygon","png","luma","color",
              "union","intersect","subtract")
    fields(spec," ".join(shapes)+" invert feather")
    keys = set(spec).intersection(shapes)
    require(len(keys)==1, "choose one mask shape")
    kind = keys.pop()
    arg = spec[kind]
    mask = np.zeros((h,w),np.uint8)
    if kind in ("box","ellipse","radial"):
        x,y,r,b = rect(arg,(w,h))
        if kind=="box":
            mask[y:b,x:r] = 255
        else:
            v,u = np.ogrid[y:b,x:r]
            radius = np.hypot((2*u+1-x-r)/(r-x),(2*v+1-y-b)/(b-y))
            mask[y:b,x:r] = byte(255*(1-radius)) if kind=="radial" else (radius<=1)*255
    elif kind=="linear":
        x,y,r,b = arg
        dx,dy = value(r,0,w)-value(x,0,w),value(b,0,h)-value(y,0,h)
        require(dx*dx+dy*dy>0,"empty gradient")
        v,u = np.ogrid[:h,:w]
        mask = byte(255*((u-float(x))*dx+(v-float(y))*dy)/(dx*dx+dy*dy))
    elif kind=="polygon":
        require(isinstance(arg,list) and len(arg)>=3,"polygon needs three points")
        pts = [(integer(x,0,w-1),integer(y,0,h-1)) for x,y in arg]
        cv2.fillPoly(mask,[np.int32(pts)],255)
    elif kind=="png":
        with Image.open(base/arg) as im:
            require(im.format=="PNG" and im.mode=="L" and im.size==(w,h) and im.n_frames==1,
                    "use a same-size grayscale PNG mask")
            mask = np.array(im)
    elif kind=="luma":
        low,high = arg
        mask = cv2.inRange(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY),
                           integer(low,0,255),integer(high,low,255))
    elif kind=="color":
        r,g,b,tol = arg
        target = np.float32([value(c,0,255) for c in (r,g,b)])
        distance = np.linalg.norm(rgb.astype(np.float32)-target,axis=2)
        mask = byte(255*(1-distance/value(tol,1,442)))
    else:
        require(isinstance(arg,list) and len(arg)>=2,"combine at least two masks")
        mask = selection(arg[0],rgb,base)
        for sub in arg[1:]:
            other = selection(sub,rgb,base)
            if kind=="subtract":
                mask = cv2.subtract(mask,other)
            else:
                mask = (cv2.max if kind=="union" else cv2.min)(mask,other)
    require(type(spec.get("invert",False)) is bool,"invert must be boolean")
    if spec.get("invert"):
        mask = 255-mask
    feather = value(spec.get("feather",0),0,max(w,h))
    if feather:
        distance = cv2.distanceTransform(mask,cv2.DIST_L2,5)
        mask = byte(mask*np.minimum(distance/feather,1))
    return mask


def reshape(image, body, base):
    """Pull one or both contours toward a manually placed axis in upright pixels."""
    rgb = np.array(image)
    h,w = rgb.shape[:2]
    require(max(w,h)<32767,"unsupported body warp size")
    protected = selection(body["protect"],rgb,base) if "protect" in body else None
    for region in body["regions"]:
        fields(region,"axis radius strength side")
        start,end = region["axis"]
        x0,y0 = start
        x1,y1 = end
        x0,y0 = value(x0,0,w-1),value(y0,0,h-1)
        x1,y1 = value(x1,0,w-1),value(y1,0,h-1)
        length = float(np.hypot(x1-x0,y1-y0))
        require(length>=8,"body axis too short")
        radius = value(region["radius"],4,max(w,h))
        strength = value(region["strength"])
        side = region.get("side","both")
        require(side in ("left","right","both"),"invalid body side")
        if not strength:
            continue
        # Tangent follows the limb. The normal points right for a downward axis.
        tx,ty = (x1-x0)/length,(y1-y0)/length
        dx,dy = 2*radius*abs(ty),2*radius*abs(tx)
        l,t = max(0,int(min(x0,x1)-dx)),max(0,int(min(y0,y1)-dy))
        r,b = min(w,int(max(x0,x1)+dx)+2),min(h,int(max(y0,y1)+dy)+2)
        sl = np.s_[t:b,l:r]
        # The inverse map peaks at the outline. Limit short regions independently.
        peak = strength*min(.18*radius,.06*length)
        distance = None
        if protected is not None:
            distance = cv2.distanceTransform((protected[sl]==0).astype(np.uint8),cv2.DIST_L2,5)
        src = rgb[sl].copy()
        u = np.arange(l,r,dtype=np.float32)[None,:]
        for row in range(t,b,256):
            stop = min(row+256,b)
            v = np.arange(row,stop,dtype=np.float32)[:,None]
            along = ((u-x0)*tx+(v-y0)*ty)/length
            across = ((u-x0)*ty-(v-y0)*tx)/radius
            # Zero slope at both endpoints, centerline and outer support.
            offset = peak*np.sin(np.pi*along.clip(0,1))**2
            offset *= np.sign(across)*np.sin((np.pi/2)*abs(across).clip(0,2))**2
            if side!="both":
                offset[across<0 if side=="right" else across>0] = 0
            safe = np.minimum(np.minimum(u,w-1-u),np.minimum(v,h-1-v))
            if distance is not None:
                safe = np.minimum(safe,distance[row-t:stop-t]-1)
            offset *= np.clip(safe/max(1,3*peak),0,1)
            rgb[row:stop,l:r] = cv2.remap(src,u-l+ty*offset,v-t-tx*offset,
                                          cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(rgb)


def linear(x):
    return np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)


def display(x):
    return np.where(x<=.0031308,12.92*x,1.055*x**(1/2.4)-.055)


def tone(rgb, settings, gains):
    """Float32 sRGB processing in strips. Quantize once per layer."""
    fields(settings,"exposure temperature tint shadows highlights gamma contrast saturation "
           "vibrance fade skin curves hsl gains lift mix blacks whites split")
    blacks,whites = [value(settings.get(k,0),-1,1) for k in ("blacks","whites")]
    split = settings.get("split",{})
    fields(split,"shadows highlights")
    offsets = {}
    for k,v in split.items():
        require(isinstance(v,list) and len(v)==3,"split requires RGB offsets")
        offsets[k] = np.float32([value(n,-.5,.5) for n in v])
    g = grade.normalize({k:v for k,v in settings.items() if k not in ("blacks","whites","split")})
    temp,tint = g.get("temperature",0),g.get("tint",0)
    gain = np.float32(g.get("gains",[1]*3))*2**np.float32([temp*.55+tint*.2,-tint*.35,-temp*.55+tint*.2])
    for row in range(0,len(rgb),256):
        strip = rgb[row:row+256]
        src = strip.astype(np.float32)/255
        x = display(linear(src)*gains*2**g.get("exposure",0))
        x = np.clip(x*gain+np.float32(g.get("lift",0)),0,1)
        x += 2*x*(1-x)*(g.get("shadows",0)*(1-x)+g.get("highlights",0)*x)
        x += .25*(blacks*(1-x)**4+whites*x**4)
        x = np.clip((x.clip(0,1)**(1/g.get("gamma",1))-.5)*g.get("contrast",1)+.5,0,1)
        for key in ("rgb","r","g","b"):
            if key in g.get("curves",{}):
                chan = x if key=="rgb" else x[:,:,"rgb".index(key)]
                chan[:] = np.interp(chan,*zip(*g["curves"][key]))
        fade = g.get("fade",0)
        x = x*(1-.3*fade)+.18*fade
        if split:
            y = x.mean(axis=2,keepdims=True)
            x = np.clip(x+offsets.get("shadows",0)*(1-y)**2+offsets.get("highlights",0)*y**2,0,1)
        if any(k in g for k in ("hsl","saturation","vibrance")):
            h,l,s = cv2.split(cv2.cvtColor(x,cv2.COLOR_RGB2HLS))
            mul = g.get("saturation",1)*(1+g.get("vibrance",0)*(1-s))
            shift = 0
            for band in g.get("hsl",[]):
                dist = abs((h-band["hue"]+180)%360-180)
                weight = np.maximum(0,1-dist/band["width"])*np.minimum(1,s*8)
                shift += band["shift"]*weight
                l += band["lightness"]*weight
                mul *= 1+(band["saturation"]-1)*weight
            x = cv2.cvtColor(cv2.merge(((h+shift)%360,l.clip(0,1),(s*mul).clip(0,1))),cv2.COLOR_HLS2RGB)
        mix = g.get("mix",1)
        if g.get("skin"):
            h,l,s = cv2.split(cv2.cvtColor(src,cv2.COLOR_RGB2HLS))
            protect = np.maximum(0,1-abs(h-26)/32)*np.minimum(1,s*7)*np.minimum(1,(1-s)*4)*np.minimum(1,l*6)
            mix = mix*(1-g["skin"]*protect[:,:,None])
        strip[:] = byte(255*(src+(x-src)*mix))


def detail(rgb, opts):
    fields(opts,"luma chroma texture clarity sharpen radius threshold dehaze")
    mist = value(opts.get("dehaze",0))
    if mist:
        # Bounded dark-channel estimate on a proxy, assuming neutral atmospheric light.
        h,w = rgb.shape[:2]
        scale = min(1,1024/max(h,w))
        proxy = cv2.resize(rgb,(max(1,round(w*scale)),max(1,round(h*scale))),interpolation=cv2.INTER_AREA)
        dark = cv2.erode(proxy.min(axis=2),np.ones((15,15),np.uint8))
        veil = cv2.resize(cv2.GaussianBlur(dark,(0,0),8),(w,h))
        for row in range(0,h,256):
            strip = rgb[row:row+256]
            transmission = 1-.45*mist*veil[row:row+256,:,None].astype(np.float32)/255
            strip[:] = byte(255-(255-strip)/transmission)
    luma,chroma = [value(opts.get(k,0)) for k in ("luma","chroma")]
    texture,clarity = [value(opts.get(k,0),-1,1) for k in ("texture","clarity")]
    sharpen = value(opts.get("sharpen",0),0,3)
    radius = value(opts.get("radius",1),.3,8)
    threshold = value(opts.get("threshold",3),0,255)
    y,cr,cb = cv2.split(cv2.cvtColor(rgb,cv2.COLOR_RGB2YCrCb))
    if chroma:
        for c in (cr,cb):
            c[:] = cv2.addWeighted(c,1-chroma,cv2.bilateralFilter(c,7,35,2),chroma,0)
    if luma:
        y = cv2.addWeighted(y,1-luma,cv2.bilateralFilter(y,5,25,2),luma,0)
    if texture or clarity or sharpen:
        lum = y.astype(np.float32)
        for strength,sigma,minimum in ((texture,2,0),(clarity,12,0),(sharpen,radius,threshold)):
            if strength:
                delta = lum-cv2.GaussianBlur(lum,(0,0),sigma)
                lum += strength*np.sign(delta)*np.maximum(abs(delta)-minimum,0)
        y = byte(lum)
    if any((luma,chroma,texture,clarity,sharpen)):
        rgb[:] = cv2.cvtColor(cv2.merge((y,cr,cb)),cv2.COLOR_YCrCb2RGB)


def geometry(image, opts):
    fields(opts,"corners radial rotate flip aspect anchor")
    w,h = image.size
    W,H = w,h
    radial = value(opts.get("radial",0),-.25,.25)
    angle = value(opts.get("rotate",0),-360,360)
    transform = np.eye(3)
    if "corners" in opts:
        pts = np.float32([(value(x,0,w-1),value(y,0,h-1)) for x,y in opts["corners"]])
        require(pts.shape==(4,2) and cv2.isContourConvex(pts) and cv2.contourArea(pts,oriented=True)>1,
                "use clockwise corners from top left")
        a,b,c,d = np.linalg.norm(pts-np.roll(pts,1,axis=0),axis=1)
        W,H = round(float((b+d)/2))+1,round(float((a+c)/2))+1
        require(W>=2 and H>=2 and W*H<=2*w*h,"invalid perspective size")
        transform = cv2.getPerspectiveTransform(np.float32([[0,0],[W-1,0],[W-1,H-1],[0,H-1]]),pts)
    if angle or radial or "corners" in opts:
        require(1<min(w,h) and max(w,h,W,H)<32767,"unsupported warp size")
        rotation = cv2.getRotationMatrix2D(((W-1)/2,(H-1)/2),-angle,1)
        if round(angle/90)%2:
            rotation[:,2] += rotation[:,:2]@np.float64([(W-H)/2,(H-W)/2])
            W,H = H,W
        transform = transform@np.vstack((rotation,[0,0,1]))
        alpha = image.mode=="RGBA"
        src = np.asarray(image.convert("RGBa") if alpha else image)
        out = np.empty((H,W,src.shape[2]),np.uint8)
        cx,cy = (w-1)/2,(h-1)/2
        scale = 1.
        for row in range(0,H,256):
            strip = out[row:row+256]
            v,u = np.mgrid[row:row+len(strip),:W].astype(np.float32)
            x,y = cv2.split(cv2.perspectiveTransform(cv2.merge((u,v)),transform))
            if radial:
                factor = radial*((x-cx)**2+(y-cy)**2)/(cx*cx+cy*cy)
                x += factor*(x-cx)
                y += factor*(y-cy)
            invalid = (x<-.001)|(x>w-1+.001)|(y<-.001)|(y>h-1+.001)
            if invalid.any():
                dist = np.maximum(abs((2*u[invalid]+1-W)/W),abs((2*v[invalid]+1-H)/H))
                scale = min(scale,float(dist.min()))
            strip[:] = cv2.remap(src,x,y,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        # Largest centered rectangle with the same aspect and no invalid samples.
        dx,dy = (int(np.floor((n*(1-scale)+1)/2)) for n in (W,H))
        require(W>2*dx and H>2*dy,"no valid interior crop")
        out = out[dy:H-dy,dx:W-dx]
        image = Image.fromarray(out)
        if alpha:
            image = Image.frombytes("RGBa",image.size,image.tobytes()).convert("RGBA")
    if "flip" in opts:
        flips = {"horizontal":Image.Transpose.FLIP_LEFT_RIGHT,"vertical":Image.Transpose.FLIP_TOP_BOTTOM}
        require(opts["flip"] in flips,"invalid flip")
        image = image.transpose(flips[opts["flip"]])
    require("anchor" not in opts or "aspect" in opts,"anchor needs aspect")
    if "aspect" in opts:
        a,b = opts["aspect"]
        ratio = value(a,.001,10000)/value(b,.001,10000)
        w,h = image.size
        dw,dh = min(w,round(h*ratio)),min(h,round(w/ratio))
        require(min(dw,dh)>0,"aspect too extreme")
        ax,ay = opts.get("anchor",[.5,.5])
        x,y = round((w-dw)*value(ax)),round((h-dh)*value(ay))
        image = image.crop((x,y,x+dw,y+dh))
    return image


def blend(rgb, result, mask, opacity=1):
    for y in range(0,len(rgb),256):
        sl = slice(y,y+256)
        delta = result[sl].astype(np.float32)-rgb[sl]
        rgb[sl] = byte(rgb[sl]+delta*(mask[sl,:,None]*np.float32(opacity/255)))


def skin_layer(rgb, mask, options, base, decode):
    colors = ("deyellow","rosy","radiance")
    fields(options," ".join(colors)+" reference sample match")
    knobs = {k:value(options[k]) for k in colors if k in options}
    offset = (0.,0.)
    if "reference" in options:
        ref,alpha,_ = decode(base/options["reference"],False)
        require(alpha is None,"use an opaque skin reference")
        sample = ref.crop(rect(options.get("sample"),ref.size))
        source = skin_tone.chroma(np.asarray(sample))
        target = skin_tone.chroma(rgb[mask>=128])
        offset = np.clip(source-target,-18,18)*value(options.get("match",.5))
    else:
        require(knobs and not ({"match","sample"} & options.keys()),
                "provide skin controls or a reference with sample")
    x,y,w,h = cv2.boundingRect(mask)
    for row in range(y,y+h,256):
        strip = rgb[row:min(row+256,y+h),x:x+w]
        pixels = strip.astype(np.float32)
        strip[:] = byte(pixels+skin_tone.correction(pixels,knobs,offset))


def develop(image, edit, settings, base, decode, info, original):
    rgb = np.array(image)
    if "protect" in edit:
        source = np.asarray(original)
        blend(rgb,source,selection(edit["protect"],source,base))
    gains = np.ones(3,np.float32)
    if "neutral" in edit:
        l,t,r,b = rect(edit["neutral"],image.size)
        gray = linear(np.median(rgb[t:b,l:r],axis=(0,1)).astype(np.float32)/255)
        require(gray.min()>.005 and gray.max()<.98,"choose an unclipped neutral sample")
        gains = np.clip(gray.mean()/gray,.5,2)
    if "reference" in edit:
        ref,_,_ = decode(base/edit["reference"],False)
        def average(im):
            return linear(np.asarray(im.resize((64,64)),np.float32)/255).mean(axis=(0,1))
        strength = value(edit.get("match",.35))
        gains *= np.clip(average(ref)/np.maximum(average(image)*gains,.01),.5,2)**strength
    else:
        require("match" not in edit,"match needs a reference")
    info["linear_gains"] = gains.tolist()
    if settings or np.any(gains!=1):
        tone(rgb,settings,gains)
    if "cube" in edit:
        size,rows = grade.read_cube(base/edit["cube"])
        table = np.fromstring(" ".join(rows),dtype=np.float32,sep=" ")
        lut = ImageFilter.Color3DLUT(size,table)
        rgb = np.array(Image.fromarray(rgb).filter(lut))
    if "detail" in edit:
        detail(rgb,edit["detail"])
    layers = edit.get("layers",[])
    require(isinstance(layers,list),"expected photo layers")
    for layer in layers:
        fields(layer,"mask grade detail heal skin opacity")
        require(set(layer).intersection(("grade","detail","heal","skin")),"empty layer")
        mask = selection(layer["mask"],rgb,base)
        require(mask.any(),"empty mask")
        opacity = value(layer.get("opacity",1))
        result = rgb.copy()
        if "heal" in layer:
            require(not mask.all(),"heal requires surrounding pixels")
            result = cv2.inpaint(rgb,mask,value(layer["heal"],1,20),cv2.INPAINT_TELEA)
        if "grade" in layer:
            tone(result,layer["grade"],np.float32(1))
        if "skin" in layer:
            skin_layer(result,mask,layer["skin"],base,decode)
        if "detail" in layer:
            detail(result,layer["detail"])
        blend(rgb,result,mask,opacity)
    return Image.fromarray(rgb)


def frame(image, edit, crop):
    image = geometry(image,edit.get("geometry",{}))
    return image.crop(rect(crop,image.size)) if crop is not None else image


def review(before, after, edit, directory, info):
    stats = {}
    for name,im in (("before",before),("after",after)):
        hist = im.convert("L").histogram()
        stats[name] = dict(black=hist[0],white=hist[-1],pixels=im.width*im.height)
    info["luma"] = stats
    crops = edit["review"]
    require(isinstance(crops,list) and len(crops)<=8,"provide up to eight detail boxes")
    for i,box in enumerate([None]+crops):
        pair = []
        for im in (before,after):
            if box is None:
                im = im.copy()
                im.thumbnail((1200,1200))
            else:
                im = im.crop(rect(box,im.size))
            pair.append(im)
        sheet = Image.new(im.mode,(im.width*2,im.height))
        for j,part in enumerate(pair):
            sheet.paste(part,(j*im.width,0))
        sheet.save(directory/f"review-{i}.png")
