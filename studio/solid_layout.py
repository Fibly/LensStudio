"""Tessellation of the physical sag surfaces and glass rims, with UID ownership."""
from functools import lru_cache
import numpy as np
from .geometry import frames
from .exchange import surface_sag


@lru_cache(maxsize=8)
def _topology(radial, angular):
    """Reusable index order for concentric rings, including the seam and rim."""
    j = np.arange(angular)
    k = (j + 1) % angular
    a = j + np.arange(radial)[:, None] * angular
    b = k + np.arange(radial)[:, None] * angular
    # Only the second triangle has area at the centre.
    pairs = np.stack([a, a+angular, b, b, a+angular, b+angular], axis=-1)
    faces = np.concatenate([pairs[0, :, 3:], pairs[1:].reshape(-1, 3)])
    rims = np.stack([j, j+angular, k, k, j+angular, k+angular], axis=-1).reshape(-1, 3)
    return faces, rims


def lens_triangles(project,radial=7,angular=32):
    poses=frames(project);triangles=[];owners=[];edges={}
    faces, rims = _topology(radial, angular)
    theta=np.linspace(0,2*np.pi,angular,endpoint=False)
    for index,(surface,(matrix,origin)) in enumerate(zip(project.surfaces,poses)):
        if surface.kind=='stop':continue
        radius=np.linspace(0,surface.aperture,radial+1)
        x=radius[:,None]*np.cos(theta);y=radius[:,None]*np.sin(theta)
        try:
            sag=surface_sag(surface,x,y)
            points=np.stack([x,y,sag],axis=-1)@matrix.T+origin
        except (ValueError,FloatingPointError):continue
        if not np.isfinite(points).all():continue
        edges[index]=points[-1]
        triangles.append(points.reshape(-1, 3)[faces])
        owners.append(np.full(len(faces), index, np.int32))
    for index,surface in enumerate(project.surfaces[:-1]):
        if surface.material=='Air' or index not in edges or index+1 not in edges:continue
        front,back=edges[index],edges[index+1]
        triangles.append(np.concatenate([front, back])[rims])
        owners.append(np.full(len(rims), index, np.int32))
    if not triangles:
        return np.empty((0, 3, 3), float), np.empty(0, np.int32)
    return np.concatenate(triangles), np.concatenate(owners)
