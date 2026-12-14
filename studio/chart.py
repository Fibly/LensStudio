"""Bundled focusing target, decoded once into scene-linear RGB."""
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def pixels():
    with Image.open(Path(__file__).with_name('assets')/'focus-chart.webp') as image:
        encoded=np.asarray(image.convert('RGB'))
    codes=np.arange(256,dtype=np.float32)/255
    linear=np.where(codes<=.04045,codes/12.92,((codes+.055)/1.055)**2.4)
    a=np.ascontiguousarray(linear[encoded],dtype=np.float32)
    a.setflags(write=False)
    return a


@lru_cache(maxsize=1)
def aspect_ratio():
    with Image.open(Path(__file__).with_name('assets')/'focus-chart.webp') as image:return image.width/image.height


def fitted_width(p):
    from .optics import focal_lengths
    fx,fy=focal_lengths(p)
    ratio=aspect_ratio()
    width=.9*min(p.sensor_width*p.preview['distance']/max(abs(fx),1e-6),p.sensor_height*p.preview['distance']/max(abs(fy),1e-6)*ratio)
    if not np.isfinite(width) or width<=0:raise ValueError('Cannot fit chart for this prescription')
    return float(width)


def width_mm(p):
    return float(p.preview.get('chart_width_mm',1200.))*float(p.preview.get('chart_scale',1.))


def sample_chart(px,py,width):
    a=pixels();h,w=a.shape[:2];height=width*h/w
    u=np.asarray(px)/width+.5;v=.5-np.asarray(py)/height
    valid=np.isfinite(u)&np.isfinite(v)&(u>=0)&(u<=1)&(v>=0)&(v<=1)
    x=np.clip(np.nan_to_num(u,nan=0,posinf=0,neginf=0),0,1)*(w-1)
    y=np.clip(np.nan_to_num(v,nan=0,posinf=0,neginf=0),0,1)*(h-1)
    x0=x.astype(int);y0=y.astype(int);x1=np.minimum(x0+1,w-1);y1=np.minimum(y0+1,h-1)
    tx=(x-x0)[:,None];ty=(y-y0)[:,None]
    result=(a[y0,x0]*(1-tx)+a[y0,x1]*tx)*(1-ty)+(a[y1,x0]*(1-tx)+a[y1,x1]*tx)*ty
    result[~valid]=.025
    return result


def preview_dimensions(p,width=None):
    if width is None:
        from .render_settings import preview_dimensions as dimensions
        return dimensions(p)
    # Bound extreme aspect ratios while retaining square pixels.
    scale=min(width/p.sensor_width,width/p.sensor_height)
    return max(1,round(p.sensor_width*scale)),max(1,round(p.sensor_height*scale))
