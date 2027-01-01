"""Read the *visible* inner map outline for display, not for auto-capture.

The Atlas includes zoomed/cropped screenshots: left/right tips (sometimes
N/S too) are outside the image. Four straight rim/terrain transitions still
determine the virtual rhombus. No unseen terrain is generated or saved.
"""
from collections import Counter
from PIL import Image, ImageDraw, ImageChops

def _line(points,slope,step):
    # A small Hough-style accumulator. Refine the intercept with the median,
    # count distinct columns, and prefer long continuous-looking edges.
    histogram=Counter(round((y-slope*x)/3) for x,y in points)
    if not histogram:return 0,None
    peak=max(histogram,key=lambda b:histogram[b-1]+histogram[b]+histogram[b+1])*3
    offsets=sorted(y-slope*x for x,y in points if abs(y-slope*x-peak)<=4.5)
    if not offsets:return 0,None
    intercept=offsets[len(offsets)//2]
    xs={x for x,y in points if abs(y-slope*x-intercept)<=3}
    if len(xs)<4:return 0,None
    span=max(xs)-min(xs)
    return len(xs)+span/step*.15,(intercept,len(xs),span)

def alpha_geometry(image):
    """The Atlas also supplies unframed transparent diamond *slices*.

    Extrapolate the transparent-to-opaque diagonals, even if both lateral
    vertices have been cut off. Keep the observed strip at its true position.
    """
    if 'A' not in image.getbands():return None
    W,H=image.size;scale=min(1,480/max(W,H))
    w,h=max(1,round(W*scale)),max(1,round(H*scale))
    alpha=image.getchannel('A').resize((w,h),Image.Resampling.BILINEAR)
    raw=list(alpha.getdata())
    if min(raw)>128 or max(raw)<128:return None
    top=[];bottom=[];step=max(1,round(w/180))
    for x in range(step,w-step,step):
        ys=[y for y in range(h) if raw[y*w+x]>=128]
        if len(ys)<h*.12 or len(ys)<(ys[-1]-ys[0]+1)*.96:continue
        top.append((x,ys[0]));bottom.append((x,ys[-1]))
    groups=([p for p in top if p[0]<w*.59],[p for p in top if p[0]>w*.41],
            [p for p in bottom if p[0]<w*.59],[p for p in bottom if p[0]>w*.41])
    best=None
    for i in range(27,94):
        m=i*.015
        fits=[_line(p,m*s,step) for p,s in zip(groups,(-1,1,1,-1))]
        if any(f[1] is None for f in fits):continue
        if min(f[1][1] for f in fits)<max(8,w*.09/step) or min(f[1][2] for f in fits)<w*.13:continue
        b1,b2,b3,b4=[f[1][0] for f in fits]
        tx=(b1-b2)/(2*m);ty=(b1+b2)/2
        bx=(b4-b3)/(2*m);by=(b3+b4)/2
        l=(b1-b3)/(2*m);ly=(b1+b3)/2
        r=(b4-b2)/(2*m);ry=(b4+b2)/2
        cx=(tx+bx)/2;cy=(ly+ry)/2
        if abs(tx-bx)>w*.05 or abs(ly-ry)>h*.05:continue
        if not w*.45<r-l<w*3.0 or not h*.55<by-ty<h*1.25:continue
        if not w*.12<cx<w*.88 or not h*.15<cy<h*.85:continue
        # Require silhouette agreement throughout the visible image. This
        # rules out rectangles, unrelated transparent icons, and cutouts.
        good=total=0
        for y in range(1,h,5):
            for x in range(1,w,5):
                d=abs(x-cx)/((r-l)/2)+abs(y-cy)/((by-ty)/2)
                if abs(d-1)<.025:continue
                total+=1;good+=(raw[y*w+x]>=128)==(d<=1)
        if not total or good/total<.965:continue
        score=sum(f[0] for f in fits)+min(f[0] for f in fits)*1.5
        if best is None or score>best[0]:best=(score,l,ty,r,by,cx,cy)
    if best is None:return None
    _,l,t,r,b,cx,cy=best
    pixels=list(image.convert('RGB').resize((w,h),Image.Resampling.BILINEAR).getdata())
    terrain=[pixels[y*w+x] for y in range(0,h,3) for x in range(0,w,3)
             if raw[y*w+x]>245 and .65<abs(x-cx)/((r-l)/2)+abs(y-cy)/((b-t)/2)<.94
             and max(pixels[y*w+x])<145]
    colour=tuple(sorted(v[i] for v in terrain)[len(terrain)//2] for i in range(3)) if terrain else (48,42,59)
    return (l*W/w,t*H/h,r*W/w,b*H/h),(0,H),colour

def inner_geometry(image):
    """Return virtual inner box, visible vertical range and a terrain colour.

    Analyse a bounded 480-pixel probe, including cropped tall references.
    Reject weak or inconsistent shapes rather than clipping rectangular art.
    The inferred rectangle may extend outside the original photograph.
    """
    W,H=image.size
    if min(W,H)<160:return None
    scale=min(1,480/max(W,H))
    w,h=max(1,round(W*scale)),max(1,round(H*scale))
    probe=image.convert('RGB').resize((w,h),Image.Resampling.BILINEAR)
    pixels=list(probe.getdata());gold=[];dark=[]
    for r,g,b in pixels:
        gold.append(r>=135 and g>=95 and 12<=r-g<=85 and 8<=g-b<=90 and r-b>=25 and b>=42)
        dark.append(max(r,g,b)<145 and b>=r-8 and r>=g+2 and b>=g+5)
    top=[];bottom=[]
    k=max(3,round(min(w,h)*.012));step=max(1,round(w/180))
    for x in range(step,w-step,step):
        a=gold[x::w];b=dark[x::w]
        # Leave an antialias/compression gap between the two colour runs.
        for y in range(k+2,h-k-2):
            if a[y-1] and not a[y] and sum(a[y-k:y])>=k-1 and sum(b[y+2:y+k+2])>=k-1:
                top.append((x,y+.5))
            if a[y] and not a[y-1] and sum(a[y:y+k])>=k-1 and sum(b[y-k-2:y-2])>=k-1:
                bottom.append((x,y-1.5))
    groups=([p for p in top if p[0]<w*.66 and p[1]<h*.70],
            [p for p in top if p[0]>w*.34 and p[1]<h*.70],
            [p for p in bottom if p[0]<w*.66 and p[1]>h*.30],
            [p for p in bottom if p[0]>w*.34 and p[1]>h*.30])
    if min(map(len,groups))<8:return None
    best=None
    # A common positive slope magnitude keeps opposite edges parallel.
    for i in range(28,93):
        m=i*.015
        results=[_line(p,m*s,step) for p,s in zip(groups,(-1,1,1,-1))]
        if any(v[1] is None for v in results):continue
        if min(v[1][1] for v in results)<max(8,w*.06/step) or min(v[1][2] for v in results)<w*.085:continue
        b1,b2,b3,b4=[v[1][0] for v in results]
        tx=(b1-b2)/(2*m);ty=(b1+b2)/2
        bx=(b4-b3)/(2*m);by=(b3+b4)/2
        lx=(b1-b3)/(2*m);ly=(b1+b3)/2
        rx=(b4-b2)/(2*m);ry=(b4+b2)/2
        if abs(tx-bx)>w*.065 or abs(ly-ry)>h*.065:continue
        if not w*.32<rx-lx<w*2.6 or not h*.29<by-ty<h*1.8:continue
        cx=(tx+bx)/2;cy=(ly+ry)/2
        if not w*.18<cx<w*.82 or not h*.19<cy<h*.81:continue
        # Confirm a substantial dark/purple interior. Avoid mistaking HUD,
        # rectangular illustrations or bright roads for the gold rim.
        samples=[pixels[y*w+x] for y in range(max(0,round(cy-(by-ty)*.17)),min(h,round(cy+(by-ty)*.17)),3)
                 for x in range(max(0,round(cx-(rx-lx)*.17)),min(w,round(cx+(rx-lx)*.17)),3)]
        if not samples or sum(max(v)<145 and v[2]>=v[0]-8 and v[2]>=v[1]+5 for v in samples)<len(samples)*.48:continue
        score=sum(v[0] for v in results)+min(v[0] for v in results)*1.5
        if best is None or score>best[0]:best=(score,lx,ty,rx,by,cx,cy)
    if best is None:return None
    _,l,t,r,b,cx,cy=best
    # Remove horizontal UI bands covering already-missing tips (e.g. the
    # full-width nameplate or black letterbox in an Atlas image).
    y0,y1=0,h
    for y in range(round(min(cy,h*.26))):
        if sum(gold[y*w:(y+1)*w])>=w*.65:y0=y+2
    for y in range(h-1,round(max(cy,h*.73)),-1):
        band=pixels[y*w:(y+1)*w]
        if sum(max(p)<=20 for p in band)>=w*.96:y1=y
        else:break
    # Flat fill sampled from actual dark terrain, not copied/generated
    # features. Missing source tips therefore do not invent portal positions.
    terrain=[]
    for y in range(max(0,round(t)),min(h,round(b)),3):
        for x in range(max(0,round(l)),min(w,round(r)),3):
            dist=abs(x-cx)/((r-l)/2)+abs(y-cy)/((b-t)/2)
            if .72<=dist<=.93 and dark[y*w+x]:terrain.append(pixels[y*w+x])
    colour=tuple(sorted(p[i] for p in terrain)[len(terrain)//2] for i in range(3)) if terrain else (48,42,59)
    return (l*W/w,t*H/h,r*W/w,b*H/h),(max(0,round(y0*H/h)),min(H,round(y1*H/h))),colour

def aligned_art(image,geometry):
    """Project only observed terrain into an aspect-correct virtual diamond."""
    (l,t,r,b),(y0,y1),colour=geometry
    factor=min(1,1560/max(r-l,b-t))
    w,h=max(1,round((r-l)*factor)),max(1,round((b-t)*factor))
    # Cropping vertical HUD doesn't stretch or shift terrain; subtract that
    # origin from the source coordinates. Out-of-image pixels stay transparent.
    src=image.crop((0,y0,image.width,y1)).convert('RGBA')
    art=src.transform((w,h),Image.Transform.EXTENT,(l,t-y0,r,b-y0),
                      resample=Image.Resampling.BICUBIC,fillcolor=(0,0,0,0))
    # The actual rim has rounded/shortened tips. Clip inside the measured
    # diagonal lines rather than a bounding rectangle; slightly inset to
    # remove the compressed/antialiased old gold outline.
    cx,cy=(w-1)/2,(h-1)/2;rx,ry=cx*.972,cy*.972
    dx,dy=rx*.074,ry*.074
    poly=[(cx-dx,cy-ry+dy),(cx+dx,cy-ry+dy),
          (cx+rx-dx,cy-dy),(cx+rx-dx,cy+dy),
          (cx+dx,cy+ry-dy),(cx-dx,cy+ry-dy),
          (cx-rx+dx,cy+dy),(cx-rx+dx,cy-dy)]
    mask=Image.new('L',(w,h));ImageDraw.Draw(mask).polygon(poly,fill=255)
    art.putalpha(ImageChops.multiply(art.getchannel('A'),mask))
    # Flat terrain-coloured bed: when a source is cropped at its sides, there
    # is no stretched image, duplicated old frame, or fabricated terrain.
    bed=Image.new('RGBA',(w,h),(*colour,255));bed.alpha_composite(art)
    return bed


def complete_reference(image,geometry):
    """Reject heavily cropped reference art without deleting files/metadata.

    Preserve small missing decorative tips, reject sources that lose a
    substantial part of the terrain. Local prints are never discarded.
    """
    (l,t,r,b),(y0,y1),_=geometry
    visible_w=max(0,min(r,image.width)-max(l,0))
    visible_h=max(0,min(b,y1)-max(t,y0))
    return visible_w/(r-l)>=.82 and visible_h/(b-t)>=.88
