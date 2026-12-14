"""Modeless optimizer authoring, immutable runs and verified candidate application."""
import copy,json,math,uuid
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QShortcut,QKeySequence
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QTabWidget,QWidget,QLabel,QPushButton,QComboBox,QTableWidget,QTableWidgetItem,QPlainTextEdit,QHeaderView,QLineEdit,QCheckBox,QSpinBox,QFileDialog,QListWidget,QListWidgetItem,QAbstractItemView,QDialogButtonBox,QProgressBar)
from ..jobs import Jobs
from ..jitter_contract import JitterRequest,PRESETS,legacy_settings
from ..jitter_registry import variables,GOALS
from .controls import configure_table,NUMBER,numeric


# Goal relations and reductions shown as words; the stored values are unchanged.
RELATIONS=[('Equal to','equal'),('At least','min'),('At most','max'),('Within range','range')]
REDUCTIONS=[('Mean','mean'),('Worst','worst')]

class JitterWorkbench(QDialog):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.document_id=window.session.identity;self.project=window.p.clone();self.snapshot=None;self.result=None;self.request=None;self.references=[];self.goal_options=[];self.checkpoint=None
        self.run_state='ready';self.saved_run=None;self.resume_problem='';self.pause_requested=False
        self.setWindowTitle('Jitter search');self.resize(1060,780);self.setMinimumSize(650,440)
        self.jobs=Jobs(self.job_done,self.failed,self.progress,finished=self.finished_job,discarded=self.discarded);self.jobs.pool.setMaxThreadCount(1);window.aux_jobs.append(self.jobs)
        outer=QVBoxLayout(self)
        from .kit import flow_row,labelled
        self.preset=QComboBox();self.preset.addItems([*PRESETS,'Custom']);self.preset.setCurrentText('Balanced');self.preset.setAccessibleName('Run budget')
        self.preset.setToolTip('Quick, Balanced and Deep set the evaluations and time limit. Custom shows that you changed them.')
        self.evaluations=QSpinBox();self.evaluations.setRange(4,100000);self.evaluations.setValue(256);self.evaluations.setAccessibleName('Evaluations')
        self.seconds=numeric(1,36000,' s',1,step=1.,default=60.);self.seconds.setValue(60);self.seconds.setAccessibleName('Time limit')
        self.seed=QSpinBox();self.seed.setRange(0,2147483647);self.seed.setValue(42);self.seed.setAccessibleName('Seed')
        self.choosing_budget=False
        self.preset.currentTextChanged.connect(self.choose_budget)
        self.evaluations.valueChanged.connect(self.match_budget);self.seconds.valueChanged.connect(self.match_budget)
        presets=[]
        for text,fn in [('Save preset…',self.save_preset),('Load preset…',self.load_preset)]:button=QPushButton(text);button.clicked.connect(fn);presets.append(button)
        button=QPushButton('Save to document');button.setToolTip('Store these settings in the design so they are restored with it');button.clicked.connect(self.save_settings);presets.append(button)
        # The run settings continue on the next line in a narrow area.
        self.more_settings=QPushButton('Run settings…')
        self.more_settings.setAutoDefault(False)
        self.more_settings.setCheckable(True)
        self.more_settings.setToolTip('Show the evaluation budget, time limit, seed and preset controls.')
        self.budget_fields=[labelled('Evaluations',self.evaluations),labelled('Time limit',self.seconds),labelled('Seed',self.seed),*presets]
        outer.addWidget(flow_row(labelled('Run budget',self.preset),self.more_settings,*self.budget_fields))
        self.more_settings.toggled.connect(self.fit_controls)
        self.build_run_controls(outer)
        self.tabs=QTabWidget();outer.addWidget(self.tabs,1)
        self.goal_tab=self.page('Goals');self.variable_tab=self.page('Allowed changes');self.condition_tab=self.page('Conditions');self.constraint_tab=self.page('Constraints');self.results_tab=self.page('Run results')
        self.build_goals();self.build_variables();self.build_conditions();self.build_constraints();self.build_results()
        self.load_settings(legacy_settings(self.project))
        self.update_run_actions()
        # Coalesce a paste, preset load or multi-row edit into one check.
        self.settings_timer=QTimer(self)
        self.settings_timer.setSingleShot(True)
        self.settings_timer.timeout.connect(self.update_run_actions)
        for widget in self.findChildren(QSpinBox)+list(self.constraint_controls.values())+list(self.range_fields.values())+[self.seconds]:
            widget.valueChanged.connect(self.settings_edited)
        for widget in self.findChildren(QCheckBox):widget.toggled.connect(self.settings_edited)
        for widget in self.condition_fields.values():widget.textChanged.connect(self.settings_edited)
        for widget in (self.protected,self.focus_groups):widget.itemChanged.connect(self.settings_edited)
        for table in (self.variables,self.goals):
            table.itemChanged.connect(self.settings_edited)
            table.model().rowsRemoved.connect(self.settings_edited)
        self.focus_policy.currentIndexChanged.connect(self.settings_edited)
        window.ui_events.preview_changed.connect(self.document_changed)
        self.match_starting_slope()
        self.setProperty('help_topic','jitter')
        from .help import attach_help
        attach_help(self);self.help_shortcut=QShortcut(QKeySequence('F1'),self);self.help_shortcut.activated.connect(self.help)
        self.conditions_help='Every combination is evaluated. Fields are X, Y pairs in degrees separated by semicolons; light directions are X, Y slopes. Wavelengths use micrometres and distances millimetres.'
        for edit in self.condition_fields.values():edit.setToolTip(self.conditions_help);edit.setProperty('help_topic','jitter_conditions')
        self.variables.setToolTip('Choose independent inputs and finite bounds. Radius and curvature are one input, so only one of them can vary. Derived and fixed inputs are unavailable. Applying a verified candidate creates one Undo step.')
        self.goals.setToolTip('Tolerance is the error that counts as one unit; weight sets how much the goal counts in the total. Mean and worst use all selected conditions. Use Conditions to limit a goal to selected conditions and retain its metric settings.')
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_controls()
    def fit_controls(self):
        compact=self.width()<480 or self.height()<570
        self.more_settings.setVisible(compact)
        expanded=self.more_settings.isChecked()
        self.more_settings.setText('Hide settings' if expanded else 'Run settings…')
        for widget in self.budget_fields:widget.setVisible(not compact or expanded)
        self.objective_table.setColumnWidth(0,max(110,min(290,self.width()-277)))
        for index,(short,full) in enumerate(zip(('Goals','Inputs','Conditions','Limits','Results'),
                                                ('Goals','Allowed changes','Conditions','Constraints','Run results'))):
            self.tabs.setTabText(index,short if compact else full)
            self.tabs.setTabToolTip(index,full)
        for index,(short,full) in enumerate(zip(('History','Objectives','Validation'),
                                                ('Search history','Measured objectives','Validation and provenance'))):
            self.result_tabs.setTabText(index,short if compact else full)
            self.result_tabs.setTabToolTip(index,full)
    def settings_edited(self):
        if self.result is not None and not self.jobs.pending:self.settings_timer.start(0)
    @property
    def run_report(self):
        # The immutable result includes an entire checkpoint. Parse it once
        # for the page, not on every preview update or candidate selection.
        if getattr(self,'_report_source',None) is not self.result:
            self._report_source=self.result
            self._run_report=self.result.report if self.result else None
        return getattr(self,'_run_report',None)
    def choose_budget(self,name):
        if name not in PRESETS:return
        self.choosing_budget=True
        try:self.evaluations.setValue(PRESETS[name][0]);self.seconds.setValue(PRESETS[name][1])
        finally:self.choosing_budget=False
    def match_budget(self):
        """The budget names its preset while both values match one, else Custom."""
        if self.choosing_budget:return
        name=next((key for key,(evaluations,seconds) in PRESETS.items() if evaluations==self.evaluations.value() and seconds==self.seconds.value()),'Custom')
        self.preset.blockSignals(True);self.preset.setCurrentText(name);self.preset.blockSignals(False)
    def build_run_controls(self,outer):
        from .kit import flow_row
        self.run_title=QLabel('Ready to start');self.run_title.setObjectName('panel_title');outer.addWidget(self.run_title)
        self.status=QLabel('Choose goals and allowed changes, then start a new run.');self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText);self.status.setTextInteractionFlags(Qt.TextSelectableByMouse|Qt.TextSelectableByKeyboard)
        row=QHBoxLayout();row.addWidget(self.status,1)
        explain=QPushButton('Explain message');explain.setAutoDefault(False);explain.setToolTip('Read what this message means and what to do next');explain.clicked.connect(self.explain_message);row.addWidget(explain)
        outer.addLayout(row)
        self.progress_bar=QProgressBar();self.progress_bar.setRange(0,256);self.progress_bar.setValue(0);self.progress_bar.setFormat('%v / %m evaluations');outer.addWidget(self.progress_bar)
        self.run_button=QPushButton('Start new run');self.run_button.setToolTip('Start from the current document with the settings above and a fresh budget. Previous runs stay in Saved runs.');self.run_button.clicked.connect(self.start)
        self.cancel_button=QPushButton('Pause run');self.cancel_button.setToolTip('Finish the current calculation batch and save a checkpoint so this run can resume.');self.cancel_button.clicked.connect(self.pause_run)
        self.resume_button=QPushButton('Resume run');self.resume_button.clicked.connect(self.resume_current_run)
        self.saved_button=QPushButton('Saved runs…');self.saved_button.setToolTip('Open checkpoints and results from previous runs, or browse for an exported file.');self.saved_button.clicked.connect(self.resume)
        help_button=QPushButton('Help');help_button.clicked.connect(self.help)
        for button in (self.run_button,self.cancel_button,self.resume_button,self.saved_button,help_button):button.setAutoDefault(False)
        outer.addWidget(flow_row(self.run_button,self.cancel_button,self.resume_button,self.saved_button,help_button))
        self.run_hint=QLabel('Pause saves progress. Resume uses the same run and remaining budget.');self.run_hint.setObjectName('hint');self.run_hint.setWordWrap(True);outer.addWidget(self.run_hint)
    def set_run_state(self,state,title,message,hint):
        self.run_state=state;self.run_title.setText(title);self.status.setText(message);self.run_hint.setText(hint)
        self.run_title.setObjectName('error' if state=='failed' else 'warning' if state in ('unverified','no_candidate','invalid') else 'success' if state=='completed' else 'panel_title')
        self.run_title.style().unpolish(self.run_title);self.run_title.style().polish(self.run_title)
        self.update_run_actions()
    def update_run_actions(self):
        busy=bool(self.jobs.pending) or self.run_state in ('running','pausing')
        resumable=self.saved_run is not None and not self.resume_problem
        self.run_button.setEnabled(not busy);self.saved_button.setEnabled(not busy)
        self.cancel_button.setEnabled(busy and not self.pause_requested);self.cancel_button.setText('Pausing…' if self.run_state=='pausing' else 'Pause run')
        self.resume_button.setEnabled(resumable and not busy)
        self.resume_button.setToolTip('Continue the saved run with its original settings and remaining budget.' if resumable else self.resume_problem or 'Pause a running search to save a checkpoint before resuming.')
        available=self.result is not None and not busy
        problem=self.apply_problem();can_apply=available and not problem
        apply_primary=can_apply and self.run_report.get('final_validation',{}).get('improvement_verified',False)
        self.apply_button.setToolTip(problem or 'Replace the current design with the independently verified candidate in one Undo step.')
        if self.run_state=='completed' and self.result is not None and self.run_report.get('final_validation',{}).get('improvement_verified'):
            self.run_hint.setText(problem or 'Compare the result, then Apply verified candidate to update your document.')
        for button,primary in ((self.resume_button,resumable),(self.run_button,not resumable and not apply_primary),(self.apply_button,apply_primary)):
            name='primary' if primary else ''
            if button.objectName()!=name:button.setObjectName(name);button.style().unpolish(button);button.style().polish(button)
        self.compare_button.setEnabled(available and bool(self.current()));self.export_button.setEnabled(available);self.continue_button.setEnabled(available)
        self.apply_button.setEnabled(bool(can_apply))
    def apply_problem(self):
        """Why Apply verified candidate is unavailable, or '' when it can be used."""
        if self.result is None:return 'Run a search to get a verified candidate.'
        if self.jobs.pending or self.run_state in ('running','pausing'):return 'Wait for the run to finish.'
        if self.run_state=='applied':return 'This candidate is applied. Use Undo to restore the previous design.'
        if self.candidates.currentIndex()!=0:return 'Only the best verified candidate can be applied. Compare this candidate, or use it as a new start.'
        if self.pause_requested:return 'The run was paused before validation finished. Resume it to verify a candidate.'
        if not self.run_report['apply_allowed']:return 'Validation did not pass, so this candidate cannot be applied. Use as new start runs it again with fresh validation.'
        if not self.current():return 'The design changed after this run. Start a new run to verify a candidate for the current design.'
        if not self.fresh():return 'Settings changed after this run. Start a new run to verify a candidate with these settings.'
        return ''
    def refresh_checkpoint(self):
        self.saved_run=None;self.resume_problem='No checkpoint was saved. Start a new run.'
        if not self.checkpoint:return
        from ..jitter_saved import SavedRun,load_saved_run
        try:
            if not self.checkpoint.is_file():return
            self.saved_run=load_saved_run(self.checkpoint)
            if self.result is not None and not self.pause_requested and self.run_report['apply_allowed']:
                self.saved_run=SavedRun(self.checkpoint,self.result.to_dict())
            self.resume_problem=self.saved_run.resume_problem() or ''
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,OverflowError) as error:
            self.resume_problem='The checkpoint is unavailable: '+str(error)+'. Start a new run.'
    def recovery_hint(self):
        if self.saved_run is not None and not self.resume_problem:
            evaluations,seconds=self.saved_run.remaining
            return f'Resume run continues the saved checkpoint: {evaluations} evaluations and {seconds:.1f} s remaining. Start new run uses a fresh budget.'
        return self.resume_problem
    def pause_run(self):
        if not self.jobs.pending or self.pause_requested:return
        self.pause_requested=True
        self.set_run_state('pausing','Pausing run…','Finishing the current calculation batch and saving progress.','Resume becomes available after the checkpoint is saved. Your document has not changed.')
        self.jobs.cancel('jitter9')
    def resume_current_run(self):
        if self.jobs.pending:return
        self.refresh_checkpoint()
        if self.saved_run is not None and not self.resume_problem:self.resume_saved_run(self.saved_run)
        else:self.run_hint.setText(self.recovery_hint());self.update_run_actions()
    def match_starting_slope(self):
        """A slope limit below the starting design would reject every candidate,
        so it is raised to the start's steepest surface and the change is shown."""
        from ..design import steepest_surface
        spin=self.constraint_controls['max_surface_slope'];slope,surface=steepest_surface(self.project)
        if surface is None or slope<=spin.value():self.slope_note.hide();return
        limit=math.ceil(slope*100)/100;self.slope_note.setText(f'Raised from {spin.value():g} to {limit:g} to match surface {surface} of the starting design.');self.slope_note.show();spin.setValue(limit)
    def page(self,title):
        # Each page scrolls, so a short Optimizer area keeps every control and table usable.
        from PySide6.QtWidgets import QScrollArea,QFrame
        page=QWidget();page.setLayout(QVBoxLayout())
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.NoFrame);scroll.setWidget(page)
        self.tabs.addTab(scroll,title);return page.layout()
    def build_goals(self):
        from .kit import flow_row
        bar=QHBoxLayout();self.goal_tab.addLayout(bar);self.goal_picker=QComboBox();self.goal_picker.setAccessibleName('Goal to add')
        # Artist goals first; every goal type stays available under Other goals.
        from ..jitter_registry import ARTIST_GOALS
        for key,info in ARTIST_GOALS.items():
            self.goal_picker.addItem(info['label'],'artist:'+key);self.goal_picker.setItemData(self.goal_picker.count()-1,info['description']+'. Expands to '+GOALS[info['goal']]['label'].lower()+'.',Qt.ToolTipRole)
        self.goal_picker.insertSeparator(self.goal_picker.count())
        for key,info in GOALS.items():self.goal_picker.addItem('Other goals · '+info['label']+' · '+info['units'],key)
        bar.addWidget(self.goal_picker,1)
        buttons=[]
        for text,fn in [('Add goal',self.add_goal),('Remove selected',self.remove_goal),('Conditions…',self.configure_goal)]:b=QPushButton(text);b.setAutoDefault(False);b.clicked.connect(fn);buttons.append(b)
        self.goal_tab.addWidget(flow_row(*buttons))
        self.goals=QTableWidget(0,7);self.goals.setHorizontalHeaderLabels(['Metric','Target / range','Relation','Tolerance','Weight','Reduction','Units']);configure_table(self.goals,{3:NUMBER,4:NUMBER});self.goals.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeToContents);self.goals.horizontalHeader().setMinimumSectionSize(90);self.goals.setMinimumHeight(160);self.goal_tab.addWidget(self.goals,1)
        note=QLabel('Use Conditions to limit the selected goal to chosen fields, wavelengths or distances and retain its metric settings. Values are measured by the physical solver.');note.setWordWrap(True);self.goal_tab.addWidget(note)
    def add_goal(self):
        key=self.goal_picker.currentData()
        if key is None:return
        if key.startswith('artist:'):
            from ..jitter_registry import artist_goals
            # Center and edge goals use the fields this run evaluates.
            try:fields=self.conditions()['fields']
            except ValueError:fields=None
            goals=artist_goals(key.split(':',1)[1],self.project,self.measured_values(),fields)
            for goal in goals[1:]:self.append_goal(goal)
            goal=goals[0]
        else:goal={'type':key,'target':1. if key in ('squeeze','transmission','mtf','bokeh_axis_ratio') else 0.,'relation':'min' if key in ('transmission','mtf') else 'max','weight':1.,'tolerance':.01 if GOALS[key]['units']=='mm' else .1,'reduction':'mean'}
        minimum=GOALS[goal['type']]['minimum_grid'];self.search_grid.setValue(max(self.search_grid.value(),minimum));self.validation_grid.setValue(max(self.validation_grid.value(),minimum))
        self.append_goal(goal)
    def measured_values(self):
        """Current focal length and squeeze, for goals that keep them."""
        try:
            from ..optics import focal_lengths
            fx,fy=focal_lengths(self.project)[:2]
            return {'focal_length':float(fx),'focal_length_y':float(fy),'squeeze':float(fy/fx) if fx else None}
        except Exception:return {}
    def append_goal(self,goal):
        row=self.goals.rowCount();self.goals.insertRow(row);self.goal_options.append(copy.deepcopy(goal));key=goal['type']
        from ..jitter_registry import ARTIST_GOALS
        label=ARTIST_GOALS[goal['artist']]['label']+' · '+GOALS[key]['label'].lower() if goal.get('artist') in ARTIST_GOALS else GOALS[key]['label']
        values=[label,json.dumps(goal['limits']) if goal.get('limits') else str(goal.get('target',0)),None,str(goal.get('tolerance',1)),str(goal.get('weight',1)),None,GOALS[key]['units']]
        for column,value in enumerate(values):
            if value is None:continue
            item=QTableWidgetItem(value);self.goals.setItem(row,column,item)
            if column in (0,6):item.setFlags(item.flags()&~Qt.ItemIsEditable)
        relation=QComboBox()
        for text,value in RELATIONS:relation.addItem(text,value)
        relation.setCurrentIndex(max(0,relation.findData('range' if goal.get('limits') else goal.get('relation','equal'))));self.goals.setCellWidget(row,2,relation)
        reduction=QComboBox()
        for text,value in REDUCTIONS:reduction.addItem(text,value)
        reduction.setCurrentIndex(max(0,reduction.findData(goal.get('reduction','mean'))));self.goals.setCellWidget(row,5,reduction)
        relation.currentIndexChanged.connect(self.settings_edited)
        reduction.currentIndexChanged.connect(self.settings_edited)
    def remove_goal(self):
        for row in sorted({index.row() for index in self.goals.selectedIndexes()} or {self.goals.currentRow()},reverse=True):
            if row>=0:self.goals.removeRow(row);self.goal_options.pop(row)
    def configure_goal(self):
        row=self.goals.currentRow()
        if row<0:self.status.setText('Select a goal first');return
        from .goal_conditions import edit_goal
        edited=edit_goal(self,self.goal_options[row])
        if edited is not None:self.goal_options[row]=edited;self.settings_edited()
    def build_variables(self):
        from .kit import flow_row,labelled
        bar=QHBoxLayout();self.variable_tab.addLayout(bar);self.variable_picker=QComboBox();self.variable_picker.setEditable(True);self.variable_picker.setAccessibleName('Input to add');bar.addWidget(self.variable_picker,1)
        self.populate_input_list(self.project)
        buttons=[]
        for text,fn in [('Add input',self.add_variable),('Add selected surfaces',self.add_selection),('Remove selected',self.remove_variable),('Refresh list',self.refresh_inputs)]:
            b=QPushButton(text);b.setAutoDefault(False);b.clicked.connect(fn);buttons.append(b)
            if text=='Add selected surfaces':b.setToolTip('Allow the radius and following gap of the surfaces selected in the Layout to change')
            elif text=='Refresh list':b.setToolTip('Update the available inputs from the current design; keep chosen rows and bounds')
        self.variable_tab.addWidget(flow_row(*buttons))
        self.variables=QTableWidget(0,3);self.variables.setHorizontalHeaderLabels(['Input','Lower bound / catalog choices','Upper bound']);configure_table(self.variables,{1:NUMBER,2:NUMBER});self.variables.setMinimumHeight(160);self.variable_tab.addWidget(self.variables,1)
        # How far radii and spacings may move from the current design.
        self.range_fields={};ranges=[]
        for key,label,default in [('radius_fraction','Radii',.1),('glass_thickness_fraction','Glass thickness',.1),('air_gap_fraction','Air gaps',.15)]:
            spin=numeric(1,90,'%',1,step=5.,default=default*100);spin.setValue(100*float(self.project.jitter.get(key,default)));spin.setAccessibleName(label+' search range')
            ranges.append(labelled(label,spin));self.range_fields[key]=spin
        button=QPushButton('Apply to radii and spacings');button.setAutoDefault(False);button.setToolTip('Set the bounds of every radius and spacing input to the search range around the current design. A wider range needs more evaluations to search well.');button.clicked.connect(self.apply_search_range)
        self.variable_tab.addWidget(flow_row(QLabel('Search range ±'),*ranges,button))
        form=QFormLayout();self.variable_tab.addLayout(form);self.focus_policy=QComboBox();self.focus_policy.addItem('Fixed sensor position','fixed_sensor');self.focus_policy.addItem('Permit sensor compensation','sensor_compensation');self.focus_policy.addItem('Fit selected focus groups across conditions','focus_groups');form.addRow('Focus policy',self.focus_policy)
        self.focus_groups=QListWidget();self.focus_groups.setMaximumHeight(70)
        for group in self.project.focusing.get('groups',[]):
            item=QListWidgetItem(group['name']+f' · {group["travel"]} mm');item.setData(Qt.UserRole,group['name']);item.setFlags(item.flags()|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Unchecked);self.focus_groups.addItem(item)
        form.addRow('Defined focus groups',self.focus_groups)
        self.structural=QCheckBox('Allow structural changes for this run');form.addRow(self.structural)
        self.new_surface_variables=[{'property':'radius','lower':-250.,'upper':250.},{'property':'thickness','lower':.5,'upper':15.}]
        self.structural_bounds=QPushButton('Configure inserted and converted surface inputs…');self.structural_bounds.clicked.connect(self.configure_structural_inputs);form.addRow(self.structural_bounds)
        # Check box rows wrap in a narrow Optimizer area instead of clipping their labels.
        self.structural_operations={key:QCheckBox(key.title()+' elements') for key in ('insert','remove','reorder')}
        structure=flow_row(*self.structural_operations.values());form.addRow(structure)
        self.surface_types={key:QCheckBox(key.title()) for key in ('sphere','plane','asphere','cylinder')}
        types=flow_row(*self.surface_types.values());form.addRow('Permitted surface types',types)
        self.max_elements=QSpinBox();self.max_elements.setRange(1,64);self.max_elements.setValue(16);self.max_aspheres=QSpinBox();self.max_aspheres.setRange(0,128);self.max_aspheres.setValue(8)
        counts=flow_row(labelled('Elements ≤',self.max_elements),labelled('Aspheres ≤',self.max_aspheres));form.addRow(counts)
        self.protected=QListWidget();self.protected.setMaximumHeight(80)
        for a in self.project.assemblies:self.protect_item(a['name'],('assembly',a['name']))
        for i,s in enumerate(self.project.surfaces):self.protect_item(f'Surface {i+1} · {s.group or s.kind}',('uid',s.uid))
        form.addRow('Protect from structural changes',self.protected)
        self.structural.toggled.connect(lambda enabled:[widget.setEnabled(enabled) for widget in [structure,types,counts,self.protected,self.structural_bounds]])
        for widget in (structure,types,counts,self.protected,self.structural_bounds):widget.setEnabled(False)
    def populate_input_list(self,project):
        selected=self.variable_picker.currentData()
        reference=selected['reference'] if selected else None
        self.variable_picker.clear();self.catalog=variables(project)
        for entry in self.catalog:
            self.variable_picker.addItem(entry['label']+' · '+entry['dimension'],entry)
            item=self.variable_picker.model().item(self.variable_picker.count()-1)
            item.setToolTip(entry.get('reason') or 'Independent optical input')
            item.setEnabled(entry['independent'])
            if entry['reference']==reference:self.variable_picker.setCurrentIndex(self.variable_picker.count()-1)
    def refresh_inputs(self):
        self.populate_input_list(self.current_design())
        self.status.setText('Input list refreshed. Remove outdated rows, then add the current surfaces and check bounds.')
    def configure_structural_inputs(self):
        d=QDialog(self);d.setWindowTitle('Inputs for inserted or converted surfaces');layout=QVBoxLayout(d)
        layout.addWidget(QLabel('JSON bounds: radius/curvature, thickness, aperture, conic, A0 to A11, angle, decenter/tilt (axis 0 to 2), material (choices). Asphere/cylinder inputs also apply after permitted type changes.'))
        edit=QPlainTextEdit(json.dumps(self.new_surface_variables,indent=2));layout.addWidget(edit);buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.rejected.connect(d.reject);layout.addWidget(buttons)
        def accept():
            try:
                value=json.loads(edit.toPlainText())
                if not isinstance(value,list):raise ValueError('Enter a list of parameter bounds')
                self.new_surface_variables=value;d.accept()
            except (ValueError,TypeError) as error:self.status.setText(str(error))
        buttons.accepted.connect(accept);d.resize(650,460)
        try:d.exec()
        finally:
            from .dialogs import delete_dialog
            delete_dialog(d)
    def protect_item(self,label,value):
        item=QListWidgetItem(label);item.setData(Qt.UserRole,value);item.setFlags(item.flags()|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Unchecked);self.protected.addItem(item)
    def append_variable(self,variable):
        ref=variable['reference'];entry=next((e for e in self.catalog if e['reference']==ref),None);row=self.variables.rowCount();self.variables.insertRow(row);self.references.append(copy.deepcopy(ref))
        values=[entry['label'] if entry else json.dumps(ref),json.dumps(variable['choices']) if variable.get('choices') else str(variable['lower']),'' if variable.get('choices') else str(variable['upper'])]
        for column,value in enumerate(values):self.variables.setItem(row,column,QTableWidgetItem(value))
        self.variables.item(row,0).setFlags(self.variables.item(row,0).flags()&~Qt.ItemIsEditable)
    def current_design(self):
        """The design a run starts from: the document, while this page's document is active."""
        return self.window.p if self.document_id==self.window.session.identity else self.project
    def range_span(self,p,ref,value):
        """Half-width of a radius or spacing input's bounds from the search range, else None."""
        surface=next((s for s in p.surfaces if s.uid==ref.get('surface_uid')),None)
        if ref.get('property') not in ('radius','thickness') or surface is None or not value:return None
        key='radius_fraction' if ref['property']=='radius' else 'air_gap_fraction' if surface.material=='Air' else 'glass_thickness_fraction'
        return max(abs(value)*self.range_fields[key].value()/100,1e-4)
    def apply_search_range(self):
        """Bounds of radius and spacing inputs: the current value ± the search range."""
        from ..jitter_registry import get_value
        p=self.current_design();changed=0
        for row,ref in enumerate(self.references):
            try:value=float(get_value(p,ref))
            except (ValueError,StopIteration,KeyError,IndexError,TypeError):continue
            span=self.range_span(p,ref,value)
            if span is None:continue
            self.variables.item(row,1).setText(repr(value-span));self.variables.item(row,2).setText(repr(value+span));changed+=1
        self.status.setText(f'Search range applied to {changed} radius and spacing inputs.')
    def reach_summary(self,result):
        """The largest change in the candidate and how many inputs ended at a bound."""
        from ..jitter_search import active_variables
        from ..jitter_registry import get_value
        if not self.request:return ''
        candidate=result.candidate();base=self.request.project()
        # Structural runs add inputs for inserted surfaces and drop removed ones.
        variables=[v for v in active_variables(candidate,self.request.settings,{s.uid for s in base.surfaces}) if not v.get('choices')]
        if not variables:return ''
        largest=None
        for v in variables:
            try:value=get_value(candidate,v['reference'])
            except (ValueError,StopIteration,KeyError,IndexError):continue
            try:start=float(get_value(base,v['reference']))
            except (ValueError,StopIteration,KeyError,IndexError,TypeError):continue  # an inserted surface has no starting value
            # Changes are compared as fractions of each input's range, so inputs that start
            # at zero, such as decenters and asphere terms, count as well.
            span=float(v['upper'])-float(v['lower'])
            share=(value-start)/span if span else 0.
            if largest is None or abs(share)>abs(largest[0]):largest=(share,v['reference'],start,value)
        bound=outside=0
        for v in variables:
            try:value=float(get_value(candidate,v['reference']))
            except (ValueError,StopIteration,KeyError,IndexError,TypeError):continue
            span=float(v['upper'])-float(v['lower']);tolerance=abs(span)*1e-3  # relative: asphere terms can span 1e-35
            if value<float(v['lower'])-tolerance or value>float(v['upper'])+tolerance:outside+=1
            elif min(abs(value-float(v['lower'])),abs(value-float(v['upper'])))<=tolerance:bound+=1
        text=''
        if largest is not None and largest[0]:
            share,ref,start,value=largest;entry=next((e for e in self.catalog if e['reference']==ref),None)
            amount=f'{100*(value-start)/abs(start):+.1f}%' if start else f'{value-start:+.4g}'
            text=f'Largest change: {entry["label"] if entry else "an input"} {amount}, {100*abs(share):.0f}% of its range. '
        if bound:text+=f'{bound} of {len(variables)} inputs ended at a bound of their range; widen Search range under Allowed changes to search further.'
        else:text+='No input reached a bound of its range.'
        if outside:text+=(' 1 input lies outside its bounds' if outside==1 else f' {outside} inputs lie outside their bounds')+'; reset them with Apply to radii and spacings.'
        return text
    def add_selection(self):
        """Radius and following gap of every surface selected in the Layout."""
        w=self.window;uids={w.p.surfaces[i].uid for i in w.lens_view.selection if 0<=i<len(w.p.surfaces)}
        added=0
        for index in range(self.variable_picker.count()):
            entry=self.variable_picker.itemData(index)
            ref=(entry or {}).get('reference',{})
            if entry and entry['independent'] and ref.get('surface_uid') in uids and ref.get('property') in ('radius','curvature','thickness') and 'axis' not in ref and ref not in self.references:
                # Radius and curvature are aliases of one input: only one of them is added.
                if ref.get('property') in ('radius','curvature') and any(r.get('surface_uid')==ref['surface_uid'] and r.get('property') in ('radius','curvature') for r in self.references):continue
                self.variable_picker.setCurrentIndex(index);before=len(self.references);self.add_variable();added+=len(self.references)>before
        self.status.setText(f'Added {added} input{"s" if added!=1 else ""} from the selection.' if added else 'Select surfaces in the Layout first; their radius and following gap are added.')
    def add_variable(self):
        entry=self.variable_picker.currentData()
        if not entry or not entry['independent'] or entry['reference'] in self.references:return
        ref=entry['reference']
        if ref['property'] in ('sensor_distance','sensor_offset') and self.focus_policy.currentData()=='fixed_sensor':self.status.setText('Choose Permit sensor compensation before varying a sensor input.');return
        if entry.get('choices'):variable={'reference':ref,'choices':entry['choices']}
        else:
            from ..jitter_registry import get_value
            p=self.current_design()
            try:value=float(get_value(p,ref))
            except (ValueError,StopIteration,KeyError,IndexError,TypeError):value=float(entry['value'])
            span=self.range_span(p,ref,value) or max(abs(value)*.1,1e-6);variable={'reference':ref,'lower':value-span,'upper':value+span}
        self.append_variable(variable)
    def remove_variable(self):
        for row in sorted({index.row() for index in self.variables.selectedIndexes()} or {self.variables.currentRow()},reverse=True):
            if row>=0:self.variables.removeRow(row);self.references.pop(row)
    def build_conditions(self):
        form=QFormLayout();self.condition_tab.addLayout(form);self.condition_fields={}
        distance='infinity' if self.project.analysis.get('conjugate')=='infinity' else self.project.preview['distance']
        defaults={'fields':[[0,0],[5,0],[0,5]],'wavelengths':self.project.wavelengths,'distances':[distance],'zooms':[self.project.zoom],'source_directions':[[self.project.preview.get('light_x',.1),self.project.preview.get('light_y',.05)]],'controls':{}}
        labels={'fields':'Fields X, Y (°)','wavelengths':'Wavelengths (µm)','distances':'Subject distances (mm)','zooms':'Zoom positions','source_directions':'Light directions X, Y (slope)','controls':'Mechanism controls'}
        placeholders={'fields':'X, Y; X, Y','distances':'Values, or infinity','source_directions':'X, Y; X, Y','controls':'name: value, value; name: value'}
        for key,value in defaults.items():
            edit=QLineEdit();edit.setPlaceholderText(placeholders.get(key,'Values separated by commas'));self.condition_fields[key]=edit;form.addRow(labels[key],edit);self.set_condition(key,value)
        note=QLabel('Every combination of these conditions is evaluated. Keep both field axes for rotated or anamorphic designs. Conditions here do not change the document scene or exposure.');note.setWordWrap(True);self.condition_tab.addWidget(note)
        self.condition_tab.addStretch()
    def set_condition(self,key,value):
        from .goal_conditions import format_controls,format_numbers,format_pairs
        self.condition_fields[key].setText(format_pairs(value) if key in ('fields','source_directions') else format_controls(value) if key=='controls' else format_numbers(value))
    def conditions(self):
        from .goal_conditions import parse_controls,parse_numbers,parse_pairs
        names={'fields':'Fields','wavelengths':'Wavelengths','distances':'Subject distances','zooms':'Zoom positions','source_directions':'Light directions'}
        return {key:parse_pairs(edit.text(),names[key]) if key in ('fields','source_directions') else parse_controls(edit.text()) if key=='controls' else parse_numbers(edit.text(),names[key]) for key,edit in self.condition_fields.items()}
    def build_constraints(self):
        form=QFormLayout();self.constraint_tab.addLayout(form);self.constraint_controls={};self.geometry=QCheckBox('Check geometry and manufacturing limits');self.geometry.setChecked(True);form.addRow(self.geometry)
        for key,label,value in [('min_throughput','Minimum geometric pupil throughput',.05),('min_edge_thickness_mm','Minimum glass edge thickness (mm)',.5),('min_air_gap_mm','Minimum air clearance (mm)',.05),('max_surface_slope','Maximum surface slope',1.),('max_asphere_departure_mm','Maximum asphere departure (mm)',.05)]:
            spin=numeric(0,1 if key=='min_throughput' else 1e6,'',step=.01);spin.setValue(value);self.constraint_controls[key]=spin;form.addRow(label,spin)
            if key=='max_surface_slope':self.slope_note=QLabel();self.slope_note.setWordWrap(True);self.slope_note.hide();form.addRow('',self.slope_note)
        self.search_grid=QSpinBox();self.search_grid.setRange(3,65);self.search_grid.setValue(11);form.addRow('Search pupil grid',self.search_grid)
        self.validation_grid=QSpinBox();self.validation_grid.setRange(3,129);self.validation_grid.setValue(31);form.addRow('Validation pupil grid',self.validation_grid)
        self.guidance=QCheckBox('Use the built-in guidance model where it is qualified');self.guidance.setChecked(True);form.addRow(self.guidance)
        self.experimental=QCheckBox('Allow the experimental guidance model');form.addRow(self.experimental)
        self.local_models=QCheckBox('Learn from measurements during the run');self.local_models.setToolTip('Fit local Gaussian process models within bounded trust regions. Physical measurements still determine which candidates are accepted.');self.local_models.setChecked(True);form.addRow(self.local_models)
        self.local_learning=QCheckBox('Reuse measurements from earlier compatible runs');self.local_learning.setChecked(True);form.addRow(self.local_learning)
        note=QLabel('At least 20% of proposals always come from ordinary random exploration. Guidance models only rank proposals; the physical simulation decides which candidates are accepted. A metric is unavailable when its wave or image sampling is too coarse.');note.setWordWrap(True);self.constraint_tab.addWidget(note)
        self.constraint_tab.addStretch()
    def build_results(self):
        self.results=QTableWidget(0,5);self.results.setHorizontalHeaderLabels(['Evaluation','Merit','Best merit','Method / result','Seconds']);self.results.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.results.verticalHeader().hide()
        self.results.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        for column,width in enumerate((82,86,86,215,80)):self.results.setColumnWidth(column,width)
        self.results.horizontalHeader().setStretchLastSection(True)
        self.candidates=QComboBox();self.candidates.setAccessibleName('Jitter candidate');self.candidates.setToolTip('The best candidate, then Pareto alternatives: designs that trade one goal against another. Only the best verified candidate can be applied.');self.candidates.addItem('No candidate yet');self.candidates.currentIndexChanged.connect(self.select_candidate);self.results_tab.addWidget(self.candidates)
        from .kit import flow_row
        self.apply_button=QPushButton('Apply verified candidate');self.apply_button.setToolTip('Replace the current design with the independently verified candidate in one Undo step.');self.apply_button.clicked.connect(self.apply_candidate)
        self.compare_button=QPushButton('Compare candidate');self.compare_button.clicked.connect(self.compare)
        self.continue_button=QPushButton('Use as new start');self.continue_button.setToolTip('Open the selected candidate in a new document with these settings. Choose a fresh budget, then Start new run. New validation is required.');self.continue_button.clicked.connect(self.continue_candidate)
        self.export_button=QPushButton('Export results…');self.export_button.clicked.connect(self.export)
        for button in (self.apply_button,self.compare_button,self.continue_button,self.export_button):button.setEnabled(False);button.setAutoDefault(False)
        self.results_tab.addWidget(flow_row(self.apply_button,self.compare_button,self.continue_button,self.export_button))
        self.result_tabs=QTabWidget();self.results_tab.addWidget(self.result_tabs,1)
        self.result_tabs.addTab(self.results,'Search history')
        self.objective_table=QTableWidget(0,5)
        self.objective_table.setHorizontalHeaderLabels(['Goal','Start','Result','Units','Error / tolerance'])
        configure_table(self.objective_table,readonly=True)
        self.objective_table.verticalHeader().hide()
        self.objective_table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.objective_table.setAccessibleName('Measured objectives')
        self.objective_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.result_tabs.addTab(self.objective_table,'Measured objectives')
        validation=QWidget();layout=QVBoxLayout(validation)
        self.reach_note=QLabel();self.reach_note.setWordWrap(True);layout.addWidget(self.reach_note)
        self.validation_note=QLabel();self.validation_note.setWordWrap(True);self.validation_note.setTextInteractionFlags(Qt.TextSelectableByMouse|Qt.TextSelectableByKeyboard);layout.addWidget(self.validation_note)
        self.details=QPlainTextEdit();self.details.setReadOnly(True);layout.addWidget(self.details,1);self.result_tabs.addTab(validation,'Validation and provenance')
    def settings(self,*,reveal=False):
        def read(table,row,column,parse=float):
            try:
                value=parse(table.item(row,column).text())
                if parse is float and not math.isfinite(value):raise ValueError
                if parse is json.loads and (not isinstance(value,list) or not value):raise ValueError
                return value
            except (ValueError,TypeError):
                if reveal:
                    self.tabs.setCurrentIndex(0 if table is self.goals else 1)
                    table.setCurrentCell(row,column)
                    table.scrollToItem(table.item(row,column))
                    table.setFocus()
                    self.tabs.currentWidget().ensureWidgetVisible(table)
                field=table.horizontalHeaderItem(column).text().lower()
                expected='a finite number' if parse is float else 'a list in square brackets'
                raise ValueError(f'Enter {expected} for {field} in row {row+1}.') from None
        goals=[]
        for row,options in enumerate(self.goal_options):
            goal={**options,'relation':self.goals.cellWidget(row,2).currentData(),'tolerance':read(self.goals,row,3),'weight':read(self.goals,row,4),'reduction':self.goals.cellWidget(row,5).currentData()}
            if goal['relation']=='range':goal['limits']=read(self.goals,row,1,json.loads);goal.pop('target',None);goal['relation']='equal'
            else:goal['target']=read(self.goals,row,1);goal.pop('limits',None)
            goals.append(goal)
        selected=[]
        for row,ref in enumerate(self.references):
            v={'reference':ref}
            if ref['property']=='material':v['choices']=read(self.variables,row,1,json.loads)
            else:v.update(lower=read(self.variables,row,1),upper=read(self.variables,row,2))
            selected.append(v)
        protected=[self.protected.item(i).data(Qt.UserRole) for i in range(self.protected.count()) if self.protected.item(i).checkState()==Qt.Checked]
        # A Custom budget stores its own evaluations and time; the preset name only fills missing values.
        return {'preset':self.preset.currentText() if self.preset.currentText() in PRESETS else 'Balanced','evaluations':self.evaluations.value(),'seconds':self.seconds.value(),'seed':self.seed.value(),'variables':selected,'goals':goals,
                **{key:spin.value()/100 for key,spin in self.range_fields.items()},
                'focus_policy':self.focus_policy.currentData(),'focus_groups':[self.focus_groups.item(i).data(Qt.UserRole) for i in range(self.focus_groups.count()) if self.focus_groups.item(i).checkState()==Qt.Checked],
                'conditions':self.conditions(),'sample_grid':self.search_grid.value(),'validation_grid':self.validation_grid.value(),
                'guidance':self.guidance.isChecked(),'experimental_guidance':self.experimental.isChecked(),'local_models':self.local_models.isChecked(),'local_learning':self.local_learning.isChecked(),
                'constraints':{'geometry':self.geometry.isChecked(),**{key:spin.value() for key,spin in self.constraint_controls.items()}},
                'structure':{'enabled':self.structural.isChecked(),**{key:box.isChecked() for key,box in self.structural_operations.items()},'surface_types':[key for key,box in self.surface_types.items() if box.isChecked()],
                             'max_elements':self.max_elements.value(),'max_aspheres':self.max_aspheres.value(),'protected_uids':[value for key,value in protected if key=='uid'],'protected_assemblies':[value for key,value in protected if key=='assembly'],'new_surface_variables':copy.deepcopy(self.new_surface_variables)}}
    def load_settings(self,settings):
        for key,spin in getattr(self,'range_fields',{}).items():
            if key in settings:spin.setValue(100*float(settings[key]))
        self.goals.setRowCount(0);self.goal_options=[]
        for goal in settings.get('goals',[]):self.append_goal(goal)
        self.variables.setRowCount(0);self.references=[]
        for variable in settings.get('variables',[]):self.append_variable(variable)
        self.preset.setCurrentText(settings.get('preset','Balanced'));self.evaluations.setValue(settings.get('evaluations',256));self.seconds.setValue(settings.get('seconds',60));self.seed.setValue(settings.get('seed',42))
        for key,edit in self.condition_fields.items():
            if key in settings.get('conditions',{}):self.set_condition(key,settings['conditions'][key])
        self.focus_policy.setCurrentIndex(max(0,self.focus_policy.findData(settings.get('focus_policy','fixed_sensor'))))
        for i in range(self.focus_groups.count()):self.focus_groups.item(i).setCheckState(Qt.Checked if self.focus_groups.item(i).data(Qt.UserRole) in settings.get('focus_groups',[]) else Qt.Unchecked)
        structure=settings.get('structure',{});self.structural.setChecked(structure.get('enabled',False))
        self.new_surface_variables=copy.deepcopy(structure.get('new_surface_variables',self.new_surface_variables))
        for key,box in self.structural_operations.items():box.setChecked(structure.get(key,False))
        for key,box in self.surface_types.items():box.setChecked(key in structure.get('surface_types',[]))
        self.max_elements.setValue(structure.get('max_elements',16));self.max_aspheres.setValue(structure.get('max_aspheres',8))
        for i in range(self.protected.count()):
            kind,value=self.protected.item(i).data(Qt.UserRole);self.protected.item(i).setCheckState(Qt.Checked if value in structure.get('protected_assemblies' if kind=='assembly' else 'protected_uids',[]) else Qt.Unchecked)
        for key,spin in self.constraint_controls.items():spin.setValue(settings.get('constraints',{}).get(key,spin.value()))
        self.geometry.setChecked(settings.get('constraints',{}).get('geometry',True));self.search_grid.setValue(settings.get('sample_grid',11));self.validation_grid.setValue(settings.get('validation_grid',31))
        self.guidance.setChecked(settings.get('guidance',True));self.experimental.setChecked(settings.get('experimental_guidance',False));self.local_models.setChecked(settings.get('local_models',True))
        self.local_learning.setChecked(settings.get('local_learning',True))
    def current(self):return self.snapshot and self.snapshot.session_id==self.window.session.identity and self.snapshot.revision==self.window.session.revision
    def fresh(self):
        """The verified run still describes the current design and these settings."""
        if not self.current() or not getattr(self,'request',None):return False
        # Both sides are read back from these controls, so defaults filled in on loading compare equal.
        verified=getattr(self,'verified_settings',None)
        if verified is None:return True
        try:return self.settings()==verified
        except (ValueError,TypeError,KeyError):return False
    def document_changed(self):
        # An edit after the run makes its candidate stale; Apply waits for a new run.
        # An applied candidate keeps its Undo hint, and a paused run can still resume from its checkpoint.
        if self.result and not self.current() and not self.jobs.pending and self.run_state not in ('applied','paused','stale'):
            self.set_run_state('stale','Design changed since this run','The design changed after this run. Run again to verify a candidate.','Start new run uses the current document. Use as new start opens the saved candidate separately.')
        self.update_run_actions()
    def start(self,checked=False,resume=None,checkpoint_path=None):
        if self.jobs.pending:return
        try:
            if self.document_id!=self.window.session.identity:raise ValueError('Activate this workbench’s document before running it')
            snapshot=self.window.session.snapshot();p=snapshot.project()
            if resume is not None:
                request=JitterRequest.from_dict(resume['request'])
                if json.loads(request.source_project_json)!=p.to_dict():raise ValueError('The document differs from the saved checkpoint. Open the original project before resuming.')
                settings=request.settings;self.load_settings(settings)
            else:
                settings=self.settings(reveal=True);request=JitterRequest.create(p,settings)
            self.request=request;self.snapshot=snapshot
            if getattr(self,'offered',None) is not None and self.window.candidate is self.offered:
                self.window.candidate=None
            self.offered=None
            self.verified_settings=self.settings()
            self.result=None;self.saved_run=None;self.resume_problem='';self.pause_requested=False
            self._report_source=self._run_report=None
            self.result_tabs.setCurrentIndex(0)
            self.results.setRowCount(0);self.objective_table.setRowCount(0);self.details.clear();self.reach_note.clear();self.validation_note.clear()
            self.candidates.blockSignals(True);self.candidates.clear();self.candidates.addItem('No candidate yet');self.candidates.blockSignals(False)
            self.progress_bar.setRange(0,settings['evaluations']);self.progress_bar.setValue(resume.get('evaluations',0) if resume else 0)
            from ..runtime import user_directory
            self.checkpoint=Path(checkpoint_path) if checkpoint_path else user_directory()/'jitter-checkpoints'/(uuid.uuid4().hex+'.json');request=self.request
            from ..jitter_search import run
            self.set_run_state('running','Resuming run' if resume else 'Running',f'Running revision {self.snapshot.revision} · independent validation is included in the budget.','Pause run saves a checkpoint. Start and Resume are unavailable until this run stops.');self.tabs.setCurrentIndex(4)
            report=self.jobs.progress_callback(self.snapshot.revision,'jitter9')
            self.jobs.submit(self.snapshot.revision,'jitter9',lambda cancel:run(request,cancel,report,checkpoint=resume,checkpoint_path=self.checkpoint))
            self.update_run_actions()
        except (ValueError,TypeError,KeyError,OSError) as error:
            self.set_run_state('invalid','Could not start run',str(error),'Check the message above, correct the setup, then choose Start new run. Your document has not changed.')
    def progress(self,revision,kind,message):
        if self.run_state=='pausing':return
        self.status.setText(message)
        try:
            count=int(message.split(';')[0].split()[-1])
            self.progress_bar.setValue(count)
        except (ValueError,IndexError):return
        # Show sampled updates until the full evaluation history arrives.
        if self.run_state not in ('running','resuming'):return
        row=self.results.rowCount()
        self.results.insertRow(row)
        search='search merit' in message
        self.results.setItem(row,0,QTableWidgetItem(str(count)))
        if 'merit ' in message:
            self.results.setItem(row,2 if search else 1,QTableWidgetItem(message.rsplit(' ',1)[-1]))
        self.results.setItem(row,3,QTableWidgetItem('Search' if search else 'CPU check' if 'merit ' in message else 'CPU check did not converge'))
        self.results.scrollToBottom()
    def job_done(self,revision,kind,result):
        from .activity import notify_finished
        self.result=result;report=self.run_report;self.results.setRowCount(len(report["history"]))
        for row,entry in enumerate(report['history']):
            for column,value in enumerate([entry['evaluation'],entry.get('merit','unavailable'),entry.get('best_merit'),entry.get('reason',entry['method']),round(entry['seconds'],4)]):
                item=QTableWidgetItem(format(value,'.8g') if isinstance(value,float) else str(value));item.setToolTip(str(value));self.results.setItem(row,column,item)
        paused=self.pause_requested or report['status']=='cancelled'
        if report['status']=='no_feasible_candidate':
            candidate_label='Starting design · no feasible candidate';outcome=report.get('final_validation',{}).get('reason') or (report['rejections'][-1]['reason'] if report['rejections'] else 'No candidate met the selected conditions and constraints.')
        elif not report['apply_allowed']:
            candidate_label='Candidate awaiting validation';outcome=report.get('final_validation',{}).get('reason') or 'application disabled; inspect validation'
        elif report.get('final_validation',{}).get('improvement_verified'):
            candidate_label='Best independently verified candidate';outcome='improvement verified'
        else:
            candidate_label='Verified starting design';outcome='no verified improvement; starting design retained'
        self.candidates.blockSignals(True);self.candidates.clear();self.candidates.addItem(candidate_label)
        for i,candidate in enumerate(report['pareto_candidates']):self.candidates.addItem(f'Pareto {i+1} · merit {candidate["merit"]:.6g} · '+('verified' if candidate['verified'] else 'comparison only'))
        self.candidates.blockSignals(False);self.select_candidate(0);self.progress_bar.setValue(report['evaluations'])
        self.validation_note.setText(report.get('final_validation',{}).get('reason',''))
        try:self.reach_note.setText(self.reach_summary(result))
        except (ValueError,KeyError,TypeError):self.reach_note.setText('')
        self.refresh_checkpoint()
        summary=f'{report["evaluations"]} evaluations · {report["elapsed_seconds"]:.2f} s · '+outcome
        if report['apply_allowed'] and report.get('initial_verified_merit') is not None and report.get('verified_merit') is not None:
            summary+=f' · CPU merit {report["initial_verified_merit"]:.6g} → {report["verified_merit"]:.6g}'
            self.result_tabs.setCurrentWidget(self.objective_table)
            if self.fresh() and not paused and report['final_validation'].get('improvement_verified'):
                self.window.candidate=self.offered=(result.candidate(),report)
        if paused:
            self.set_run_state('paused','Run paused',summary,self.recovery_hint())
        elif report['status']=='no_feasible_candidate':
            self.set_run_state('no_candidate','No feasible candidate',summary,'Review the rejected measurements in Run results. Adjust the setup, then choose Start new run.')
        elif not report['apply_allowed']:
            hint=self.recovery_hint() if self.saved_run is not None and not self.resume_problem else 'Apply is unavailable until validation passes. Use as new start opens the candidate for a fresh run and validation.'
            self.set_run_state('unverified','Validation incomplete',summary,hint)
        else:
            title='Finished · improvement verified' if report.get('final_validation',{}).get('improvement_verified') else 'Finished · no verified improvement'
            hint='Compare the result, then Apply verified candidate to update your document.' if report.get('final_validation',{}).get('improvement_verified') else 'The starting design was retained. Use as new start to explore further with a fresh budget.'
            self.set_run_state('completed',title,summary,hint)
        notify_finished(self,self.run_title.text())
        from ..storage import atomic_json
        from ..runtime import user_directory
        # A finished run stays usable when its copy for Saved runs cannot be written.
        try:directory=user_directory()/'jitter-results';directory.mkdir(parents=True,exist_ok=True);atomic_json(directory/((self.checkpoint.stem if self.checkpoint else self.request.request_id)+'.json'),result.to_dict(),indent=2)
        except OSError as error:self.status.setText(self.status.text()+' · Not added to Saved runs: '+str(error)+'. Use Export results to keep it.')
    def discarded(self,revision,kind,result):
        # A cancelled run can still deliver a finished result; a failure message is not one.
        if kind=='jitter9' and result is not None and hasattr(result,'report'):self.job_done(revision,kind,result)
    def finished_job(self,identity,revision,kind,status):
        if kind!='jitter9':return
        if status=='cancelled':
            self.pause_requested=True;self.refresh_checkpoint()
            self.set_run_state('paused','Run paused','Progress saved.' if self.saved_run else 'The run stopped before a checkpoint was saved.',self.recovery_hint())
        self.update_run_actions()
    def failed(self,revision,kind,error):
        from .activity import notify_finished
        self.refresh_checkpoint()
        self.set_run_state('failed','Run failed','Jitter search failed: '+str(error),self.recovery_hint()+' Your document has not changed.')
        notify_finished(self,'Jitter search failed')
    def select_candidate(self,index):
        if not self.result:return
        report=self.run_report
        info={'objectives':report['objectives'],'validation':report['final_validation'],'verified_progress':report.get('verified_progress',[]),'model':report['model_provenance'],
              'acquisition_seconds':report.get('acquisition_seconds',0.),'abstentions':report.get('guidance_abstentions',{}),'local_learning':report.get('local_learning',{}),'rejections':report['rejections'][-8:]} if index==0 else report['pareto_candidates'][index-1]
        # Only the primary candidate and incumbent share the final CPU grid.
        incumbent=report['final_validation'].get('incumbent',{}).get('objectives',[]) if index==0 and report['apply_allowed'] else []
        self.objective_table.setColumnHidden(1,not incumbent)
        self.objective_table.setRowCount(len(info['objectives']))
        for row,objective in enumerate(info['objectives']):
            start=incumbent[row]['value'] if row<len(incumbent) else ''
            for column,value in enumerate([GOALS[objective['type']]['label'],start,objective['value'],objective['units'],objective['normalized_error']]):
                item=QTableWidgetItem(format(value,'.6g') if isinstance(value,float) else str(value));item.setToolTip(str(value));self.objective_table.setItem(row,column,item)
        self.objective_table.resizeColumnsToContents()
        self.fit_controls()
        self.details.setPlainText(json.dumps(info,indent=2));self.update_run_actions()
    def candidate(self):
        if not self.result:return None
        if self.candidates.currentIndex()==0:return self.result.candidate()
        from ..model import Project
        return Project.from_dict(self.run_report['pareto_candidates'][self.candidates.currentIndex()-1]['project'])
    def apply_candidate(self):
        if self.jobs.pending or self.pause_requested:return
        if not self.current() or not self.result or not self.run_report['apply_allowed'] or self.candidates.currentIndex()!=0:self.status.setText('Recalculate the current document and select the verified candidate before applying.');self.apply_button.setEnabled(False);return
        if not self.fresh():self.status.setText('Goals, inputs or bounds changed after this run. Run again to verify a candidate with these settings.');self.apply_button.setEnabled(False);return
        candidate=self.result.candidate();candidate.jitter['workbench']=self.settings();self.window.commit(candidate)
        self.set_run_state('applied','Candidate applied','Candidate applied in one Undo step.','Use Undo to restore the previous design, or Start new run to optimize the updated document.')
    def compare(self):
        if not self.current() or not self.result:self.status.setText('The document changed; rerun before comparing.');return
        self.window.candidate=self.offered=(self.candidate(),self.run_report);self.window.compare_designs()
    def resume(self):
        if self.jobs.pending:return
        from ..runtime import user_directory
        from .jitter_saved import SavedRunsDialog
        from .dialogs import delete_dialog
        dialog=SavedRunsDialog(self,user_directory())
        try:
            if dialog.exec()!=QDialog.Accepted:return
            if dialog.action=='resume':self.resume_saved_run(dialog.selected_run)
            elif dialog.action=='start':self.open_candidate_start(dialog.selected_candidate,dialog.selected_run.settings,dialog.selected_run.request.get('request_id',''),dialog.selected_run.request.get('project'))
        finally:delete_dialog(dialog)
    def continue_candidate(self):
        if self.jobs.pending:return
        if not self.result:return
        index=self.candidates.currentIndex();report=self.run_report
        candidate={'project':self.candidate().to_dict(),'verified':bool(report['apply_allowed']) if index==0 else bool(report['pareto_candidates'][index-1].get('verified'))}
        try:self.open_candidate_start(candidate,self.settings(),self.request.request_id,json.loads(self.request.project_json))
        except (ValueError,TypeError,KeyError,OSError) as error:self.status.setText(str(error))
    def open_candidate_start(self,candidate,settings,request_id='',source_project=None):
        if self.jobs.pending:return
        try:
            from ..model import Project
            from ..jitter_search import active_variables
            project=Project.from_dict(candidate['project']);settings=copy.deepcopy(settings)
            if settings:
                original_uids={s['uid'] for s in source_project['surfaces']} if source_project else {s.uid for s in project.surfaces}
                settings['variables']=active_variables(project,settings,original_uids)
                structure=settings.get('structure',{})
                structure['protected_uids']=[uid for uid in structure.get('protected_uids',[]) if uid in {s.uid for s in project.surfaces}]
                structure['protected_assemblies']=[name for name in structure.get('protected_assemblies',[]) if name in {a['name'] for a in project.assemblies}]
                settings=JitterRequest.create(project,settings).settings
            else:settings=JitterRequest.create(project).settings
            project.jitter['workbench']=settings
            if not project.name.endswith(' · Jitter start'):project.name+=' · Jitter start'
            state='Previously verified' if candidate.get('verified') else 'Unverified'
            project.provenance['jitter_start']=state+' candidate from Jitter request '+request_id+'. New measurements are required.'
            self.window.documents.add(project,dirty=True)
            page=self.window.open_optimizer('Jitter search')
            self.window.jitter_workbench=page
            page.set_run_state('ready','Ready for a new run',state+' candidate opened as a new starting design. Choose a budget, then Start new run.','This is a new run with fresh validation. The original document is preserved.')
        except (ValueError,TypeError,KeyError,OSError) as error:self.status.setText('Could not open this candidate: '+str(error))
    def resume_saved_run(self,saved):
        if self.jobs.pending:return
        try:
            problem=saved.resume_problem()
            if problem:raise ValueError(problem)
            request=JitterRequest.from_dict(saved.request)
            from ..model import Project
            project=Project.from_dict(json.loads(request.source_project_json))
            if self.document_id!=self.window.session.identity or project.to_dict()!=self.window.p.to_dict():
                self.window.documents.add(project,dirty=True);page=self.window.open_optimizer('Jitter search')
            else:page=self
            self.window.jitter_workbench=page
            # A resumed result keeps its execution's file name, so Saved runs lists it once.
            path=saved.path if 'report' not in saved.data else saved.path.parent.parent/'jitter-checkpoints'/saved.path.name if saved.path.parent.name=='jitter-results' else None
            page.start(resume=saved.checkpoint,checkpoint_path=path)
        except (ValueError,TypeError,KeyError,OSError) as error:self.status.setText('Could not resume this run: '+str(error))
    def save_settings(self):
        try:
            if self.document_id!=self.window.session.identity:raise ValueError('Activate this workbench’s document before saving settings')
            settings=self.settings();JitterRequest.create(self.window.p,settings);p=self.window.p.clone();p.jitter['workbench']=settings;self.window.commit(p);self.apply_button.setEnabled(False);self.status.setText('Optimizer settings saved in the document. Undo restores the previous settings.')
        except (ValueError,TypeError,KeyError) as error:self.status.setText(str(error))
    def save_preset(self):
        path,_=QFileDialog.getSaveFileName(self,'Save optimizer preset','jitter-preset.json','JSON (*.json)')
        if path:
            try:
                from ..storage import atomic_json
                settings=self.settings();JitterRequest.create(self.window.p,settings);atomic_json(path,settings,indent=2)
            except (ValueError,TypeError) as error:self.status.setText(str(error))
    def load_preset(self):
        path,_=QFileDialog.getOpenFileName(self,'Load optimizer preset','','JSON (*.json)')
        if path:
            try:self.load_settings(json.loads(Path(path).read_text(encoding='utf-8')))
            except (ValueError,OSError,KeyError,TypeError) as error:self.status.setText(str(error))
    def export(self):
        if not self.result:return
        path,_=QFileDialog.getSaveFileName(self,'Export measured optimizer results','jitter-results.json','JSON (*.json)')
        if path:
            from ..storage import atomic_json
            atomic_json(path,self.result.to_dict(),indent=2)
    def help(self):
        from .help import show_help
        show_help(self,('jitter_goals','jitter_variables','jitter_conditions','jitter_constraints','jitter_results')[self.tabs.currentIndex()])
    def explain_message(self):
        from .help import show_message_help
        return show_message_help(self,self.status.text())
    def closeEvent(self,event):self.jobs.cancel();event.accept()


def show(window):
    if not hasattr(window,'jitter_workbench') or window.jitter_workbench.document_id!=window.session.identity:window.jitter_workbench=JitterWorkbench(window)
    window.jitter_workbench.show();window.jitter_workbench.raise_()
