"""Owned-window shader readback, color parity and upload-reuse checks."""
import argparse,json,os,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--backend',choices=['vulkan','d3d11','cpu'],required=True)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    os.environ['LENSSTUDIO_GRAPHICS']=args.backend
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    from PySide6.QtCore import QPointF
    from studio.ui.image_view import ImageView
    from studio.optics import _core
    app=QApplication([]);view=ImageView();view.resize(512,384);view.show()
    out=args.output;out.mkdir(parents=True,exist_ok=True);report={'backend':args.backend,'checks':[],'errors':[]}
    def wait():
        end=time.monotonic()+10
        while time.monotonic()<end:
            app.processEvents();c=view.rhi_canvas
            if not c or c.failed or c.initialized and c.rendered_serial==c.frame_serial:return
            time.sleep(.001)
        raise TimeoutError('Presentation frame timed out')
    def pixels(image):
        image=image.convertToFormat(QImage.Format_RGBA8888)
        return np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(image.height(),image.width(),4).copy()
    try:
        rng=np.random.default_rng(42);a=np.exp(rng.uniform(-8,8,(384,512,3))).astype(np.float32)
        a[0,:5]=[[np.nan,np.inf,-np.inf],[-1,0,1],[1e35,1e30,1e20],[.1,.3,.7],[1,2,3]]
        # Disable optional badges/overlays: compare center pixels without painter geometry.
        view.show_array(a);wait()
        if view.rhi_canvas:assert view.accelerated(),view.rhi_canvas.error
        for normalized,exposure in [(False,0),(False,10),(True,0),(True,-2)]:
            view.normalize=normalized;view.set_exposure(exposure);wait()
            image=view.rhi_canvas.grabFramebuffer() if view.rhi_canvas else view.grab().toImage()
            actual=pixels(image)[:,:,:3];expected=_core.display_pixels(a,normalized,exposure)
            # Native 1:1 display should agree to at most one 8-bit code value.
            assert actual.shape==expected.shape,(actual.shape,expected.shape)
            delta=abs(actual.astype(int)-expected.astype(int));error=int(delta.max())
            assert error<=1,error
            report['checks'].append({'normalize':normalized,'exposure':exposure,'max_byte_error':error})
        c=view.rhi_canvas;before=c.linear_uploads if c else None
        for i in range(12):
            view.set_exposure(i/12);view.set_desqueeze(1.33);view.pan=QPointF(i,0);view.update();wait()
        if c:assert c.linear_uploads==before
        view.set_comparison(a*.5);wait();before=c.linear_uploads if c else None
        for split in [.2,.5,.8]:view.set_split(split);wait()
        if c:assert c.linear_uploads==before
        report['upload_reuse']=True;view.grab().save(str(out/'presentation.png'))
        report['passed']=True
    except Exception as error:
        report['errors'].append(repr(error));report['passed']=False;raise
    finally:
        view.close();app.processEvents();(out/'presentation.json').write_text(json.dumps(report,indent=2))
    return report

if __name__=='__main__':main()
