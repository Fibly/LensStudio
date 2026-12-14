"""Optional mechanical housing and motion controls."""
from .messages import describe_error
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QTabWidget,QWidget,QFormLayout,QLineEdit,
    QCheckBox,QTableWidget,QTableWidgetItem,QDialogButtonBox,QPushButton,QMessageBox,QLabel)
from .controls import configure_table,NUMBER
from PySide6.QtCore import Qt


def barrel_editor(parent,p):
    from ..barrel import sections
    q=p.clone();dialog=QDialog(parent);dialog.setWindowTitle('Barrel and baffles');dialog.resize(670,370);layout=QVBoxLayout(dialog)
    enabled=QCheckBox('Include absorbing barrel in optical calculations');enabled.setChecked(p.barrel.get('enabled',False));layout.addWidget(enabled)
    visible=QCheckBox('Show barrel in layout preview');visible.setChecked(p.barrel.get('visible',True));layout.addWidget(visible)
    table=QTableWidget(0,4);table.setHorizontalHeaderLabels(['Start Z (mm)','End Z (mm)','Bore radius (mm)','Outer radius (mm)']);configure_table(table,{i:NUMBER for i in range(4)});layout.addWidget(table)
    def add(values=None):
        values=values or [0,1,12,14];row=table.rowCount();table.insertRow(row)
        for j,v in enumerate(values):table.setItem(row,j,QTableWidgetItem(str(v)))
    for section in sections(p):add([section[k] for k in ('z_min','z_max','inner_radius','outer_radius')])
    button=QPushButton('Add barrel section / baffle');button.clicked.connect(lambda:add());layout.addWidget(button)
    delete=QPushButton('Remove selected section');delete.clicked.connect(lambda:table.removeRow(table.currentRow()) if table.currentRow()>=0 else None);layout.addWidget(delete)
    layout.addWidget(QLabel('Z is the optical axis. Annular sections absorb intercepted rays; finite outer radii are respected.\nEmpty sections use an estimated envelope. Housing reflections and scattering are outside this model.'))
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);layout.addWidget(buttons);buttons.rejected.connect(dialog.reject)
    def accept():
        try:
            q.barrel={'enabled':enabled.isChecked(),'visible':visible.isChecked(),'sections':[dict(zip(('z_min','z_max','inner_radius','outer_radius'),[float(table.item(i,j).text()) for j in range(4)])) for i in range(table.rowCount())]};q.validate();dialog.accept()
        except (ValueError,AttributeError) as exc:QMessageBox.warning(dialog,'Barrel dimensions',describe_error(exc))
    buttons.accepted.connect(accept)
    from .inline_editors import finish
    return finish(parent,dialog,lambda:q)


def mechanism_editor(parent,p):
    q=p.clone();dialog=QDialog(parent);dialog.setWindowTitle('Linked motion');dialog.resize(1050,560);layout=QVBoxLayout(dialog)
    enabled=QCheckBox('Enable motion laws');enabled.setChecked(q.motion.get('enabled'));layout.addWidget(enabled)
    tabs=QTabWidget();layout.addWidget(tabs);controls=QWidget();form=QFormLayout(controls);tabs.addTab(controls,'Controls')
    from .controls import numeric
    # Full-precision factors: an unchanged field must never round the stored value.
    factor=numeric(0,1,'',step=.01);factor.setValue(q.motion.get('focus_factor',0));form.addRow('Imported focus factor',factor)
    fields={}
    for name,control in q.motion.get('controls',{}).items():
        field=numeric(0,1,'',step=.01);field.setValue(control['value']);fields[name]=field;form.addRow(control.get('label',name),field)
    new_name=QLineEdit();new_name.setPlaceholderText('Name of independent control');form.addRow('New control',new_name)
    controls_note=QLabel('Factors are editable mechanical inputs in [0,1]. A factor has no assumed mapping to subject distance.\nZoom uses the current zoom factor. Define tabulated outputs for nonlinear coupling.');form.addRow(controls_note)
    table=QTableWidget(0,9);table.setHorizontalHeaderLabels(['Type','Control','Start mm/deg','End mm/deg','Member surfaces','After surface','Axis X,Y,Z','Table factor:value','Pivot X,Y,Z mm']);configure_table(table);tabs.addTab(table,'Motion laws')
    def add(law=None):
        law=law or {'type':'rotation','control':'focus','min':0,'max':45,'affected_uids':[p.surfaces[0].uid,p.surfaces[min(1,len(p.surfaces)-1)].uid],'axis':[0,0,1]}
        lookup={s.uid:i+1 for i,s in enumerate(p.surfaces)}
        values=[law.get('type','axial'),law['control'],law['min'],law['max'],','.join(str(lookup[u]) for u in law.get('affected_uids',[])),lookup.get(law.get('after_uid'),''),','.join(map(str,law.get('axis',[0,0,1]))),','.join(f'{a}:{b}' for a,b in law.get('samples',[]))]
        i=table.rowCount();table.insertRow(i)
        values.append(','.join(map(str,law.get('pivot',[]))))
        for j,v in enumerate(values):table.setItem(i,j,QTableWidgetItem(str(v)))
        table.item(i,0).setData(Qt.UserRole,law.get('pivot'))
        table.item(i,0).setData(Qt.UserRole+1,law.get('enabled',True))
    for law in p.motion.get('laws',[]):add(law)
    add_button=QPushButton('Add motion law');add_button.clicked.connect(lambda:add());layout.addWidget(add_button)
    def remove_rows():
        # Every selected law is removed, not only the current row.
        for row in sorted({index.row() for index in table.selectedIndexes()} or ({table.currentRow()} if table.currentRow()>=0 else set()),reverse=True):table.removeRow(row)
    remove=QPushButton('Remove selected laws');remove.clicked.connect(remove_rows);layout.addWidget(remove)
    layout.addWidget(QLabel('Surface numbers are stored as stable identities. Rotary members must contain complete glass elements/rigid assemblies.\nUse equal positive and negative endpoints for a counterrotating pair. Rotations use the optical-axis pivot unless supplied by a saved mechanism.'))
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);layout.addWidget(buttons);buttons.rejected.connect(dialog.reject)
    def accept():
        try:
            q.motion['enabled']=enabled.isChecked()
            if factor.value()!=q.motion.get('focus_factor',0):q.motion['focus_factor']=factor.value()
            for name,field in fields.items():
                if field.value()!=q.motion['controls'][name]['value']:q.motion['controls'][name]['value']=field.value()
            if new_name.text().strip():q.motion.setdefault('controls',{}).setdefault(new_name.text().strip(),{'value':0.,'label':new_name.text().strip(),'unit':'factor'})
            laws=[]
            for i in range(table.rowCount()):
                v=[table.item(i,j).text().strip() for j in range(9)];members=[int(n) for n in v[4].split(',') if n]
                if any(not 1<=n<=len(q.surfaces) for n in members) or v[5] and not 1<=int(v[5])<=len(q.surfaces):raise ValueError('Surface numbers must identify existing surfaces, starting at 1')
                law={'type':v[0],'control':v[1],'min':float(v[2]),'max':float(v[3]),'affected_uids':[q.surfaces[n-1].uid for n in members]}
                law['enabled']=table.item(i,0).data(Qt.UserRole+1) is not False
                if v[5]:law['after_uid']=q.surfaces[int(v[5])-1].uid
                law['axis']=[float(n) for n in v[6].split(',')]
                if v[7]:law['samples']=[[float(n) for n in item.split(':')] for item in v[7].split(',')]
                # Editing control/endpoints must retain an explicit saved pivot.
                pivot=[float(n) for n in v[8].split(',')] if v[8] else None
                if pivot is not None:law['pivot']=pivot
                laws.append(law)
            q.motion['laws']=laws;q.validate();dialog.accept()
        except (ValueError,IndexError,AttributeError,KeyError) as exc:QMessageBox.warning(dialog,'Motion law',describe_error(exc))
    buttons.accepted.connect(accept)
    from .inline_editors import finish
    return finish(parent,dialog,lambda:q)
