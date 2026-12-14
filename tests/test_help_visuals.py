"""Offline Help visuals must survive context routing, resizing and guide links."""
import pytest
from PySide6.QtCore import QPoint, QUrl, Qt
from PySide6.QtGui import QImage, QPixmap, QTextDocument
from PySide6.QtWidgets import QApplication, QDialog, QDoubleSpinBox, QFormLayout


@pytest.fixture
def help_app():
    return QApplication.instance() or QApplication([])


def test_every_core_help_topic_has_a_readable_bundled_illustration(help_app):
    from studio.help_topics import TOPICS
    from studio.ui.help_content import VISUAL_ROOT

    for topic in TOPICS.values():
        assert topic.visuals, topic.title
        for visual in topic.visuals:
            assert visual.caption
            assert not QImage(str(VISUAL_ROOT / visual.image)).isNull(), visual.image


def test_diagram_labels_stay_inside_the_delivered_canvas(help_app):
    from xml.etree import ElementTree
    from PySide6.QtGui import QFont, QFontMetricsF
    from studio.ui.help_content import VISUAL_ROOT
    from studio.ui.theme import apply_theme

    # The app registers its real Windows fonts for offscreen Qt as well. Without
    # that step this plugin reports dummy glyph widths instead of Segoe UI.
    apply_theme(help_app)

    for source in VISUAL_ROOT.glob('*.svg'):
        for label in ElementTree.parse(source).iter('{http://www.w3.org/2000/svg}text'):
            font = QFont(label.attrib['font-family'])
            font.setPixelSize(int(label.attrib['font-size']))
            width = QFontMetricsF(font).horizontalAdvance(label.text or '')
            x = float(label.attrib['x'])
            anchor = label.attrib.get('text-anchor', 'start')
            left = x - (width if anchor == 'end' else width / 2 if anchor == 'middle' else 0)
            assert left >= 12 and left + width <= 708, (source.name, label.text)


def test_context_help_retains_illustrations_and_selects_the_exact_topic(help_app):
    from studio.help_topics import TOPICS
    from studio.ui.help import HelpDialog, attach_help

    parent = QDialog()
    form = QFormLayout(parent)
    field = QDoubleSpinBox()
    form.addRow('Clear aperture', field)
    attach_help(parent)
    key = field.property('help_topic')
    assert TOPICS[key].visuals == TOPICS['aperture'].visuals
    dialog = HelpDialog(parent)
    dialog.show_topic(key)
    assert dialog.keys[dialog.list.currentRow()] == key
    assert '<img' in dialog.body.toHtml()
    assert TOPICS[key].visuals[0].caption in dialog.body.toPlainText()
    dialog.close()
    parent.close()


def image_formats(document):
    result = []
    block = document.begin()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            if fragment.isValid() and fragment.charFormat().isImageFormat():
                result.append(fragment.charFormat().toImageFormat())
            iterator += 1
        block = block.next()
    return result


def test_help_images_fit_a_resized_viewport_without_distortion(help_app, tmp_path):
    from studio.ui.help_content import HelpBrowser

    image = QImage(1400, 700, QImage.Format_RGB32)
    image.fill(0x102030)
    path = tmp_path / 'wide.png'
    assert image.save(str(path))
    browser = HelpBrowser()
    browser.setHtml(f'<p><img src="{QUrl.fromLocalFile(str(path)).toString()}"></p>')
    browser.resize(420, 320)
    browser.show()
    help_app.processEvents()
    browser.fit_images()
    fmt = image_formats(browser.document())[0]
    assert 0 < fmt.width() <= browser.viewport().width()
    assert fmt.width() / fmt.height() == pytest.approx(2)
    browser.resize(780, 480)
    help_app.processEvents()
    browser.fit_images()
    larger = image_formats(browser.document())[0]
    assert fmt.width() < larger.width() <= 1400
    assert larger.width() / larger.height() == pytest.approx(2)
    assert browser.horizontalScrollBar().maximum() == 0
    browser.close()


def test_local_guide_links_render_markdown_and_resolve_nested_images(help_app, tmp_path):
    from studio.ui.help_content import HelpBrowser

    nested = tmp_path / 'chapters'
    nested.mkdir()
    image = QImage(80, 40, QImage.Format_RGB32)
    image.fill(0x102030)
    assert image.save(str(nested / 'diagram.png'))
    home = tmp_path / 'guide.md'
    chapter = nested / 'chapter.md'
    home.write_text('# Guide\n\n[Chapter](chapters/chapter.md)', encoding='utf8')
    chapter.write_text('# Optical chapter\n\n![Diagram](diagram.png)', encoding='utf8')
    browser = HelpBrowser()
    browser.show_markdown(home)
    browser.open_link(QUrl('chapters/chapter.md'))
    assert browser.current_document == chapter
    assert '# Optical chapter' not in browser.toPlainText()
    assert 'Optical chapter' in browser.toPlainText()
    fmt = image_formats(browser.document())[0]
    loaded = browser.document().resource(QTextDocument.ImageResource, QUrl(fmt.name()))
    assert isinstance(loaded, (QImage, QPixmap)) and not loaded.isNull()
    browser.go_back()
    assert browser.current_document == home
    browser.close()


def test_clicking_a_fitted_help_image_opens_its_full_size_view(help_app):
    from PySide6.QtTest import QTest
    from studio.ui.help import HelpDialog

    parent = QDialog()
    dialog = HelpDialog(parent)
    dialog.show_topic('navigation')
    dialog.show()
    help_app.processEvents()
    dialog.body.fit_images()
    help_app.processEvents()
    point = next((QPoint(dialog.body.viewport().width() // 2, y)
                  for y in range(5, dialog.body.viewport().height(), 10)
                  if dialog.body.anchorAt(QPoint(dialog.body.viewport().width() // 2, y)).endswith('navigation.png')), None)
    assert point is not None, 'The fitted illustration must retain its clickable link.'
    QTest.mouseClick(dialog.body.viewport(), Qt.LeftButton, pos=point)
    help_app.processEvents()
    expanded = [child for child in dialog.body.findChildren(QDialog)
                if child.isVisible() and child.windowTitle().startswith('Illustration')]
    assert len(expanded) == 1
    expanded[0].close()
    dialog.close()
    parent.close()
