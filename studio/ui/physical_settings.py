"""Independent physical models with tables and an optional structured editor."""
import json
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QTabWidget,QWidget,QCheckBox,QPlainTextEdit,QLabel,QDialogButtonBox,QScrollArea,QFrame
from .controls import numeric
from .physical_authoring import CoatingEditor,GlassPhysicsEditor,SourceEditor,SensorEditor


def apply_data(project, data):
    q=project.clone();coating=data['coatings'];q.coatings=coating['stacks'];assignments=coating['surface_stacks']
    if any(not key.isdigit() or not 1<=int(key)<=len(q.surfaces) for key in assignments):raise ValueError('Coating surface numbers must identify existing surfaces')
    for i,s in enumerate(q.surfaces):s.coating=assignments.get(str(i+1)) or (s.coating if not s.coating else None)
    for name,material in data['materials'].items():
        if name not in q.materials:raise ValueError('Unknown glass: '+name)
        q.materials[name].absorption=material.get('absorption',[]);q.materials[name].thermooptic=material.get('thermooptic',{})
        if material.get('spectral_source'):q.materials[name].metadata['absorption_source']=material['spectral_source']
    source=data['source']
    if not isinstance(source,dict) or set(source)-{'source_stokes','radiometric_source'}:raise ValueError('Source accepts source_stokes and radiometric_source only')
    q.physics.update(source);q.sensor_response=data['sensor']
    if not isinstance(q.sensor_response,dict) or not isinstance(q.coatings,dict):raise ValueError('Stacks and sensor settings must be objects')
    q.validate()
    return q


def physical_settings(parent,p):
    dialog=QDialog(parent);dialog.setWindowTitle('Physical models');dialog.resize(860,720);layout=QVBoxLayout(dialog);tabs=QTabWidget();layout.addWidget(tabs)
    def add_page(widget,title):
        # Every page scrolls inside the tab; a wide hidden page must not push
        # the dialog's Apply/Cancel controls outside an embedded Properties pane.
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget);tabs.addTab(scroll,title)
    basic=QWidget();form=QFormLayout(basic);toggles={};spins={}
    form.setRowWrapPolicy(QFormLayout.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    for key,label in [('coatings','Thin-film stacks'),('polarization','Jones / Mueller polarization'),('absorption','Bulk glass absorption'),('thermal','Uniform-temperature expansion'),('air_pressure','Include air pressure'),('radiometry','Calibrated uniform radiance')]:
        check=QCheckBox(label);check.setChecked(p.physics.get(key,False));form.addRow(check);toggles[key]=check
    for key,label,default,low,high,unit in [('temperature_C','Temperature',20,-100,140,' °C'),('reference_temperature_C','Geometry reference',20,-100,140,' °C'),('pressure_Pa','Air pressure',101325,0,200000,' Pa'),('mount_cte_per_K','Mount expansion',0,-.001,.001,' / K')]:
        steps={' Pa':100.,' °C':1.}
        value=p.physics.get(key,default)
        # A loaded value outside the editing range widens it instead of being clamped.
        spin=numeric(min(low,value),max(high,value),unit,step=steps.get(unit),default=default);spin.setValue(value);spin.setProperty('initial',spin.value());form.addRow(label,spin);spins[key]=spin
    note=QLabel('Enabled models require complete data and valid ranges in both Fast and Final. Missing data stops rendering and names the model to correct. CUDA and CPU transport support coatings, polarization and absorption; independent optimizer validation uses CPU.');note.setWordWrap(True);form.addRow(note);add_page(basic,'Models')
    editors={'coatings':CoatingEditor(p),'materials':GlassPhysicsEditor(p),'source':SourceEditor(p),'sensor':SensorEditor(p)}
    for key,title in [('coatings','Coatings'),('materials','Glass physics'),('source','Source'),('sensor','Sensor')]:
        add_page(editors[key],title)
    advanced=QWidget();box=QVBoxLayout(advanced);override=QCheckBox('Apply the advanced structured data instead of the tables');box.addWidget(override)
    text=QPlainTextEdit();text.setObjectName('physical_advanced');text.setReadOnly(True);box.addWidget(text);add_page(advanced,'Advanced')
    message=QLabel();message.setObjectName('error');message.setWordWrap(True);layout.addWidget(message)
    def structured(changed_only=True):return {key:(editor.data(changed_only) if key=='source' else editor.data()) for key,editor in editors.items()}
    def enable_advanced(enabled):
        if enabled:
            try:text.setPlainText(json.dumps(structured(False),indent=2));text.setReadOnly(False)
            except (ValueError,TypeError) as error:
                message.setText(str(error));override.blockSignals(True);override.setChecked(False);override.blockSignals(False)
        else:text.setReadOnly(True)
        for editor in editors.values():editor.setEnabled(not override.isChecked())
    override.toggled.connect(enable_advanced)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);layout.addWidget(buttons);result=[None];buttons.rejected.connect(dialog.reject)
    def accept():
        try:
            q=apply_data(p,json.loads(text.toPlainText()) if override.isChecked() else structured())
            # Only changed settings are written: OK without edits adds no Undo step.
            q.physics.update({key:check.isChecked() for key,check in toggles.items() if check.isChecked()!=bool(p.physics.get(key,False))})
            q.physics.update({key:spin.value() for key,spin in spins.items() if spin.value()!=spin.property('initial')})
            q.validate()
            result[0]=q;dialog.accept()
        except (ValueError,KeyError,TypeError,AttributeError) as error:
            from .messages import describe_error
            message.setText(describe_error(error,'Physical data'))
    buttons.accepted.connect(accept)
    from .inline_editors import finish
    return finish(parent,dialog,lambda:result[0])
