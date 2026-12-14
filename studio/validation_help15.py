"""Bounded native Help-menu validation, runnable from source or a frozen candidate."""
import hashlib
import json
from pathlib import Path
import time

from PySide6.QtCore import QEventLoop, QUrl
from PySide6.QtGui import QImage, QPixmap, QTextDocument


def run(window, app, directory):
    from .help_topics import CORE_TOPICS, TOPICS
    from .startup import build_identity
    from .ui.help_content import HelpBrowser, VISUAL_ROOT
    from .ui.preferences import guide_folder

    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    report = {'build': build_identity(), 'scope': 'Native offline Help/menu/guide rendering; optical performance and GPU presentation are not tested here.', 'topics': [], 'checks': {}, 'passed': False}

    def until(predicate, seconds=30):
        deadline = time.monotonic() + seconds
        while not predicate():
            app.processEvents(QEventLoop.AllEvents, 10)
            if time.monotonic() > deadline:
                raise RuntimeError('Help validation timeout')
            time.sleep(.002)
        app.processEvents()

    def images(browser):
        result = []
        browser.fit_images()
        app.processEvents()
        block = browser.document().begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if fragment.isValid() and fragment.charFormat().isImageFormat():
                    fmt = fragment.charFormat().toImageFormat()
                    image = browser.document().resource(QTextDocument.ImageResource, QUrl(fmt.name()))
                    assert isinstance(image, (QImage, QPixmap)) and not image.isNull(), fmt.name()
                    assert 0 < fmt.width() <= browser.viewport().width(), fmt.name()
                    assert abs(fmt.width() / fmt.height() - image.width() / image.height()) < 1e-6
                    result.append({'source': fmt.name(), 'display_width': fmt.width(), 'viewport_width': browser.viewport().width()})
                iterator += 1
            block = block.next()
        assert browser.horizontalScrollBar().maximum() == 0
        return result

    try:
        window.render_timer.stop()
        window.auto_timer.stop()
        window.draft_timer.stop()
        window.jobs.cancel()
        until(window.jobs.drained)
        menu = next(action.menu() for action in window.menuBar().actions() if action.text().replace('&', '') == 'Help')
        report['menu_entries'] = [action.text() for action in menu.actions() if not action.isSeparator()]
        assert report['menu_entries'] == ['Learn Lens Studio', 'Getting started', 'Search help…', 'Messages and troubleshooting', 'Keyboard shortcuts', "What's new", 'Troubleshooting tools', 'About Lens Studio']
        report['checks']['menu_entries'] = True
        original = window.p.to_dict()
        window.commands['help'].trigger()
        dialog = window.help_dialog
        until(dialog.isVisible)
        images(dialog.body)
        assert dialog.grab().save(str(out / 'help-home.png'))
        for key in CORE_TOPICS:
            dialog.show_topic(key)
            app.processEvents()
            assert dialog.keys[dialog.list.currentRow()] == key
            actual = images(dialog.body)
            assert len(actual) == len(TOPICS[key].visuals) and actual
            report['topics'].append({'key': key, 'images': actual})
            if key in ('welcome', 'navigation', 'z_lock', 'bokeh_scene', 'fake_glass', 'precision', 'flare', 'jitter', 'jitter_constraints', 'desqueeze', 'wave'):
                assert dialog.grab().save(str(out / ('help-' + key + '.png')))
        dialog.resize(700, 500)
        app.processEvents()
        images(dialog.body)
        report['checks']['narrow_window'] = True
        dialog.search.setText('lensstudio-unmatched-7b1d4f83')
        assert dialog.current is None and not any(dialog.keys)
        assert dialog.result_note.text() and 'help:messages' in dialog.body.toHtml()
        dialog.show_topic('welcome')
        dialog.body.open_link(QUrl('help:navigation'))
        assert dialog.keys[dialog.list.currentRow()] == 'navigation'
        report['checks']['search_and_related_topics'] = True
        from .help_messages import MESSAGES
        from .ui.help import show_message_help
        window.commands['message_help'].trigger()
        assert dialog.current == 'messages'
        report['message_catalog_entries'] = len(MESSAGES)
        report['message_catalog_sha256'] = hashlib.sha256((Path(__file__).parent / 'assets/help/messages.json').read_bytes()).hexdigest()
        assert MESSAGES
        message = 'The referenced surface was removed.'
        dialog = show_message_help(window, message)
        assert message in dialog.body.toPlainText()
        assert 'Allowed changes' in dialog.body.toPlainText()
        assert 'Refresh list' in dialog.body.toPlainText()
        dialog.resize(1080, 760)
        app.processEvents()
        assert dialog.grab().save(str(out / 'message-missing-surface.png'))
        dialog.resize(700, 500)
        app.processEvents()
        assert dialog.body.horizontalScrollBar().maximum() == 0
        assert dialog.grab().save(str(out / 'message-narrow.png'))
        report['checks']['message_search_and_recovery'] = True
        window.commands['learning_path'].trigger()
        assert dialog.current == 'learning_path'
        images(dialog.body)
        report['checks']['learning_path'] = True
        first = VISUAL_ROOT / TOPICS['navigation'].visuals[0].image
        dialog.body.open_link(QUrl.fromLocalFile(str(first)))
        expanded = next(child for child in dialog.body.children() if hasattr(child, 'windowTitle') and child.windowTitle().startswith('Illustration'))
        assert expanded.isVisible()
        expanded.close()
        report['checks']['full_size_illustration'] = True
        dialog.close()
        window.commands['workflow_guide'].trigger()
        guide = window.guide_dialog
        browser = guide.findChild(HelpBrowser)
        app.processEvents()
        assert images(browser)
        browser.open_link(QUrl('responsive-designer.md'))
        assert browser.current_document == (guide_folder() / 'responsive-designer.md').resolve()
        assert not browser.toPlainText().startswith('#')
        browser.go_back()
        assert browser.current_document == (guide_folder() / 'user-guide.md').resolve()
        images(browser)
        assert guide.grab().save(str(out / 'workflow-guide.png'))
        guide.close()
        assert window.p.to_dict() == original
        report['checks']['linked_markdown_and_back'] = True
        report['checks']['document_unchanged'] = True
        report['visual_checksums'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in VISUAL_ROOT.glob('*.png')}
        report['passed'] = True
    except Exception:
        import traceback
        report['error'] = traceback.format_exc()
        raise
    finally:
        (out / 'help.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        window.dirty = False
        window.close()
        until(lambda: not window.isVisible())
