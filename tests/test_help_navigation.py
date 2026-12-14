"""Help must find visible messages and guide content without overwhelming its reader."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtCore import Qt, QUrl


@pytest.fixture
def help_window():
    from studio.ui.help import HelpDialog

    app = QApplication.instance() or QApplication([])
    parent = QDialog()
    dialog = HelpDialog(parent)
    yield dialog
    dialog.close()
    parent.close()
    app.processEvents()


def test_search_finds_words_inside_the_delivered_user_guide(help_window, tmp_path, monkeypatch):
    from studio.ui import preferences

    (tmp_path / 'user-guide.md').write_text('# Guide\n\nTelecentric checklist for a first lens.', encoding='utf8')
    monkeypatch.setattr(preferences, 'guide_folder', lambda: tmp_path)
    # A newly opened Help window indexes the same delivered document it displays.
    from studio.ui.help import HelpDialog
    dialog = HelpDialog(help_window)
    try:
        dialog.search.setText('telecentric checklist')
        assert dialog.current == 'doc:user-guide.md'
        assert 'Telecentric checklist' in dialog.body.toPlainText()
    finally:
        dialog.close()


def test_quickstart_is_searchable_and_links_back_to_the_user_guide(help_window):
    assert 'doc:quickstart.md' in help_window.keys
    help_window.search.setText('quickstart')
    assert help_window.current == 'doc:quickstart.md'
    assert 'Double Gauss study' in help_window.body.toPlainText()
    help_window.body.anchorClicked.emit(QUrl('user-guide.md'))
    assert help_window.body.current_document.name == 'user-guide.md'
    help_window.back.click()
    assert help_window.body.current_document.name == 'quickstart.md'


def test_search_accepts_punctuation_from_a_normal_question(help_window):
    help_window.search.setText('clear aperture?')
    assert 'aperture' in help_window.keys
    assert help_window.current is not None


def test_search_finds_instructions_that_appear_only_in_lesson_steps(help_window):
    from studio.help_topics import Topic

    help_window.topics['step-example'] = Topic(
        'A lesson', 'A short overview.', steps=('Choose the blue-lantern control.',))
    help_window.search.setText('blue-lantern')
    assert help_window.current == 'step-example'
    assert 'Choose the blue-lantern control.' in help_window.body.toPlainText()


def test_large_result_sets_are_bounded_and_tell_the_reader_how_to_narrow_them(help_window):
    from studio.help_topics import Topic

    for number in range(150):
        help_window.topics[f'test-{number}'] = Topic(f'Unique scenario {number}', 'A guide to this scenario.')
    help_window.search.setText('unique scenario')
    assert sum(key is not None for key in help_window.keys) < 150
    assert '150' in help_window.result_note.text()
    assert 'narrow' in help_window.result_note.text().lower()


def test_exact_error_opens_recovery_steps_and_back_returns_to_the_guide(help_window):
    help_window.show_topic('welcome')
    help_window.show_topic('messages')
    help_window.search.setText('The referenced surface was removed.')
    assert help_window.current.startswith('message:')
    text = help_window.body.toPlainText()
    assert 'The referenced surface was removed.' in text
    assert 'What it means' in text
    assert 'What to do' in text
    assert 'Allowed changes' in text
    help_window.show_topic('welcome')
    help_window.go_back()
    assert help_window.current.startswith('message:')
    assert help_window.keys[help_window.list.currentRow()] == help_window.current


def test_category_browsing_keeps_message_pages_reachable_without_dumping_them_into_contents(help_window):
    from studio.help_messages import MESSAGES

    assert len(MESSAGES) > 50
    assert not any(key and key.startswith('message:') for key in help_window.keys)
    help_window.show_topic('messages')
    assert 'help:message-category:' in help_window.body.toHtml()
    category_key = next(key for key in help_window.topics if key.startswith('message-category:'))
    help_window.show_topic(category_key)
    assert 'help:message:' in help_window.body.toHtml()


def test_unknown_message_help_explains_that_no_exact_explanation_is_available(help_window):
    from studio.ui.help import show_message_help

    dialog = show_message_help(help_window, 'Imaginary flux capacitor suddenly vanished 7291')
    try:
        assert not (dialog.current or '').startswith('message:')
        assert 'exact' in dialog.result_note.text().lower()
        assert 'Activity' in dialog.body.toPlainText()
    finally:
        dialog.close()


def test_first_help_opened_from_a_modal_editor_is_parented_above_that_editor(help_window):
    from studio.ui.help import show_help

    main = help_window.parentWidget()
    main.commands = SimpleNamespace(actions={})
    editor = QDialog(main)
    editor.setWindowModality(Qt.ApplicationModal)
    editor.show()
    QApplication.processEvents()
    dialog = show_help(editor, 'messages')
    try:
        assert dialog.parentWidget() is editor
        assert dialog.isVisible()
    finally:
        dialog.close()
        editor.close()


def test_message_helper_accepts_a_copied_activity_line_with_timestamp_and_prefix(help_window):
    from studio.ui.help import show_message_help

    dialog = show_message_help(help_window, '14:03:22 · Error: The referenced surface was removed. (3x)')
    try:
        assert dialog.current.startswith('message:')
        assert 'Allowed changes' in dialog.body.toPlainText()
        assert dialog.keys[dialog.list.currentRow()] == dialog.current
    finally:
        dialog.close()


def test_reopening_the_user_guide_does_not_trap_back_in_duplicate_documents(help_window):
    help_window.show_topic('doc:user-guide.md')
    help_window.show_topic('messages')
    help_window.show_topic('doc:user-guide.md')
    help_window.go_back()
    assert help_window.current == 'messages'
    assert 'Messages and troubleshooting' in help_window.body.toPlainText()


def test_nested_markdown_links_enable_back_and_return_to_the_opened_guide(help_window, tmp_path, monkeypatch):
    from studio.ui import preferences

    home = tmp_path / 'user-guide.md'
    chapter = tmp_path / 'chapter.md'
    home.write_text('# User guide\n\n[Chapter](chapter.md)', encoding='utf8')
    chapter.write_text('# A deeper chapter', encoding='utf8')
    monkeypatch.setattr(preferences, 'guide_folder', lambda: tmp_path)
    help_window.show_topic('doc:user-guide.md')
    assert not help_window.back.isEnabled()
    help_window.body.anchorClicked.emit(QUrl('chapter.md'))
    assert help_window.body.current_document == chapter
    assert help_window.back.isEnabled()
    help_window.back.click()
    assert help_window.body.current_document == home
    assert help_window.current == 'doc:user-guide.md'
    assert not help_window.back.isEnabled()


def test_help_opened_from_a_modal_editor_stays_open_after_the_editor_closes():
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from PySide6.QtWidgets import QMainWindow
    from shiboken6 import isValid
    from studio.ui.dialogs import delete_dialog
    from studio.ui.help import show_help

    app = QApplication.instance() or QApplication([])
    host = QMainWindow()
    host.commands = None
    host.show()
    editor = QDialog(host)
    opened = {}

    def read_help():
        opened['help'] = show_help(editor, 'welcome')
        QTimer.singleShot(0, editor.accept)

    QTimer.singleShot(0, read_help)
    try:
        editor.exec()
    finally:
        delete_dialog(editor)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    try:
        assert isValid(opened['help']) and opened['help'].isVisible()
        assert opened['help'].parentWidget() is host
    finally:
        if isValid(opened['help']):
            opened['help'].close()
        host.close()


def test_unmatched_message_leaves_first_related_result_clickable():
    from studio.ui.help import show_message_help

    app = QApplication.instance() or QApplication([])
    parent = QDialog()
    dialog = show_message_help(parent, 'render failed')
    try:
        assert dialog.current is None
        assert dialog.list.currentRow() == -1
        first = next(row for row in range(dialog.list.count()) if dialog.list.item(row).flags() & Qt.ItemIsSelectable)
        dialog.list.setCurrentRow(first)
        assert dialog.current is not None
    finally:
        dialog.close()
        parent.close()
        app.processEvents()
