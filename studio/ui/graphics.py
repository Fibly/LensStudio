"""Pinned Qt RHI presentation with one backend per top-level window."""
import os
import sys
import time
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QSize,QByteArray,QEvent
from PySide6.QtGui import (QImage,QColor,QShader,QRhiBuffer,QRhiTexture,QRhiSampler,QRhiShaderStage,
 QRhiShaderResourceBinding,QRhiVertexInputBinding,QRhiVertexInputAttribute,QRhiVertexInputLayout,
 QRhiGraphicsPipeline,QRhiDepthStencilClearValue,QRhiViewport,QRhiCommandBuffer,
 QRhiTextureSubresourceUploadDescription,QRhiTextureUploadDescription,QRhiTextureUploadEntry)
from PySide6.QtWidgets import QRhiWidget,QApplication
from .theme import COLORS

_backend=None
_reason=None


def backend():
    global _backend
    if _backend is None:
        requested=os.environ.get('LENSSTUDIO_GRAPHICS','vulkan').lower()
        if requested not in ('vulkan','d3d11','cpu'):requested='vulkan'
        _backend='cpu' if QApplication.platformName() in ('offscreen','minimal') or ('--smoke' in sys.argv and 'LENSSTUDIO_GRAPHICS' not in os.environ) or requested=='cpu' else requested
    return _backend


def preflight(app):
    global _backend,_reason
    if backend()=='cpu':return
    import time
    for api in (backend(),'d3d11','cpu'):
        if api=='cpu':_backend='cpu';break
        # Windows does not reliably expose a swapchain for a tiny probe window.
        probe=RhiCanvas();probe.resize(256,160);probe.show()
        end=time.monotonic()+1.
        while not probe.initialized and not probe.failed and time.monotonic()<end:app.processEvents()
        passed=probe.initialized and not probe.failed;probe.close();probe.deleteLater();app.processEvents()
        if passed:_backend=api;return
        _reason=f'{api} initialization failed: '+str(probe.error or 'no frame submitted');_backend='d3d11'


class RhiCanvas(QRhiWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.initialized=False;self.failed=False;self.error=None
        self.setApi({'vulkan':self.Api.Vulkan,'d3d11':self.Api.Direct3D11}.get(backend(),self.Api.Null))
        self.setAttribute(Qt.WA_TransparentForMouseEvents);self.frame=QImage(1,1,QImage.Format_RGBA8888);self.frame.fill(Qt.transparent)
        self.vertices=np.empty((0,10),np.float32);self.resources=[];self.frame_dirty=True;self.mesh_dirty=True;self.transparent=False
        self.mesh_key=None;self.indices=np.empty(0,np.uint32);self.indices_dirty=True;self.solid_matrix=np.eye(4);self.view_normal=np.array([0.,0.,1.])
        self.frame_serial=0;self.rendered_serial=-1
        self.linear_frame=None;self.comparison_frame=None;self.linear_uploads=0
        self.last_prepare_ms=0.;self.last_commands_ms=0.;self.last_upload_bytes=0
        self.linear_options=np.zeros(20,np.float32);self._uploaded_linear=None;self._uploaded_comparison=None
        self.lines=np.empty((0,10),np.float32);self.line_key=None;self.lines_dirty=True
        self.renderFailed.connect(self.failure)
        self.fence_enabled=os.environ.get('LENSSTUDIO_PRESENTATION_FENCE')=='1'
        self.completed_serial=-1;self.last_completion_ms=None;self.completion_error=None
        self.frameSubmitted.connect(self.complete_frame)
    def event(self,event):
        kind=event.type()
        if kind==QEvent.WindowAboutToChangeInternal:
            self._rebind_window_device=self.rhi() is not None
        result=super().event(event)
        if kind==QEvent.WindowChangeInternal and getattr(self,'_rebind_window_device',False):
            self._rebind_window_device=False
            # Qt 6.11 leaves the old QRhi pointer until the next paint, even
            # after removing its cleanup callback. A hidden editor may never
            # paint again before that window dies. The supported offscreen
            # grab rebinds it now, without changing the editor's visibility.
            self.grabFramebuffer()
        return result
    def complete_frame(self):
        """Opt-in qualification fence; ordinary rendering stays asynchronous."""
        if not self.fence_enabled or not self.initialized or self.rendered_serial<=self.completed_serial:return
        started=time.perf_counter()
        try:
            result=self.rhi().finish()
            if result is not None and result!=self.rhi().FrameOpResult.FrameOpSuccess:
                raise RuntimeError(f'RHI completion fence failed: {result}')
            self.completed_serial=self.rendered_serial
            self.last_completion_ms=(time.perf_counter()-started)*1000
        except Exception as error:
            self.completion_error=str(error)
    def frame_completed(self,frame,after_serial=-1):
        """Match GPU completion to the requested immutable image upload."""
        serial=self.completed_serial if self.fence_enabled else self.rendered_serial
        return (frame is not None and not self.failed and not self.completion_error and
                serial>after_serial and serial==self.rendered_serial and self._uploaded_linear is frame)
    def failure(self):
        self.failed=True;self.hide();self.error=self.error or 'Graphics backend failed; CPU presentation remains available'
        if self.parentWidget():self.parentWidget().update()
    def set_frame(self,frame,vertices=None,*,matrix=None,normal=None,mesh_key=None,indices=None,lines=None,line_key=None):
        # An unchanged overlay can be reused while the 3D camera moves.
        if frame is not None:
            self.frame=frame;self.frame_dirty=True
        self.frame_serial+=1
        if vertices is not None:
            if mesh_key is None or self.mesh_key!=mesh_key:
                self.vertices=np.ascontiguousarray(vertices,dtype=np.float32);self.mesh_dirty=True;self.mesh_key=mesh_key
                self.transparent=bool(len(self.vertices) and np.any(self.vertices[:,9]<1))
            if indices is not self.indices and (indices is not None or self.indices.size):
                self.indices=np.ascontiguousarray(indices,dtype=np.uint32) if indices is not None else np.empty(0,np.uint32)
                self.indices_dirty=True
            if matrix is not None:self.solid_matrix=np.asarray(matrix,float)
            if normal is not None:self.view_normal=np.asarray(normal,float)
        if lines is not None and line_key!=self.line_key:
            self.lines=np.ascontiguousarray(lines,dtype=np.float32);self.line_key=line_key;self.lines_dirty=True
        self.update()
    def resource(self,obj):
        if not obj.create():raise RuntimeError('RHI resource creation failed')
        self.resources.append(obj);return obj
    def set_linear_frame(self,frame,rect,size,normalize,exposure,comparison=None,split=.5,smooth=True):
        self.linear_frame=frame;self.comparison_frame=comparison
        if frame is None:return
        w,h=max(1,size.width()),max(1,size.height());height,width=frame.linear.shape[:2]
        self.linear_options=np.asarray([
            rect.left()/w,rect.top()/h,rect.width()/w,rect.height()/h,
            2.**exposure,1./frame.maximum if normalize else 0.,
            1./comparison.maximum if normalize and comparison is not None else 0.,0.,
            float(smooth),split,float(comparison is not None),0.,
            17/255,27/255,34/255,1.,width,height,0.,0.],np.float32)
    def initialize(self,cb):
        try:
            self.releaseResources();rhi=self.rhi();self.initialized=False
            self.uniform=self.resource(rhi.newBuffer(QRhiBuffer.Dynamic,QRhiBuffer.UniformBuffer,64))
            self.solid_uniform=self.resource(rhi.newBuffer(QRhiBuffer.Dynamic,QRhiBuffer.UniformBuffer,80))
            self.quad=self.resource(rhi.newBuffer(QRhiBuffer.Immutable,QRhiBuffer.VertexBuffer,64))
            self.mesh=self.resource(rhi.newBuffer(QRhiBuffer.Dynamic,QRhiBuffer.VertexBuffer,max(self.vertices.nbytes,40)))
            self.line_buffer=self.resource(rhi.newBuffer(QRhiBuffer.Dynamic,QRhiBuffer.VertexBuffer,max(self.lines.nbytes,40)))
            self.index_buffer=self.resource(rhi.newBuffer(QRhiBuffer.Dynamic,QRhiBuffer.IndexBuffer,max(self.indices.nbytes,4)))
            self.texture=self.resource(rhi.newTexture(QRhiTexture.RGBA8,self.frame.size()))
            self.sampler=self.resource(rhi.newSampler(QRhiSampler.Linear,QRhiSampler.Linear,QRhiSampler.None_,QRhiSampler.ClampToEdge,QRhiSampler.ClampToEdge))
            self.bindings=rhi.newShaderResourceBindings()
            self.bindings.setBindings([QRhiShaderResourceBinding.uniformBuffer(0,QRhiShaderResourceBinding.VertexStage,self.uniform),
                                      QRhiShaderResourceBinding.sampledTexture(1,QRhiShaderResourceBinding.FragmentStage,self.texture,self.sampler)])
            self.resource(self.bindings)
            self.solid_bindings=rhi.newShaderResourceBindings();self.solid_bindings.setBindings([QRhiShaderResourceBinding.uniformBuffer(0,QRhiShaderResourceBinding.VertexStage,self.solid_uniform)]);self.resource(self.solid_bindings)
            self.image_pipeline=self.pipeline('preview',self.bindings,16,False)
            self.linear_uniform=self.resource(rhi.newBuffer(QRhiBuffer.Dynamic,QRhiBuffer.UniformBuffer,80))
            if not rhi.isTextureFormatSupported(QRhiTexture.RGBA32F):
                if self.linear_frame is not None:raise RuntimeError('Floating-point image textures unavailable')
                self.linear_pipeline=None
            else:
                self.linear_texture=self.resource(rhi.newTexture(QRhiTexture.RGBA32F,QSize(1,1)))
                self.comparison_texture=self.resource(rhi.newTexture(QRhiTexture.RGBA32F,QSize(1,1)))
                self.linear_sampler=self.resource(rhi.newSampler(QRhiSampler.Nearest,QRhiSampler.Nearest,QRhiSampler.None_,QRhiSampler.ClampToEdge,QRhiSampler.ClampToEdge))
                self.linear_bindings=rhi.newShaderResourceBindings()
                self.linear_bindings.setBindings([
                    QRhiShaderResourceBinding.uniformBuffer(0,QRhiShaderResourceBinding.VertexStage,self.uniform),
                    QRhiShaderResourceBinding.sampledTexture(1,QRhiShaderResourceBinding.FragmentStage,self.linear_texture,self.linear_sampler),
                    QRhiShaderResourceBinding.uniformBuffer(2,QRhiShaderResourceBinding.FragmentStage,self.linear_uniform),
                    QRhiShaderResourceBinding.sampledTexture(3,QRhiShaderResourceBinding.FragmentStage,self.comparison_texture,self.linear_sampler)])
                self.resource(self.linear_bindings);self.linear_pipeline=self.pipeline('linear',self.linear_bindings,16,False)
            self.solid_pipeline=self.pipeline('solid',self.solid_bindings,40,True)
            self.glass_pipeline=self.pipeline('solid',self.solid_bindings,40,True,True)
            self.wire_pipeline=self.pipeline('wire',self.solid_bindings,40,True)
            updates=rhi.nextResourceUpdateBatch()
            vertices=np.array([[-1,-1,0,1],[1,-1,1,1],[-1,1,0,0],[1,1,1,0]],np.float32)
            updates.uploadStaticBuffer(self.quad,vertices.tobytes())
            updates.updateDynamicBuffer(self.uniform,0,np.asarray(rhi.clipSpaceCorrMatrix().data(),np.float32).tobytes())
            cb.resourceUpdate(updates);self.initialized=True;self.frame_dirty=True;self.mesh_dirty=True;self.indices_dirty=True;self.lines_dirty=True
        except Exception as error:self.error=str(error);self.failure()
    def pipeline(self,name,bindings,stride,solid,transparent=False):
        rhi=self.rhi();pipeline=rhi.newGraphicsPipeline();directory=Path(__file__).resolve().parents[1]/'assets/shaders'
        shaders=[QShader.fromSerialized(QByteArray((directory/(name+'.'+suffix+'.qsb')).read_bytes())) for suffix in ('vert','frag')]
        if not all(shader.isValid() for shader in shaders):raise RuntimeError('Invalid compiled RHI shader')
        pipeline.setShaderStages([QRhiShaderStage(QRhiShaderStage.Vertex,shaders[0]),QRhiShaderStage(QRhiShaderStage.Fragment,shaders[1])])
        layout=QRhiVertexInputLayout();layout.setBindings([QRhiVertexInputBinding(stride)])
        layout.setAttributes([QRhiVertexInputAttribute(0,0,QRhiVertexInputAttribute.Float3,0),QRhiVertexInputAttribute(0,1,QRhiVertexInputAttribute.Float3,12),QRhiVertexInputAttribute(0,2,QRhiVertexInputAttribute.Float4,24)] if solid else
                             [QRhiVertexInputAttribute(0,0,QRhiVertexInputAttribute.Float2,0),QRhiVertexInputAttribute(0,1,QRhiVertexInputAttribute.Float2,8)])
        pipeline.setVertexInputLayout(layout);pipeline.setShaderResourceBindings(bindings);pipeline.setSampleCount(self.sampleCount())
        pipeline.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
        pipeline.setTopology(QRhiGraphicsPipeline.Triangles if solid else QRhiGraphicsPipeline.TriangleStrip)
        if solid:pipeline.setDepthTest(True);pipeline.setDepthWrite(not transparent);pipeline.setDepthOp(QRhiGraphicsPipeline.Less)
        if name=='wire':pipeline.setTopology(QRhiGraphicsPipeline.Lines);pipeline.setDepthTest(False);pipeline.setDepthWrite(False)
        if not solid or transparent:
            blend=QRhiGraphicsPipeline.TargetBlend();blend.enable=True;blend.srcColor=QRhiGraphicsPipeline.SrcAlpha;blend.dstColor=QRhiGraphicsPipeline.OneMinusSrcAlpha
            blend.srcAlpha=QRhiGraphicsPipeline.One;blend.dstAlpha=QRhiGraphicsPipeline.OneMinusSrcAlpha;pipeline.setTargetBlends([blend])
        return self.resource(pipeline)
    def render(self,cb):
        if not self.initialized or self.failed:return
        started=time.perf_counter();self.last_upload_bytes=0;self.last_overlay_upload_bytes=0
        try:
            rhi=self.rhi();updates=rhi.nextResourceUpdateBatch()
            if self.texture.pixelSize()!=self.frame.size():
                self.texture.setPixelSize(self.frame.size())
                if not self.texture.create():raise RuntimeError('Texture resize failed')
            if self.frame_dirty:
                updates.uploadTexture(self.texture,self.frame);self.frame_dirty=False
                self.last_overlay_upload_bytes=self.frame.sizeInBytes()
            if self.linear_frame is not None:
                if self.linear_pipeline is None:raise RuntimeError('Floating-point image textures unavailable')
                for frame,texture,field in ((self.linear_frame,self.linear_texture,'_uploaded_linear'),
                                            (self.comparison_frame,self.comparison_texture,'_uploaded_comparison')):
                    if frame is None or getattr(self,field) is frame:continue
                    height,width=frame.linear.shape[:2];size=QSize(width,height)
                    if texture.pixelSize()!=size:
                        texture.setPixelSize(size)
                        if not texture.create():raise RuntimeError('Linear texture resize failed')
                    # PySide's memoryview overload rejects read-only ndarray
                    # views on Windows. One shared immutable byte payload also
                    # avoids repacking when another inspector shows this frame.
                    data=QRhiTextureSubresourceUploadDescription(frame.payload)
                    updates.uploadTexture(texture,QRhiTextureUploadDescription(QRhiTextureUploadEntry(0,0,data)))
                    setattr(self,field,frame);self.linear_uploads+=1
                    self.last_upload_bytes+=len(frame.payload)
                updates.updateDynamicBuffer(self.linear_uniform,0,self.linear_options.tobytes())
            if self.mesh_dirty and self.vertices.size:
                if self.mesh.size()<self.vertices.nbytes:self.mesh.setSize(self.vertices.nbytes);self.mesh.create()
                updates.updateDynamicBuffer(self.mesh,0,self.vertices.tobytes());self.mesh_dirty=False
            if self.indices_dirty and self.indices.size:
                if self.index_buffer.size()<self.indices.nbytes:self.index_buffer.setSize(self.indices.nbytes);self.index_buffer.create()
                updates.updateDynamicBuffer(self.index_buffer,0,self.indices.tobytes());self.indices_dirty=False
            if self.lines_dirty and self.lines.size:
                if self.line_buffer.size()<self.lines.nbytes:self.line_buffer.setSize(self.lines.nbytes);self.line_buffer.create()
                updates.updateDynamicBuffer(self.line_buffer,0,self.lines.tobytes());self.lines_dirty=False
            correction=np.asarray(rhi.clipSpaceCorrMatrix().data(),float).reshape(4,4).T
            values=np.concatenate([(correction@self.solid_matrix).T.ravel(),self.view_normal,[0.]]).astype(np.float32)
            updates.updateDynamicBuffer(self.solid_uniform,0,values.tobytes())
            self.last_prepare_ms=(time.perf_counter()-started)*1000
            size=self.renderTarget().pixelSize();cb.beginPass(self.renderTarget(),QColor(COLORS['surface.canvas']),QRhiDepthStencilClearValue(1.,0),updates)
            cb.setViewport(QRhiViewport(0,0,size.width(),size.height()))
            if self.linear_frame is not None:
                cb.setGraphicsPipeline(self.linear_pipeline);cb.setShaderResources(self.linear_bindings)
                cb.setVertexInput(0,[(self.quad,0)]);cb.draw(4)
            if self.vertices.size:
                cb.setGraphicsPipeline(self.glass_pipeline if self.transparent else self.solid_pipeline);cb.setShaderResources(self.solid_bindings)
                if self.indices.size:cb.setVertexInput(0,[(self.mesh,0)],self.index_buffer,0,QRhiCommandBuffer.IndexUInt32);cb.drawIndexed(len(self.indices))
                else:cb.setVertexInput(0,[(self.mesh,0)]);cb.draw(len(self.vertices))
            if self.lines.size:
                cb.setGraphicsPipeline(self.wire_pipeline);cb.setShaderResources(self.solid_bindings);cb.setVertexInput(0,[(self.line_buffer,0)]);cb.draw(len(self.lines))
            cb.setGraphicsPipeline(self.image_pipeline);cb.setShaderResources(self.bindings);cb.setVertexInput(0,[(self.quad,0)]);cb.draw(4);cb.endPass()
            self.rendered_serial=self.frame_serial;self.last_commands_ms=(time.perf_counter()-started)*1000
        except Exception as error:self.error=str(error);self.failure()
    def releaseResources(self):
        for obj in reversed(self.resources):obj.destroy()
        self.resources=[];self.initialized=False
        self._uploaded_linear=None;self._uploaded_comparison=None
        self.rendered_serial=-1;self.completed_serial=-1
        self.last_completion_ms=None;self.completion_error=None


def canvas(parent):
    return None if backend()=='cpu' else RhiCanvas(parent)
