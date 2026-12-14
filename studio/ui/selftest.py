"""Explicit tester qualification of the packaged Qt desktop and edit pipeline."""
import json
import sys
import time
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit
from PySide6.QtTest import QTest
from .theme import apply_theme


def run(directory):
    from ..app import Window
    from ..runtime import VERSION
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # Keep the user's saved layouts, recovery and close workflow out of the probe.
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    w = Window()
    w.auto_timer.stop();w.render_timer.stop()
    w.autosave = directory / 'probe-recovery'
    w.resize(1500, 960);w.show();app.processEvents()
    report = {'version': VERSION, 'backend': w.backend, 'platform': app.platformName()}
    try:
        assert w.fast_mode and w.commands['fast_mode'].isChecked();report['fast_default']=True
        p = w.p.clone();p.surfaces[0].radius = 62.123456789012344
        w.commit(p)
        before = w.p.to_dict();history = len(w.undo_stack)
        w.radius.setFocus();app.processEvents()
        QTest.keyClick(w.radius.lineEdit(), Qt.Key_Return)
        app.processEvents()
        assert w.p.to_dict() == before and len(w.undo_stack) == history
        report['unchanged_enter_precision'] = True
        w.reveal_editor('table');w.table.setCurrentCell(0, 0);w.table.setFocus()
        QTest.keyClick(w.table, Qt.Key_Down);app.processEvents()
        assert w.lens_view.index == 1 and w.browser.currentItem().data(0, Qt.UserRole) == w.p.surfaces[1].uid
        report['keyboard_selection'] = True
        w.browser.setCurrentItem(w.browser.sensor_item)
        assert not w.commands['insert_element'].isEnabled() and not w.commands['delete'].isEnabled()
        before = w.p.to_dict();QTest.keyClick(w.lens_view, Qt.Key_Delete)
        assert w.p.to_dict() == before
        w.table.setCurrentCell(0, 0);app.processEvents()
        w.browser.setCurrentItem(w.browser.sensor_item)
        QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=w.table.visualItemRect(w.table.item(0, 0)).center())
        app.processEvents()
        assert not w.sensor_selected and w.commands['delete'].isEnabled()
        report['same_row_selection'] = True
        w.lens_view.choose(1)
        report['sensor_command_availability'] = True
        p = w.p.clone();p.sensor_distance += 1;w.commit(p);w.undo()
        assert w.p.sensor_distance == p.sensor_distance - 1
        w.redo();assert w.p.sensor_distance == p.sensor_distance
        w.undo()
        report['undo_redo'] = True
        p = w.p.clone();uid = p.surfaces[1].uid
        # The automatic refresh after the edits above would replace the result being checked.
        w.analysis_timer.stop();w.analyze();w.render_next()
        deadline = time.monotonic()+20
        while (w.analysis_result is None or w.last_image is None or 'analysis' in w.jobs.active) and time.monotonic() < deadline:
            app.processEvents();time.sleep(.002)
        assert w.analysis_result is not None and w.last_image is not None
        # The automatic analysis scheduled at startup retries until the preview is idle; let it settle.
        settle = time.monotonic()+3
        while time.monotonic() < settle or 'analysis' in w.jobs.active:
            app.processEvents();time.sleep(.005)
            if time.monotonic() > settle+20:break
        result = w.analysis_result
        for name in w.workspaces.names():
            w.switch_workspace(name);app.processEvents()
            assert w.p.to_dict() == p.to_dict() and w.p.surfaces[w.lens_view.index].uid == uid
            assert w.analysis_result is result
        report['workspaces_preserve_selection_and_results'] = True
        # An area closed in a workspace returns with Reset workspace.
        w.switch_workspace('Layout');app.processEvents()
        manager = w.workspaces
        outliner = manager.find_area('outliner')
        manager.close_area(outliner);app.processEvents()
        assert manager.find_area('outliner') is None
        w.reset_layout();app.processEvents()
        assert manager.find_area('outliner') and w.browser.isVisible()
        report['area_recovery'] = True
        w.commands.search();app.processEvents()
        search = w.findChild(QLineEdit, 'command_search')
        assert search and search.isVisible()
        QTest.keyClicks(search, 'Reset workspace');QTest.keyClick(search, Qt.Key_Return)
        app.processEvents()
        report['command_search'] = True
        assert all(not action.icon().isNull() for action in w.commands.actions.values())
        report['bundled_icons'] = True
        w.grab().save(str(directory / 'desktop.png'))
        p = w.p.clone();p.sensor_distance += .1;w.commit(p)
        assert not w.commands['save_image'].isEnabled() and w.analysis_result is None
        assert w.analysis_hub.state('analysis')[0]=='updating'
        report['stale_export_protection'] = True
        from ..model import example
        w.commit(example('Counterrotating anamorphic study'));w.render_next()
        deadline=time.monotonic()+20
        while w.last_image is None and time.monotonic()<deadline:app.processEvents();time.sleep(.002)
        assert w.last_image is not None and w.current_preview_report['estimate']
        report['counterrotating_fast_preview']=True
        name=next(iter(w.motion_sliders));slider=w.motion_sliders[name];history=len(w.undo_stack)
        slider.sliderPressed.emit();slider.setValue(350);slider.setValue(600);slider.sliderReleased.emit()
        assert len(w.undo_stack)==history+1 and w.p.motion['controls'][name]['value']==.6
        report['live_mechanism_one_undo']=True
        w.render_next();deadline=time.monotonic()+20
        while w.image_revision!=w.revision and time.monotonic()<deadline:app.processEvents();time.sleep(.002)
        assert w.image_revision==w.revision and w.commands['save_image'].isEnabled()
        w.properties.show_tab('lens');w.layout_mode.setCurrentText('3D');app.processEvents();w.grab().save(str(directory/'advanced-3d.png'))
        w.layout_mode.setCurrentText('YZ');w.switch_workspace('Layout');app.processEvents();w.grab().save(str(directory/'advanced-2d.png'))
        assert w.p.barrel.get('visible',True);report['barrel_and_pose_views']=True
        w.lens_view.choose(len(w.p.surfaces)-1);history=len(w.undo_stack);w.construct('palette_drop',{'kind':'element','slot':len(w.p.surfaces),'pose':{'z':w.p.positions()[-1]+8,'transverse':0.}});w.render_next()
        deadline=time.monotonic()+20
        while w.last_image is None and time.monotonic()<deadline:app.processEvents();time.sleep(.002)
        assert w.last_image is not None and w.image_revision==w.revision and len(w.undo_stack)==history+1
        report['rear_insertion_preview_recovery']=True
        report['passed'] = True
        (directory / 'ui-selftest.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        return report
    except Exception:
        import traceback
        (directory / 'error.txt').write_text(traceback.format_exc(), encoding='utf8')
        raise
    finally:
        w.dirty = False;start=time.monotonic();w.close()
        while w.isVisible() and time.monotonic()-start<30:app.processEvents();time.sleep(.001)
        assert not w.isVisible() and w.jobs.drained() and not w.jobs.pending,'UI probe did not shut down cleanly'
        if report.get('passed'):
            report['shutdown_ms']=(time.monotonic()-start)*1000
            (directory/'ui-selftest.json').write_text(json.dumps(report,indent=2),encoding='utf8')
