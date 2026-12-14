"""Reusable desktop panels and precise, validated engineering cell editors."""
import math
import shiboken6
import re
from decimal import Decimal,ROUND_HALF_EVEN
from dataclasses import dataclass
from PySide6.QtCore import Qt, QLocale, QEvent, QObject, Signal
from PySide6.QtGui import QCursor, QValidator
from PySide6.QtWidgets import (QToolTip, QSizePolicy, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QToolButton,
    QLineEdit, QComboBox, QStyledItemDelegate, QAbstractItemView, QHeaderView,
    QDoubleSpinBox, QAbstractSpinBox, QAbstractSlider, QScrollBar, QAbstractScrollArea,
    QApplication, QDialog, QDialogButtonBox, QDockWidget)

_NUMBER = re.compile(r'[+-]?(\d+\.?\d*|\.\d*)?([eE][+-]?\d*)?')


def normalize_number(text):
    """One decimal comma becomes a point; group separators are never accepted."""
    text = text.strip()
    if text.count(',') == 1 and '.' not in text:
        text = text.replace(',', '.')
    return text


_GUARDED = (QEvent.Wheel, QEvent.KeyPress)


class InputGuard(QObject):
    """Application-wide input policy.

    * The wheel never edits a spin box, combo box or slider that does not have
      keyboard focus; the enclosing scroll area scrolls instead.
    * Enter in a field of a tool window without a dialog button box applies the
      field and does not press an unrelated default button.
    """
    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in _GUARDED:
            return False
        if kind == QEvent.Wheel and isinstance(obj, (QAbstractSpinBox, QComboBox, QAbstractSlider)) and not isinstance(obj, QScrollBar):
            if not obj.hasFocus():
                area = obj.parentWidget()
                while area is not None and not isinstance(area, QAbstractScrollArea):
                    area = area.parentWidget()
                if area is not None:
                    QApplication.sendEvent(area.verticalScrollBar(), event)
                return True
        elif kind == QEvent.KeyPress and isinstance(obj, QDialog) and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            focus = QApplication.focusWidget()
            if isinstance(focus, (QAbstractSpinBox, QLineEdit)) and obj.isAncestorOf(focus) and obj.findChild(QDialogButtonBox) is None:
                return True
        return False


def install_input_guard(app):
    if getattr(app, '_lens_input_guard', None) is None:
        guard = InputGuard(app)
        app.installEventFilter(guard)
        app._lens_input_guard = guard
    return app._lens_input_guard


@dataclass(frozen=True)
class CellSpec:
    kind: str = 'text'
    choices: tuple = ()
    minimum: float = -1e300
    maximum: float = 1e300
    allow_empty: bool = False
    allow_infinity: bool = False
    captions: tuple = ()  # (stored value, visible caption) pairs for enum cells


NUMBER = CellSpec('number')
INTEGER = CellSpec('integer', minimum=0, maximum=2147483647)


class NumberValidator(QValidator):
    """Syntax only. Range errors are reported when the value is applied, so an
    out-of-range entry is explained instead of silently discarded."""
    def validate(self, text, pos):
        number = normalize_number(text)
        if number.lower() in ('inf', 'infinity', '-inf', '-infinity'):
            return (QValidator.Acceptable, text, pos)
        if _NUMBER.fullmatch(number) is None:
            return (QValidator.Invalid, text, pos)
        try:
            float(number)
        except ValueError:
            return (QValidator.Intermediate, text, pos)
        return (QValidator.Acceptable, text, pos)


class EngineeringDelegate(QStyledItemDelegate):
    """Display compact values without rounding the underlying edit/export value."""
    def __init__(self, parent, specs):
        super().__init__(parent)
        self.specs = specs

    def spec(self, index):
        return self.specs(index) if callable(self.specs) else self.specs.get(index.column(), CellSpec())

    def createEditor(self, parent, option, index):
        spec = self.spec(index)
        if spec.kind == 'enum':
            editor = QComboBox(parent)
            choices = spec.choices() if callable(spec.choices) else spec.choices
            captions = dict(spec.captions)
            for v in choices:
                editor.addItem(captions.get(str(v), str(v)), str(v))
            if spec.allow_empty and editor.findData('') < 0:
                editor.insertItem(0, '', '')
            return editor
        editor = QLineEdit(parent)
        if spec.kind in ('number', 'integer'):
            editor.setValidator(NumberValidator(editor))
        if spec.kind in ('number', 'integer'):
            editor.setAlignment(Qt.AlignRight)
        return editor

    def setEditorData(self, editor, index):
        data = index.data(Qt.EditRole)
        value = '' if data is None else str(data)
        editor.setProperty('original_value', value)
        if isinstance(editor, QComboBox):
            # Preserve an existing unknown value until the user deliberately changes it.
            if editor.findData(value) < 0:
                editor.addItem(value, value)
            editor.setCurrentIndex(editor.findData(value))
        else:
            editor.setText(value)
            editor.selectAll()

    def setModelData(self, editor, model, index):
        value = str(editor.currentData()) if isinstance(editor, QComboBox) else editor.text().strip()
        spec = self.spec(index)
        if spec.kind in ('number', 'integer') and not isinstance(editor, QComboBox):
            value = normalize_number(value)
        if value == editor.property('original_value'):
            return
        if value == '' and spec.allow_empty:
            model.setData(index, '', Qt.EditRole)
            return
        if spec.kind in ('number', 'integer'):
            try:
                if value.lower() in ('inf', 'infinity'):
                    if spec.allow_infinity:
                        model.setData(index, 'infinity', Qt.EditRole)
                    else:
                        self.rejected(editor, index, 'Enter a finite value')
                    return
                number = float(value)
                if not math.isfinite(number) or not spec.minimum <= number <= spec.maximum:
                    self.rejected(editor,index,f'Enter a finite value from {spec.minimum:g} to {spec.maximum:g}');return
                if spec.kind == 'integer' and number != int(number):
                    self.rejected(editor,index,'Enter a whole number');return
            except ValueError:
                self.rejected(editor,index,'Enter a numerical value');return
        if not model.setData(index, value, Qt.EditRole):
            editor.setToolTip('This value was rejected; review the field and its constraints.')
    def rejected(self,editor,index,reason):
        editor.setToolTip(reason)
        table=self.parent()
        if hasattr(table,'rejected'):table.rejected(f'Row {index.row()+1}, column {index.column()+1}: {reason}')
        elif table is not None and hasattr(table.window(),'statusBar'):table.window().statusBar().showMessage(reason)

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if self.spec(index).captions:
            option.text = dict(self.spec(index).captions).get(option.text, option.text)
        if self.spec(index).kind in ('number', 'integer'):
            option.displayAlignment = Qt.AlignRight | Qt.AlignVCenter
            try:
                value = float(option.text)
                if math.isfinite(value):
                    option.text = format(value, '.9g')
            except ValueError:
                pass


def configure_table(table, specs=None, readonly=False):
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    from .theme import scaled
    table.verticalHeader().setDefaultSectionSize(scaled(28))
    table.horizontalHeader().setDefaultSectionSize(scaled(105))
    table.horizontalHeader().setMinimumSectionSize(scaled(55))
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    if readonly:
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    if specs is not None:
        table.setItemDelegate(EngineeringDelegate(table, specs))
    fit_header_text(table)
    if table.model() is not None:
        table.model().modelReset.connect(lambda: fit_header_text(table))
        table.model().headerDataChanged.connect(lambda *_: fit_header_text(table))


def fit_header_text(table):
    """Widen columns that are narrower than their header text."""
    try:
        header = table.horizontalHeader()
    except RuntimeError:  # the table was deleted before a late model signal
        return
    model = table.model()
    if model is None:
        return
    metrics = header.fontMetrics()
    for column in range(model.columnCount()):
        text = model.headerData(column, Qt.Horizontal, Qt.DisplayRole)
        if text is None or header.sectionResizeMode(column) != QHeaderView.Interactive:
            continue
        needed = metrics.horizontalAdvance(str(text)) + 28
        if header.sectionSize(column) < needed:
            header.resizeSection(column, needed)


# Partial entries: digits, operators, brackets, spaces and the letters of units.
_PARTIAL = re.compile(r'[0-9.,eE+\-*/^()= \t]*(\s*(m|mm|c|cm|u|um|n|nm|i|in|inc|inch|d|de|deg|r|ra|rad))?\s*')


class PrecisionSpin(QDoubleSpinBox):
    scrubStarted = Signal()
    scrubFinished = Signal()
    scrubCancelled = Signal()
    validationChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mixed=False;self._mixed_suffix=None;self._typed=False
        self.setLocale(QLocale.c())
        self._display_decimals=12
        self.setDecimals(323)
        self._scrub=None
        # Display-only fields (exposure, opacity) update the view directly and
        # never start an optical draft.
        self.display_only=False
        # adaptive: arrow and scrub steps follow the value's magnitude (radius, distance).
        self.adaptive=False
        self.default_value=None
        # Mouse presses never focus the field: a drag scrubs in display mode and
        # a click focuses it explicitly on release. Tab still reaches it.
        self.setFocusPolicy(Qt.TabFocus);self.lineEdit().setFocusPolicy(Qt.TabFocus)
        self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.lineEdit().installEventFilter(self)
        self.lineEdit().setCursor(Qt.SizeHorCursor)
        self.setToolTip('Type a value, or drag horizontally to scrub. Shift: 10× finer. Escape: cancel.')
        # Mixed: the selected items differ; typing sets one value for all of them.
        self.lineEdit().textEdited.connect(self._edited)
        self.editingFinished.connect(self._finished)

    def _edited(self, _text):
        self._typed=True
        if self.property('error'):self.set_error(None)

    def _finished(self):
        text=self.lineEdit().text()
        accepted=self._typed and self.validate(text,len(text))[0]==QValidator.Acceptable
        if self.mixed and accepted and self.isEnabled():
            # Typing the value already shown still applies it to every selected item; a different
            # value was already applied by Qt's own change signal.
            unchanged=self.value()==self._mixed_value
            self.set_mixed(False)
            if unchanged:self.valueChanged.emit(self.value())
        self._typed=False
        # A completed entry is its own Undo step; the next edit starts a new one.
        owner=self.interaction_owner()
        session=getattr(owner,'session',None) if owner is not None else None
        if session is not None and hasattr(session,'seal'):session.seal()

    def set_mixed(self, mixed):
        """Show Mixed instead of a value when the selected items differ."""
        mixed=bool(mixed)
        if mixed==self.mixed:return
        self.mixed=mixed;self._mixed_value=self.value()
        if mixed and not self.hasFocus():
            self._mixed_suffix=self.suffix();super().setSuffix('')
        elif not mixed and self._mixed_suffix is not None:
            super().setSuffix(self._mixed_suffix);self._mixed_suffix=None
        self.setProperty('mixed',mixed);self.style().unpolish(self);self.style().polish(self)
        self.lineEdit().setText(self.prefix()+self.textFromValue(self.value())+self.suffix())

    def setSuffix(self, suffix):
        if self.mixed and not self.hasFocus():self._mixed_suffix=suffix;return
        super().setSuffix(suffix)

    def suffix_text(self):
        return self._mixed_suffix if self._mixed_suffix is not None else self.suffix()

    def set_error(self, message):
        """Outline the field and show why the typed entry was not applied; None clears it."""
        previous = self.property('error')
        self.setProperty('error',bool(message));self.style().unpolish(self);self.style().polish(self)
        if message:
            if not previous:
                self._prior_description = self.accessibleDescription()
            self.setAccessibleDescription(message)
        elif previous:
            self.setAccessibleDescription(self._prior_description)
        self.validationChanged.emit(message or '')
        if message and self.property('details_label') is None:
            QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()),message,self)

    def range_message(self):
        unit=self.suffix_text().strip()
        low,high=self.minimum(),self.maximum()
        def show(value):return self.display_text(value)+(' '+unit if unit else '')
        if high>=1e15 and low<=-1e15:return 'Enter a number, an expression such as 2*25.4, or a value with units such as 1 in.'
        if high >= 1e15:
            return f'Enter {show(low)} or more.'
        if low <= -1e15:
            return f'Enter {show(high)} or less.'
        return f'Enter a value from {show(low)} to {show(high)}.'

    def interaction_owner(self):
        """The document window that owns live drafts, also from a floating dock;
        fields in dialogs and tool windows have none."""
        widget=self.parentWidget()
        while widget is not None:
            if hasattr(widget,'begin_interaction'):return widget
            # A popped-out area is a window of the main window; its fields still edit the document.
            if widget.isWindow() and not isinstance(widget,QDockWidget) and widget.objectName()!='area_window':return None
            widget=widget.parentWidget()
        return None

    def focusOutEvent(self, event):
        if self._scrub:self.cancel_scrub()
        if self.property('error'):self.set_error(None)
        super().focusOutEvent(event)
        if self.specialValueText() and self.value()==self.minimum():
            self.lineEdit().setText(self.specialValueText())
        if self.mixed and self._mixed_suffix is None:
            self._mixed_suffix=self.suffix();super().setSuffix('')
        self.lineEdit().setCursor(Qt.SizeHorCursor)
        self.lineEdit().setText(self.prefix() + self.textFromValue(self.value()) + self.suffix())

    def event(self, event):
        if event.type()==QEvent.ToolTip and not self.mixed and not self.property('error'):
            # The tooltip adds the full stored value; the field shows it rounded.
            unit=self.suffix_text().strip()
            full=repr(float(self.value()))+(' '+unit if unit else '')
            tip=self.toolTip()
            QToolTip.showText(event.globalPos(),(tip+'\n' if tip else '')+'Value: '+full,self)
            return True
        if event.type() in (QEvent.WindowDeactivate,QEvent.Hide,QEvent.UngrabMouse,QEvent.UngrabKeyboard) and getattr(self,'_scrub',None):
            self.cancel_scrub()
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return,Qt.Key_Enter) and not self._scrub:
            text=self.lineEdit().text()
            if self.validate(text,len(text))[0]!=QValidator.Acceptable:
                self.set_error(self.range_message());event.accept();return
        if event.key()==Qt.Key_Escape:
            self._typed=False
            if self.property('error'):self.set_error(None)
            if self._scrub and self._scrub['active']:self.cancel_scrub();event.accept();return
            if self.lineEdit().isModified():
                # Escape reverts typed text to the stored value.
                self.lineEdit().setText(self.prefix()+self.textFromValue(self.value())+self.suffix())
                self.lineEdit().setModified(False);self.selectAll();event.accept();return
        super().keyPressEvent(event)

    def step_size(self):
        step=self.singleStep()
        if self.adaptive and self.value():
            # Two significant decades below the value: 0.1 at 10 mm, 10 at 1000 mm.
            step=max(step*1e-3,10**(math.floor(math.log10(abs(self.value())))-2))
        return step

    def stepBy(self, steps):
        # Shift: 10x finer. Qt already applies Ctrl (the step modifier) as 10x coarser.
        step=self.step_size()
        if QApplication.keyboardModifiers()&Qt.ShiftModifier:step*=.1
        value=self.value()+steps*step
        if value==0:value=0.
        self.setValue(min(self.maximum(),max(self.minimum(),value)))
        self.selectAll()

    def contextMenuEvent(self, event):
        menu=self.lineEdit().createStandardContextMenu()
        if self.default_value is not None:
            menu.addSeparator()
            reset=menu.addAction(f'Reset to {self.textFromValue(self.default_value)}{self.suffix()}')
            reset.triggered.connect(lambda:self.setValue(self.default_value))
        menu.exec(event.globalPos())

    def expression_value(self, text):
        """'=2*5', '+=1', '-=0.5' or a value with units such as '12.5mm' or '1 in'."""
        text=normalize_number(text) if ',' in text and '.' not in text else text
        relative=None
        for operator in ('+=','-=','*=','/='):
            if text.startswith(operator):relative,text=operator[0],text[2:];break
        else:
            if text.startswith('='):text=text[1:]
        from ..parameters import expression
        units={'mm':(1,0),'°':(0,1),'deg':(0,1)}.get(self.suffix().strip(),(0,0))
        variables={}
        if units==(1,0):
            from ..parameters import Quantity
            variables={'inch':Quantity(25.4,(1,0)),'in':Quantity(25.4,(1,0))}
        # '12.5 mm' or '1in' becomes 12.5*mm / 1*inch for the unit-aware evaluator.
        text=re.sub(r'(\d|\))\s*(mm|cm|um|nm|inch|in|deg|rad|m)(?![A-Za-z])',lambda m:m.group(1)+'*'+('inch' if m.group(2)=='in' else m.group(2)),text.strip())
        result=expression(text,variables)
        if relative in ('*','/'):
            if result.dimension!=(0,0):raise ValueError('Scale by a plain number')
            return self.value()*result.value if relative=='*' else self.value()/result.value
        if result.dimension not in ((0,0),units):raise ValueError('Units do not match this field')
        return result.value if relative is None else self.value()+(result.value if relative=='+' else -result.value)

    def release_scrub_input(self, g):
        if g.get('cursor'):QApplication.restoreOverrideCursor()
        if g.get('keyboard'):self.lineEdit().releaseKeyboard()

    def cancel_scrub(self):
        g=self._scrub
        if g is None:return
        # Releasing a grab can deliver another focus/grab event synchronously.
        # Detach the gesture first so it cannot commit or cancel twice.
        self._scrub=None;self.release_scrub_input(g)
        if not g['active']:return
        original=g['value']
        owner=self.interaction_owner()
        if owner is not None and not self.display_only and hasattr(owner,'cancel_interaction'):owner.cancel_interaction()
        self.blockSignals(True);self.setValue(original);self.blockSignals(False)
        if self.display_only:self.valueChanged.emit(original)
        self.scrubCancelled.emit()

    def scrub_resolution(self, step, fine):
        """Scrubbed values land on this grid: a tenth of a decimal step (a
        hundredth with Shift), or whole steps such as 1/3 EV."""
        exponent=math.log10(step) if step>0 else 0.
        if abs(exponent-round(exponent))<1e-9:return Decimal(1).scaleb(round(exponent)-(2 if fine else 1))
        return Decimal(repr(float(step)))*(Decimal('0.1') if fine else 1)

    def eventFilter(self, watched, event):
        if event.type()==QEvent.MouseButtonPress and self._scrub and event.button()==Qt.RightButton:
            self.cancel_scrub();return True
        if event.type()==QEvent.MouseButtonPress and event.button() in (Qt.LeftButton,Qt.MiddleButton) and self.isEnabled():
            if self._scrub and self._scrub['active']:return True
            # A press inside a field that is already being edited places the caret.
            if self.hasFocus():
                self._scrub=None;return super().eventFilter(watched,event)
            from ..keymap import MotionAccumulator
            # The press is held back: a drag scrubs in display mode without
            # taking focus, and a click without movement starts editing.
            self._scrub={'start':event.globalPosition().x(),'anchor':event.globalPosition().toPoint(),'travel':0.,'value':self.value(),'motion':MotionAccumulator(),'active':False,'button':event.button()}
            return True
        elif event.type()==QEvent.MouseMove and self._scrub and event.buttons() & (Qt.LeftButton|Qt.MiddleButton):
            g=self._scrub
            if g.get('recentre'):
                # The pointer is held at the press point, so a scrub is not limited by the screen edge.
                step=event.globalPosition().x()-g['anchor'].x()
                if step==0:return True
                g['travel']+=step;delta=g['travel'];QCursor.setPos(g['anchor'])
            else:delta=event.globalPosition().x()-g['start']
            if not g['active'] and abs(delta)<4:return super().eventFilter(watched,event)
            if not g['active']:
                g['active']=True
                owner=self.interaction_owner()
                if owner is not None and not self.display_only:owner.begin_interaction()
                if owner is not None and self.display_only and hasattr(owner,'session'):owner.session.seal()
                self.scrubStarted.emit()
                # The field is not focused while scrubbing; Escape still reaches it.
                self.lineEdit().grabKeyboard();g['keyboard']=True
                if QApplication.platformName() not in ('offscreen','minimal'):
                    QApplication.setOverrideCursor(Qt.BlankCursor);g['cursor']=True
                    g['recentre']=True;g['travel']=delta;QCursor.setPos(g['anchor'])
            fine=bool(event.modifiers()&Qt.ShiftModifier)
            delta=g['motion'].update(delta,fine)
            if event.modifiers()&Qt.ControlModifier:delta*=10
            base=g.setdefault('step',self.step_size() if self.adaptive else self.singleStep())
            if not delta:
                self.setValue(g['value']);return True
            # Eight pixels per step. The result snaps to the scrub grid, so a scrub
            # never leaves long decimal tails; an unmoved field keeps its value.
            target=Decimal(repr(float(g['value'])))+Decimal(str(delta))*Decimal(repr(float(base)))/Decimal(8)
            resolution=self.scrub_resolution(base,fine)
            snapped=(target/resolution).to_integral_value(rounding=ROUND_HALF_EVEN)*resolution
            self.setValue(min(self.maximum(),max(self.minimum(),float(snapped))))
            return True
        elif event.type()==QEvent.MouseButtonRelease and self._scrub:
            if event.button()!=self._scrub['button']:return True
            g=self._scrub;self._scrub=None;self.release_scrub_input(g)
            if g['active']:
                owner=self.interaction_owner()
                if owner is not None and not self.display_only and hasattr(owner,'finish_zoom'):owner.finish_zoom()
                if owner is not None and self.display_only and hasattr(owner,'session'):owner.session.seal()
                self.scrubFinished.emit();return True
            # A click without a drag starts editing with the whole value selected.
            self.setFocus(Qt.MouseFocusReason);self.selectAll();return True
        elif event.type()==QEvent.KeyPress and event.key()==Qt.Key_Escape and self._scrub and self._scrub['active']:
            self.cancel_scrub();return True
        elif event.type() in (QEvent.FocusOut,QEvent.WindowDeactivate,QEvent.Hide,QEvent.UngrabMouse,QEvent.UngrabKeyboard) and self._scrub:
            self.cancel_scrub()
        return super().eventFilter(watched,event)

    def input_core(self, text):
        """Remove Qt's presentation affixes before parsing numbers or expressions."""
        core=text.strip();prefix=self.prefix().strip();suffix=self.suffix().strip()
        if prefix and core.startswith(prefix):core=core[len(prefix):].strip()
        if suffix and core.endswith(suffix):core=core[:-len(suffix)].strip()
        return core

    @staticmethod
    def has_expression(core):
        if core.startswith(('=','+=','-=','*=','/=')):return True
        if re.search(r'(?<![A-Za-z_])(mm|cm|um|nm|inch|in|deg|rad|m)(?![A-Za-z_])',core) is not None:return True
        # Plain arithmetic such as 2*25.4 or (10+2)/4; a signed number alone is not an expression.
        return _NUMBER.fullmatch(normalize_number(core)) is None and re.search(r'\d\s*[-+*/^)]|[*/(]',core) is not None

    def validate(self, text, pos):
        core=self.input_core(text)
        if self.has_expression(core):
            try:value=self.expression_value(core)
            except (ValueError,SyntaxError,TypeError,ZeroDivisionError):return (QValidator.Intermediate,text,pos)
            return (QValidator.Acceptable if self.minimum()<=value<=self.maximum() else QValidator.Intermediate,text,pos)
        number=normalize_number(core)
        if _NUMBER.fullmatch(number) is None:
            # Text on its way to an expression or a unit ('3 c', '1 i', '/', '2*') may continue.
            # Mixed separators such as 1.000,5 stay invalid: the decimal point is ambiguous.
            if _PARTIAL.fullmatch(core) and not ('.' in core and ',' in core):return (QValidator.Intermediate,text,pos)
            return (QValidator.Invalid,text,pos)
        try:value=float(number)
        except ValueError:return (QValidator.Intermediate,text,pos)
        if not math.isfinite(value):return (QValidator.Invalid,text,pos)
        return (QValidator.Acceptable if self.minimum()<=value<=self.maximum() else QValidator.Intermediate,text,pos)

    def setDecimals(self, decimals):
        # Decimal places describe display in legacy callers, never storage precision.
        self._display_decimals=min(12,max(0,int(decimals)))
        super().setDecimals(323)

    def textFromValue(self, value):
        # Negative zero displays as 0; a focused field shows every stored digit.
        if value == 0:value = 0.0
        if self.mixed and not self.hasFocus():return 'Mixed'
        return repr(float(value)) if self.hasFocus() else self.display_text(value)

    def display_text(self, value):
        """Compact display at the field's precision; the stored value is not rounded."""
        if value == 0:
            return '0'
        digits = self._display_decimals
        if digits >= 12 or abs(value) >= 1e7 or abs(value) < 10 ** -digits:
            return format(value, '.12g' if digits >= 12 else f'.{max(digits, 1) + 1}g')
        return format(value, f'.{digits}f').rstrip('0').rstrip('.')

    def valueFromText(self, text):
        value = self.value()
        presentations = [self.prefix() + text + self.suffix() for text in (format(value, '.12g'), format(value, '.17g'), repr(float(value)), self.display_text(value))]
        exact = [self.prefix() + text + self.suffix() for text in (format(value, '.17g'), repr(float(value)))]
        if text.strip() in (s.strip() for s in (presentations if not self._typed else exact)):
            return value
        core = self.input_core(text)
        if self.has_expression(core):
            try:return self.expression_value(core)
            except (ValueError,SyntaxError,TypeError,ZeroDivisionError):return value
        try:
            return float(normalize_number(core))
        except ValueError:
            return value

    def fixup(self, text):
        return self.prefix() + self.textFromValue(self.value()) + self.suffix()

    def focusInEvent(self, event):
        if self.mixed and self._mixed_suffix is not None:
            super().setSuffix(self._mixed_suffix);self._mixed_suffix=None
        super().focusInEvent(event)
        if self.specialValueText() and self.value()==self.minimum():
            self.lineEdit().setText(self.specialValueText())
        else:
            self.lineEdit().setText(self.prefix() + self.textFromValue(self.value()) + self.suffix())
        self.lineEdit().selectAll()


def numeric(low, high, suffix=' mm', decimals=15, *, display=False, step=None, adaptive=False, default=None):
    w = PrecisionSpin()
    w.display_only = display
    w.adaptive = adaptive
    w.default_value = default
    w.setLocale(QLocale.c())
    w.setRange(low, high)
    w.setDecimals(decimals)
    w.setSuffix(suffix)
    if step is None:
        # Narrow ranges get a step that fits them; mm and degrees default to 0.1.
        step=.1 if suffix.strip() in ('mm','°','deg') else .01
        step=min(step,(high-low)/100) if high>low else step
    w.setSingleStep(step)
    w.setKeyboardTracking(False)
    w.setAlignment(Qt.AlignRight)
    from .theme import scaled
    w.setMinimumWidth(scaled(84))
    return w


def integer(low, high, suffix='', *, default=None):
    """Whole-number field for counts and sizes; commits on Enter or focus loss."""
    from PySide6.QtWidgets import QSpinBox
    w = QSpinBox()
    w.setButtonSymbols(QAbstractSpinBox.NoButtons)
    w.setRange(int(low), int(high))
    w.setSuffix(suffix)
    w.setKeyboardTracking(False)
    w.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    if default is not None:
        w.setToolTip(f'Default {default}{suffix}')
    return w


def tool(action, parent=None, text=False):
    w = QToolButton(parent)
    w.setDefaultAction(action)
    w.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text else Qt.ToolButtonIconOnly)
    w.setAutoRaise(True)
    # Buttons keep their full label; panel titles give way first.
    w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return w


def segmented(actions, name):
    """Adjacent text buttons for mutually exclusive checkable actions."""
    box = QWidget()
    box.setObjectName('segmented')
    box.setAttribute(Qt.WA_StyledBackground, True)
    box.setAccessibleName(name)
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)
    for index, action in enumerate(actions):
        button = QToolButton(box)
        button.setDefaultAction(action)
        button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        button.setObjectName('segment_first' if index == 0 else 'segment_last' if index == len(actions) - 1 else 'segment')
        button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        row.addWidget(button)
    box.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return box


class Panel(QWidget):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName('panel')
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        header = QWidget()
        header.setObjectName('panel_header')
        self.header = QHBoxLayout(header)
        self.header.setContentsMargins(12, 4, 8, 4)
        self.title = QLabel(title)
        self.title.setObjectName('panel_title')
        # The title is the first thing to give way when the header is narrow.
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title.setMinimumWidth(0)
        self.header.addWidget(self.title, 1)
        self.header.addStretch()
        self.layout.addWidget(header)
        self.body = QWidget()
        self.content = QVBoxLayout(self.body)
        self.content.setContentsMargins(0, 0, 0, 0)
        self.content.setSpacing(8)
        self.layout.addWidget(self.body, 1)
        self.header_widget = header
        # The header never sets the panel's minimum width; its buttons drop to
        # icons first (fit_header) and the body decides how narrow the panel can be.
        header.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        header.setMinimumWidth(0)
        self.icon_only = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_header()

    def fit_header(self):
        """Labelled header buttons drop their text before anything is clipped."""
        buttons = [b for b in self.header_widget.findChildren(QToolButton)
                   if not b.icon().isNull() and b.objectName() not in ('segment_first', 'segment_last', 'segment')]
        if not buttons:
            return
        def needed(icon_only):
            for b in buttons:
                if b.property('labelled') is None:
                    b.setProperty('labelled', b.toolButtonStyle() != Qt.ToolButtonIconOnly)
                if b.property('labelled'):
                    b.setToolButtonStyle(Qt.ToolButtonIconOnly if icon_only else Qt.ToolButtonTextBesideIcon)
            # Every visible item except the title, which elides first, at its preferred width.
            layout = self.header
            widths = [item.sizeHint().width() for item in (layout.itemAt(i) for i in range(layout.count()))
                      if item.widget() is not self.title and not (item.widget() is not None and item.widget().isHidden())]
            margins = layout.contentsMargins()
            return sum(widths) + layout.spacing() * max(0, len(widths) - 1) + margins.left() + margins.right()
        # Optional tools (their commands stay in the menus) give way before the segmented choices are clipped.
        overflow = [b for b in buttons if b.property('overflow')]
        for b in overflow:
            b.setVisible(True)
        compact = needed(False) > self.width()
        if compact and needed(True) > self.width():
            for b in overflow:
                b.setVisible(False)
        self.icon_only = compact


def dialog_heading(layout, title, description=''):
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(12)
    heading = QLabel(title)
    heading.setObjectName('dialog_title')
    layout.addWidget(heading)
    if description:
        help_label = QLabel(description)
        help_label.setObjectName('section_note')
        help_label.setWordWrap(True)
        layout.addWidget(help_label)


class SliderGesture(QObject):
    """A slider drag that is one interaction: Escape, a right click, focus loss or
    window deactivation cancels it, restores the starting value and discards the
    rest of the drag, so the release commits nothing."""

    def __init__(self, window, slider):
        super().__init__(slider)
        self.window, self.slider = window, slider
        self.start, self.cancelled = None, False
        # The slider keeps this handler alive; an unreferenced Python side would lose its state.
        slider.gesture = self
        slider.sliderPressed.connect(self.pressed)
        slider.sliderPressed.connect(window.begin_interaction)
        slider.sliderReleased.connect(self.released)
        slider.installEventFilter(self)

    def pressed(self):
        self.start, self.cancelled = self.slider.value(), False
        self.button = Qt.LeftButton

    def released(self):
        if not self.cancelled:
            self.window.finish_zoom()

    def cancel(self):
        if self.cancelled or self.start is None:
            return
        self.cancelled = True
        self.slider.blockSignals(True)
        self.slider.setValue(self.start)
        self.slider.setSliderDown(False)
        self.slider.blockSignals(False)
        if self.window.interacting:
            self.window.cancel_interaction()

    def eventFilter(self, watched, event):
        # Events can still arrive while Qt destroys the slider and this handler with it.
        slider = getattr(self, 'slider', None)
        if slider is None or not shiboken6.isValid(slider):
            return False
        kind = event.type()
        if slider.isSliderDown() and not self.cancelled:
            if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape or kind == QEvent.MouseButtonPress and event.button() == Qt.RightButton:
                self.cancel()
                return True
            if kind in (QEvent.FocusOut, QEvent.WindowDeactivate):
                self.cancel()
        elif self.cancelled and kind in (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            # The rest of a cancelled drag is ignored until the button that started it is released.
            if kind == QEvent.MouseButtonRelease and event.button() == getattr(self, 'button', Qt.LeftButton):
                self.cancelled = False
            elif kind == QEvent.MouseButtonPress and not event.buttons() & ~event.button():
                # A fresh press after the drag ended elsewhere starts a new drag.
                self.cancelled = False
                return False
            return True
        return False
