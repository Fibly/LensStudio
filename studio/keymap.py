"""Editor-local bindings and continuous precision control."""
import json
from pathlib import Path
from PySide6.QtGui import QKeySequence

DEFAULTS={'move':'G','rotate':'R','scale':'S','duplicate':'Shift+D','box':'B',
          'select_all':'A','deselect':'Alt+A','frame_selected':'F','frame_all':'Home',
          'search':'F3','delete':'Delete','surface_mode':'Tab'}
# Window-level command shortcuts; an editor binding cannot shadow them.
WINDOW_SHORTCUTS={'Ctrl+N','Ctrl+Shift+N','Ctrl+O','Ctrl+S','Ctrl+Shift+S','Ctrl+E','Ctrl+L','Ctrl+Z','Ctrl+Y',
                  'Ctrl+Shift+Z','Ctrl+Shift+P','Ctrl+W','Ctrl+PgDown','Ctrl+PgUp','Ctrl+1','Ctrl+2','Ctrl+3','Ctrl+4',
                  'Ctrl+.','F1','F5'}


def factory_bindings():
    """Defaults in the portable form key events are compared with (Delete is stored as Del)."""
    return {action:QKeySequence(key).toString(QKeySequence.PortableText) for action,key in DEFAULTS.items()}


class Keymap:
    def __init__(self,load=True,path=None):
        import os
        self.path=Path(path or Path(os.environ.get('LOCALAPPDATA',Path.home()))/'LensStudio'/'editor-keys.json')
        self.bindings=factory_bindings();self.snap_mm=1.;self.snap_degrees=5.
        if load and self.path.exists():
            # A damaged or hand-edited file must never prevent the editor from opening.
            try:
                data=json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(data,dict):raise ValueError('Editor key file must contain an object')
                bindings=data.get('bindings',{})
                if not isinstance(bindings,dict) or not all(isinstance(v,str) for v in bindings.values()):raise ValueError('Editor bindings must map actions to key names')
                snap_mm=float(data.get('snap_mm',1.));snap_degrees=float(data.get('snap_degrees',5.))
                if not (0<snap_mm<1e6 and 0<snap_degrees<=360):raise ValueError('Invalid snap increments')
                self.update(bindings);self.snap_mm=snap_mm;self.snap_degrees=snap_degrees
            except Exception:self.bindings=factory_bindings();self.snap_mm=1.;self.snap_degrees=5.
    def update(self,changes):
        proposed=dict(self.bindings)
        for action,key in changes.items():
            if action not in DEFAULTS:raise ValueError('Unknown editor action: '+action)
            sequence=QKeySequence(key).toString(QKeySequence.PortableText)
            if not sequence:raise ValueError('Empty binding: '+action)
            if QKeySequence(sequence).count()!=1:raise ValueError('Editor bindings must use one key combination')
            if sequence in ('Escape','Return','Enter','Backspace','X','Y','Z') or len(sequence)==1 and sequence in '0123456789.-+':raise ValueError('Key reserved for modal transform control: '+sequence)
            if sequence in WINDOW_SHORTCUTS:raise ValueError('Key used by an application command: '+sequence)
            proposed[action]=sequence
        seen={}
        for action,key in proposed.items():
            if key in seen:raise ValueError(f'Key conflict: {key} ({seen[key]} and {action})')
            seen[key]=action
        self.bindings=proposed
    def action(self,event):
        from PySide6.QtCore import Qt
        modifiers=event.modifiers()&~Qt.KeypadModifier
        key=QKeySequence(event.key()|modifiers.value).toString(QKeySequence.PortableText)
        return next((action for action,binding in self.bindings.items() if binding==key),None)
    def save(self):
        from .storage import atomic_json
        self.path.parent.mkdir(parents=True,exist_ok=True)
        atomic_json(self.path,{'bindings':self.bindings,'snap_mm':self.snap_mm,'snap_degrees':self.snap_degrees},indent=2)


class MotionAccumulator:
    def __init__(self):self.last=0.;self.value=0.
    def update(self,position,fine=False):
        self.value+=(position-self.last)*(.1 if fine else 1.)
        self.last=position;return self.value
