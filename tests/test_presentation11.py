"""Linear presentation must avoid tone mapping on the UI path and retain raw data."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication
from studio.ui.image_view import ImageView


def test_accelerated_preparation_keeps_raw_and_defers_cpu_tone_map(monkeypatch):
    _app = QApplication.instance() or QApplication([])
    view = ImageView()
    monkeypatch.setattr(view, 'accelerated', lambda: True, raising=False)
    def forbidden(*args):
        raise AssertionError('GPU presentation must not tone-map on the UI thread')
    monkeypatch.setattr(view, '_display_image', forbidden)
    raw = np.array([[[2., .3, -1.], [np.inf, np.nan, 1000.]]], np.float32)
    view.show_array(raw, normalize=True, exposure=1.)
    view.resize(400, 200)
    view.set_desqueeze(2.)
    rect = view.image_rect()
    sample = view.pixel_at(QPointF(rect.left()+rect.width()*.25, rect.center().y()))
    assert sample['linear_rgb'] == [2., float(np.float32(.3)), -1.]
    assert view.display_frame.maximum == 1000.
    assert not view.linear.flags.writeable
    np.testing.assert_array_equal(view.linear, raw)
    view.set_exposure(-2.)
    view.set_comparison(raw.copy())
    assert view.display_frame.linear is view.linear
    view.close()


def test_shared_gpu_frame_reuses_payload_and_independent_controls(monkeypatch):
    _app = QApplication.instance() or QApplication([])
    first, second = ImageView(), ImageView()
    for view in (first, second):
        monkeypatch.setattr(view, 'accelerated', lambda: True, raising=False)
        monkeypatch.setattr(view, '_display_image', lambda *args: (_ for _ in ()).throw(AssertionError('CPU map')))
    first.show_array(np.arange(18, dtype=np.float32).reshape(2,3,3), True, 1.)
    second.show_shared_frame(first)
    assert first.display_frame is second.display_frame
    assert first.display_frame.rgba is second.display_frame.rgba
    second.set_exposure(-1.)
    second.set_desqueeze(1.5)
    assert first.exposure == 1. and first.desqueeze == 1.
    np.testing.assert_array_equal(first.linear, second.linear)
    first.close();second.close()
def test_restart_keeps_last_gpu_frame_without_requesting_cpu_tone_map(monkeypatch):
    from types import SimpleNamespace
    from studio.app import Window
    from studio.ui.image_view import ImageView
    from PySide6.QtWidgets import QApplication
    _app=QApplication.instance() or QApplication([])
    view=ImageView();view.linear=np.ones((8,12,3),np.float32)
    def unexpected(*args):raise AssertionError('Restart forced CPU display conversion')
    monkeypatch.setattr(view,'_display_image',unexpected)
    window=SimpleNamespace(jobs=SimpleNamespace(cancel=lambda *args:None),invalidate_image=lambda:None,
        preview_image=view,preview_status=SimpleNamespace(setText=lambda text:None),blender_preview_paused=True,show_blender_pause=lambda:None)
    Window.restart_render(window)
    assert view.linear.shape==(8,12,3) and view._image is None

def test_flare_overlay_reuses_paths_and_invalidates_for_display_coordinates():
    from studio.model import example
    from studio.ui.flare_tools import FlareTools
    from PySide6.QtWidgets import QMainWindow,QWidget,QVBoxLayout
    from PySide6.QtGui import QImage,QPainter
    from types import SimpleNamespace
    _app=QApplication.instance() or QApplication([]);window=QMainWindow()
    window.p=example();window.interacting=False;window.compute_flare=lambda *args:None;window.stop_flare=lambda:None
    container=QWidget();layout=QVBoxLayout(container);window.setCentralWidget(container)
    window.p.preview['scene']='Flare bench'
    window.preview_image=ImageView();layout.addWidget(window.preview_image)
    window.flare_panel=SimpleNamespace(table=SimpleNamespace(selectRow=lambda row:None))
    from studio.ui.flare_panel import FlarePanel
    window.edit_preview=lambda *args:None;window.isolate_ghost=lambda *args:None;window.flare_panel=FlarePanel(window)
    tools=FlareTools(window);view=window.preview_image;view.resize(400,240);view.linear=np.ones((20,20,3),np.float32)
    tools.accept([{'centroid_mm':[0.,0.],'bounds_mm':[-1.,1.,-1.,1.],'path':[0,1]}],{'source':{'status':'blocked'}})
    image=QImage(400,240,QImage.Format_ARGB32_Premultiplied);image.fill(0);painter=QPainter(image)
    try:
        tools.paint(view,painter);first=tools.paths[view];tools.paint(view,painter)
        assert tools.paths[view] is first and first[1].elementCount()>0
        view.set_desqueeze(2.);tools.paint(view,painter);assert tools.paths[view] is not first
        tools.select(0);tools.paint(view,painter);assert tools.paths[view][2].elementCount()>0
    finally:painter.end();window.preview_image.close();window.close()
