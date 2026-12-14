"""Finite emissive discs for the existing OptiX scene visibility backend."""
import numpy as np
from .bokeh import light_grid,packed_grid


def scene(project,segments=512):
    from .scene import MeshScene
    centers,colors,basis,radius=light_grid(project)
    theta=np.arange(segments+1)*2*np.pi/segments
    ring=np.column_stack([radius*np.cos(theta),radius*np.sin(theta),np.zeros(len(theta))])@basis
    vertices=[];radiance=[]
    for center,color in zip(centers,colors):
        vertices.extend(np.stack([np.tile(center,(segments,1)),ring[:-1]+center,ring[1:]+center],axis=1));radiance.extend(np.tile(color,(segments,1)))
    # An unlit plane supplies the same background radiance behind the discs.
    # Scene transforms place the subject at -distance, so encode lens coordinates
    # relative to that existing translation rather than changing the focus setting.
    grid=packed_grid(project);side=np.sign((-grid[9:12])@basis[2]) or 1
    local=np.array([[-1e5,-1e5,-side*.01],[1e5,-1e5,-side*.01],[1e5,1e5,-side*.01],[-1e5,1e5,-side*.01]])
    background=local@basis+grid[9:12]
    vertices.extend(background[[[0,1,2],[0,2,3]]]);radiance.extend([[.003,.004,.008]]*2)
    vertices=np.asarray(vertices);vertices[:,:,2]+=project.preview['distance']
    return MeshScene(vertices,np.asarray(radiance),np.zeros((len(vertices),3,2)),[None]*len(vertices))


def render(gpu,project,width,height,sample,cancel=None,diagnostics=False):
    key=(*packed_grid(project),project.preview['distance'])
    if not hasattr(gpu,'bokeh_scenes'):gpu.bokeh_scenes={}
    with gpu.lock:
        if key not in gpu.bokeh_scenes:
            if len(gpu.bokeh_scenes)>=2:gpu.bokeh_scenes.pop(next(iter(gpu.bokeh_scenes))).close()
            gpu.bokeh_scenes[key]=scene(project)
        emitter=gpu.bokeh_scenes[key]
        if not emitter.handle:raise RuntimeError('OptiX bokeh scene unavailable: '+str(emitter.backend_reason))
        q=project.clone();q.preview.update(subject_x=0.,subject_y=0.,subject_rotation_y=0.,subject_scale=1.,environment_strength=1.,light_intensity=0.)
        image,report=gpu.render_scene(q,emitter,width,height,sample,cancel,diagnostics=True)
    report.update(scene='finite luminous discs',emitter_segments=512,source_geometry='oriented disc tessellation',sampling_qualified=None)
    return (image,report) if diagnostics else image
