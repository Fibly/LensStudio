"""Workspace switching reuses empty frames with current state and bounded lifetime."""
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from test_area_manager import A, H, manager, stub_registry  # noqa: F401
from studio.ui.areas import tree
from studio.ui.areas.view import AreaWidget


def test_returning_to_a_workspace_reuses_frames_and_the_existing_editor():
    with manager(H(A('analysis', {'type': 'spots'}), A('layout'))) as m:
        name=m.current
        frames=dict(m.view.areas)
        bundles={uid:frame.bundle for uid,frame in frames.items()}
        m.add('empty','Other')
        assert all(frame.bundle is None for frame in frames.values())
        assert all(bundle.body.parentWidget() is not frames[uid].content for uid,bundle in bundles.items())
        m.switch(name)
        assert all(m.view.areas[uid] is frame for uid,frame in frames.items())
        assert all(m.view.areas[uid].bundle is bundle for uid,bundle in bundles.items())


def test_reused_frames_bind_the_current_tree_state_and_tabs():
    with manager(H(A('analysis', {'type': 'spots'}), A('layout'))) as m:
        original=m.workspace();name=m.current;uid=original.tree.children[0].uid
        frame=m.view.areas[uid]
        m.add('empty','Other')
        replacement=tree.from_dict(original.tree.to_dict(),{'analysis','layout','table'})
        changed=tree.leaves(replacement)[0]
        changed.state={'type':'mtf','selection':7}
        changed.tabs=[('analysis',changed.state.copy()),('table',{})]
        original.tree=replacement
        m.switch(name)
        assert m.view.areas[uid] is frame
        assert frame.leaf is changed and frame.bundle.payload['type']=='mtf'
        assert frame.bundle.payload['selection']==7
        assert frame.tab_row.count()==2 and frame.tab_row.itemAt(0).widget().isChecked()


def test_repeated_workspace_creation_does_not_accumulate_empty_frames():
    with manager(A('analysis')) as m:
        for _ in range(80):
            m.add('empty','Temporary')
            m.delete('Temporary')
            QApplication.instance().processEvents()
            QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        assert len(m.view.findChildren(AreaWidget))<=65


def test_interface_scale_changes_rebuild_the_fixed_frame_dimensions(monkeypatch):
    from studio.ui import theme

    monkeypatch.setattr(theme, 'UI_SCALE', 1.)
    with manager(A('analysis')) as m:
        name = m.current
        uid, frame = next(iter(m.view.areas.items()))
        m.add('empty', 'Other')
        monkeypatch.setattr(theme, 'UI_SCALE', 1.5)
        m.switch(name)
        assert m.view.areas[uid] is not frame
        assert m.view.areas[uid].header.height() == theme.size('area.header.height')
