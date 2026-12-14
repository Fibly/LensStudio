import json
from PySide6.QtCore import Qt,QMimeData,QSize,Signal,QObject,QEvent
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (QListWidget,QListWidgetItem,QDialog,QVBoxLayout,QHBoxLayout,QWidget,QLineEdit,
    QKeySequenceEdit,QPushButton,QLabel,QDoubleSpinBox,QStyledItemDelegate)
from .icons import icon
from .dialogs import delete_dialog


class _ShapeDelegate(QStyledItemDelegate):
    """Keep the name in the model for assistive technology and keyboard search."""
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if self.parent().compact:
            option.text = ''
            option.decorationAlignment = Qt.AlignCenter


class ShapePalette(QListWidget):
    inserted=Signal(str)
    def __init__(self):
        super().__init__();self.setDragEnabled(True)
        self.setAccessibleName('Shape palette')
        # Enter or double-click inserts after the selection, for keyboard use.
        # A slim column at the left edge of the layout canvas.
        self.compact = False
        self.setItemDelegate(_ShapeDelegate(self))
        self.itemActivated.connect(lambda item:self.inserted.emit(item.data(Qt.UserRole)));self.setViewMode(QListWidget.IconMode);self.setFlow(QListWidget.TopToBottom)
        self.setWrapping(False);self.setMovement(QListWidget.Static)
        self.setObjectName('tool_strip')
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setToolTip('Drag a shape onto the optical layout, or press Enter to insert it after the selection.')
        for kind,label in [('element','Element'),('sphere','Sphere'),('plane','Plane'),('asphere','Asphere'),('cylinder','Cylinder'),('stop','Stop')]:
            item=QListWidgetItem(icon('stop' if kind=='stop' else 'element' if kind=='element' else 'shape_'+kind),label);item.setData(Qt.UserRole,kind)
            item.setToolTip(label + ' · Drag into the layout or double-click to insert')
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.addItem(item)
        self.fit_tools()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_tools()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.StyleChange, QEvent.FontChange):
            self.fit_tools()

    def fit_tools(self):
        from .theme import scaled
        if not self.count():
            return
        fm = self.fontMetrics()
        room = max(0, self.height() - scaled(10))
        labelled = max(scaled(42), fm.height() + scaled(25))
        self.compact = room < self.count() * labelled
        if self.compact:
            width = scaled(34)
            height = max(scaled(26), min(scaled(36), room // self.count()))
        else:
            width = max(scaled(60), max(fm.horizontalAdvance(self.item(i).text()) for i in range(self.count())) + scaled(10))
            height = labelled
        gutter = self.verticalScrollBar().sizeHint().width() if room < height * self.count() else 0
        self.setFixedWidth(width + scaled(8) + 1 + gutter)
        grid = QSize(width, height)
        if grid != self.gridSize():
            self.setIconSize(QSize(scaled(18), scaled(18)))
            self.setGridSize(grid)
            for i in range(self.count()):
                self.item(i).setSizeHint(grid)

    def startDrag(self,actions):
        item=self.currentItem()
        if item:
            drag=QDrag(self);mime=QMimeData();mime.setData('application/x-lensstudio-prototype',json.dumps({'kind':item.data(Qt.UserRole)}).encode());drag.setMimeData(mime);drag.exec(Qt.CopyAction)


class _CancelRecording(QObject):
    """Escape in a shortcut field cancels the recording and keeps the previous shortcut."""
    def __init__(self,field):
        super().__init__(field);self.field=field;self.previous=field.keySequence()
        for target in (field,*field.findChildren(QLineEdit)):target.installEventFilter(self)
    def eventFilter(self,obj,event):
        if event.type()==QEvent.FocusIn:self.previous=self.field.keySequence()
        elif event.type()==QEvent.KeyPress and event.key()==Qt.Key_Escape:
            self.field.setKeySequence(self.previous);self.field.clearFocus();return True
        return False


class KeymapEditor(QWidget):
    """Editor shortcuts and snapping, applied with Save; used in Preferences > Editing."""
    def __init__(self,view,window):
        super().__init__();self.view=view;self.window=window
        from ..keymap import DEFAULTS
        from .kit import Section,details
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        keys=Section('Layout editor keys');self.fields={}
        for action,key in view.keymap.bindings.items():
            field=QKeySequenceEdit(key);_CancelRecording(field);self.fields[action]=field;keys.row(action.replace('_',' ').capitalize(),field)
        layout.addWidget(keys)
        snapping=Section('Snapping')
        self.grid=QDoubleSpinBox();self.grid.setRange(.0001,1000);self.grid.setDecimals(4);self.grid.setValue(view.keymap.snap_mm);self.grid.setSuffix(' mm');snapping.row('Grid',self.grid)
        self.angles=QDoubleSpinBox();self.angles.setRange(.001,180);self.angles.setDecimals(3);self.angles.setValue(view.keymap.snap_degrees);self.angles.setSuffix('°');snapping.row('Rotation snap',self.angles)
        snapping.add(details('During transforms: X, Y and Z constrain, numbers set the value, the wheel adjusts. Shift gives fine control, Ctrl snaps, Ctrl+Shift uses tenth steps. Enter or click confirms, Escape or right-click cancels.'))
        layout.addWidget(snapping)
        row=QHBoxLayout();reset=QPushButton('Reset to defaults');row.addWidget(reset);row.addStretch(1);save=QPushButton('Save');save.setObjectName('primary');row.addWidget(save);layout.addLayout(row)
        self.message=QLabel();self.message.setObjectName('error');self.message.setWordWrap(True);self.message.hide();layout.addWidget(self.message);layout.addStretch(1)
        def defaults():
            for action,field in self.fields.items():field.setKeySequence(DEFAULTS[action])
            self.grid.setValue(1.);self.angles.setValue(5.)
        reset.clicked.connect(defaults);save.clicked.connect(self.save)
    def save(self):
        view=self.view
        try:
            view.keymap.update({action:field.keySequence().toString() for action,field in self.fields.items()});view.keymap.snap_mm=self.grid.value();view.keymap.snap_degrees=self.angles.value();view.keymap.save()
            if hasattr(self.window,'editor_guide'):self.window.editor_guide.setText(view.shortcut_guide())
            self.message.hide();self.window.statusBar().showMessage('Editor shortcuts saved.',4000);return True
        except (ValueError,OSError) as exc:
            from .messages import describe_error
            self.message.setText(describe_error(exc));self.message.show();return False


def edit_keymap(view,parent):
    """Editor shortcuts and snapping open in Preferences > Editing."""
    if hasattr(parent,'open_global'):return parent.open_global('preferences','editing')
    dialog=QDialog(parent);dialog.setWindowTitle('Editor shortcuts and snapping');layout=QVBoxLayout(dialog);editor=KeymapEditor(view,parent);layout.addWidget(editor)
    try:dialog.exec()
    finally:delete_dialog(dialog)
