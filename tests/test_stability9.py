import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QEvent,QPointF,Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import pytest
from test_preview8_ui import editor as editor,mouse


def test_focus_keeps_short_decimal_without_rounding_exact_value():
    from studio.ui.controls import PrecisionSpin
    app=QApplication.instance() or QApplication([])
    w=PrecisionSpin();w.setRange(-100,100);w.setValue(.3);w.show();w.setFocus();app.processEvents()
    assert w.text()=='0.3'
    exact=.12345678901234567;w.setValue(exact);w.clearFocus();app.processEvents();w.setFocus();app.processEvents()
    assert w.value()==exact
    QTest.keyClick(w.lineEdit(),Qt.Key_A,Qt.ControlModifier);QTest.keyClicks(w.lineEdit(),'0.12345678901234567');QTest.keyClick(w.lineEdit(),Qt.Key_Return)
    assert w.value()==exact
    w.close()


def test_decimal_scrub_is_short_and_shift_does_not_jump(editor):
    spin=editor.aperture;spin.setValue(10.3);line=spin.lineEdit();start=QPointF(line.rect().center())
    mouse(line,QEvent.MouseButtonPress,start);mouse(line,QEvent.MouseMove,start+QPointF(20,0))
    ordinary=spin.value();assert '999999' not in spin.text() and '0000000' not in spin.text()
    mouse(line,QEvent.MouseMove,start+QPointF(20,0),Qt.ShiftModifier);assert spin.value()==ordinary
    mouse(line,QEvent.MouseMove,start+QPointF(40,0),Qt.ShiftModifier)
    assert spin.value()==pytest.approx(10.3+22*spin.singleStep()/8)
    mouse(line,QEvent.MouseButtonRelease,start+QPointF(40,0));assert len(editor.undo_stack)==2
    editor.undo();assert spin.value()==pytest.approx(10.3)


def test_fake_glass_changes_only_display_and_survives_sync(editor):
    w=editor;before=w.p.to_dict();w.lens_shading.setCurrentText('Fake Glass');w.glass_opacity.setValue(30)
    assert w.lens_view.shading=='Fake Glass' and w.lens_view.glass_opacity==pytest.approx(.3)
    assert w.p.to_dict()==before and not w.undo_stack
    w.preview_tools.sync();assert w.lens_shading.currentText()=='Fake Glass'
    w.lens_shading.setCurrentText('Solid');assert not w.glass_opacity.isVisible()


def test_probe_rejects_native_failure_even_when_json_claims_success(tmp_path):
    import sys
    from studio.startup import run_child
    output=tmp_path/'probe.json'
    code="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('{\"passed\":true}'); sys.exit(19)"
    result=run_child([sys.executable,'-c',code,str(output)],output,5)
    assert not result['passed'] and result['exit_code']==19


def test_probe_timeout_and_old_success_do_not_admit_backend(tmp_path):
    import sys
    from studio.startup import run_child
    output=tmp_path/'probe.json';output.write_text('{"passed":true}')
    result=run_child([sys.executable,'-c','pass'],output,5)
    assert not result['passed']
    result=run_child([sys.executable,'-c','import time;time.sleep(4)'],output,.1)
    assert not result['passed'] and result['timed_out']


def test_failed_preview_retains_image_and_does_not_resubmit(editor,monkeypatch):
    import numpy as np
    w=editor;last=np.ones((8,12,3),np.float32);w.preview_image.show_array(last);w.last_image=last.copy()
    calls=[];monkeypatch.setattr(w.jobs,'submit',lambda *args,**kwargs:calls.append(args))
    w.job_failed(w.revision,'render','Numerical stop aiming failure')
    w.render_next();w.render_next()
    assert not calls and np.array_equal(w.preview_image.linear,last) and np.array_equal(w.last_image,last)
    assert 'last valid' in w.preview_image.badge


def test_failed_final_render_settles_its_progress_strip(editor):
    from studio.ui.activity import sync_image_progress
    w=editor;w.p.preview['mode']='Physical reference';w.sample=0
    sync_image_progress(w)
    assert not w.image_progress.isHidden()
    w.job_failed(w.revision,'render','Absorption data is missing for Glass')
    sync_image_progress(w)
    assert w.image_progress.isHidden() and not w.render_busy
    w.restart_render()
    sync_image_progress(w)
    assert not w.image_progress.isHidden()


def test_corrupt_glass_preference_recovers_to_default(editor):
    editor.session.view_state['glass_opacity']='bad';editor.preview_tools.sync()
    assert editor.glass_opacity.value()==25


@pytest.mark.parametrize('value',['bad',None,float('nan'),float('inf'),10**100])
def test_corrupt_readability_recovers_default_or_bounds(value):
    from studio.ui.preferences import readability
    class Settings:
        def __init__(self,*args):pass
        def value(self,key,default=None):return value if key=='font_scale' else 'invalid'
    scale,contrast=readability(Settings());assert scale in (100,160) and not contrast


def test_corrupt_readability_theme_initializes_in_fresh_process():
    import subprocess,sys
    script='''from PySide6 import QtCore
from PySide6.QtWidgets import QApplication
from studio.ui.theme import apply_theme
class Settings:
    def __init__(self,*args):pass
    def value(self,key,default=None):return "corrupt" if key=="font_scale" else "invalid"
QtCore.QSettings=Settings
app=QApplication([])
apply_theme(app)
assert "font-size:12px" in app.styleSheet()
'''
    result=subprocess.run([sys.executable,'-c',script],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr


def test_scrollable_inspection_controls_follow_font_changes_in_fresh_process():
    import subprocess,sys
    script='''from PySide6.QtWidgets import QApplication,QWidget,QHBoxLayout,QComboBox
from studio.ui.preview_tools import ToolStrip
from studio.ui.controls import numeric
from studio.ui.preferences import apply_preferences
app=QApplication([]);apply_preferences(app,100)
row=QWidget();layout=QHBoxLayout(row);layout.addWidget(numeric(10,70," %",1));combo=QComboBox();combo.addItems(["Solid","Fake Glass"]);layout.addWidget(combo)
strip=ToolStrip(row);strip.resize(200,strip.height());strip.show();app.processEvents();app.processEvents();before=strip.height()
apply_preferences(app,160);app.processEvents();app.processEvents()
assert strip.height()>before,(before,strip.height())
assert strip.viewport().height()>=row.minimumSizeHint().height()
strip.close()
'''
    result=subprocess.run([sys.executable,'-c',script],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
