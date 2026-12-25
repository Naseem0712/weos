"""Bake optical preview images from the app-owned illustration backgrounds.

No customer photos, dimensions, material pricing or engineering data used.
Optical distortion is illustrative, not calibrated glass transmission. Baking
avoids live SVG turbulence/blur filters on every moving sash on mobile.
"""
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
from scipy.ndimage import map_coordinates, gaussian_filter, zoom

ROOT=Path(__file__).resolve().parents[1]/"WEOS/website/room-assets"

def bake(scene):
    src=Image.open(ROOT/(scene+".webp")).convert("RGB")
    rgb=np.asarray(src,dtype=np.float32)
    h,w=rgb.shape[:2]
    yy,xx=np.mgrid[:h,:w].astype(np.float32)
    # Thin, tightly spaced vertical glass ribs produce directional refraction.
    period=w/100
    dx=4.5*np.sin(2*np.pi*xx/period)+1.4*np.sin(4*np.pi*xx/period+.5)
    fluted=np.stack([map_coordinates(rgb[:,:,c],[yy,xx+dx],order=1,mode="reflect") for c in range(3)],axis=-1)
    fluted=gaussian_filter(fluted,[.15,.65,0])
    Image.fromarray(np.uint8(np.clip(fluted,0,255))).save(ROOT/(scene+"-fluted.webp"),quality=81,method=5)
    # Irregular hammered/cloud glass: correlated variations across both axes.
    rng=np.random.default_rng(509)
    nh,nw=max(4,round(h/12)),max(4,round(w/12))
    def field():
        grid=rng.normal(size=(nh,nw))
        f=zoom(grid,(h/nh,w/nw),order=3)[:h,:w]
        if f.shape!=(h,w):f=np.pad(f,((0,h-f.shape[0]),(0,w-f.shape[1])),mode="edge")
        return gaussian_filter(f,1.2)
    u,v=field(),field()
    cloud=np.stack([map_coordinates(rgb[:,:,c],[yy+v*5.5,xx+u*7],order=1,mode="reflect") for c in range(3)],axis=-1)
    # Subtle highlights at distorted cell edges without replacing scene detail.
    gy,gx=np.gradient(u)
    highlights=np.clip(np.sqrt(gx*gx+gy*gy)*1.2,0,.16)[...,None]
    cloud=cloud*(1-highlights)+224*highlights
    cloud=gaussian_filter(cloud,[.35,.35,0])
    Image.fromarray(np.uint8(np.clip(cloud,0,255))).save(ROOT/(scene+"-cloud.webp"),quality=82,method=5)
    src.filter(ImageFilter.GaussianBlur(radius=7)).save(ROOT/(scene+"-frosted.webp"),quality=79,method=5)

for scene in ("kitchen","privacy"):
    bake(scene)
