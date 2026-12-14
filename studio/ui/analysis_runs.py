"""Browse immutable runs, compare and export data, and launch batch manifests."""
import json
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QPlainTextEdit,QPushButton,QLineEdit,QFileDialog,QAbstractItemView
from .data_table import DataTable
from ..jobs import Jobs


COLUMNS = ['Created', 'Analysis', 'Device', 'Status', 'Run ID']


def local_time(stamp):
    """A saved UTC time shown in local time to the second."""
    from datetime import datetime
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime('%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError):
        return stamp or ''


def run_status(entry):
    """Completion and, when reported, whether the sampling checks passed."""
    status = {'done': 'Complete', 'cancelled': 'Cancelled', 'failed': 'Failed'}.get(entry['completion'], str(entry['completion']).capitalize())
    if entry['qualified'] is True:
        return status + ' · checks passed'
    if entry['qualified'] is False:
        return status + ' · checks not passed'
    return status


class RunLibrary(QDialog):
    def __init__(self,parent):
        super().__init__(parent);self.window=parent;self.setWindowTitle('Reproducible analysis runs');self.resize(1100,760);layout=QVBoxLayout(self)
        self.jobs=Jobs(self.job_finished,self.failed)
        self.finished.connect(lambda _code:self.jobs.cancel())
        if parent is not None:parent.aux_jobs.append(self.jobs)
        self.generation=0;self.entries=[];self.records=[];self.loaded=None
        self.filter=QLineEdit();self.filter.setPlaceholderText('Search analysis, date, backend or run ID');layout.addWidget(self.filter)
        self.filter.setClearButtonEnabled(True)
        self.filter.setAccessibleName('Search saved runs')
        self.table=DataTable(COLUMNS);self.table.setSelectionBehavior(QAbstractItemView.SelectRows);self.table.setSelectionMode(QAbstractItemView.ExtendedSelection);self.table.setEditTriggers(QAbstractItemView.NoEditTriggers);layout.addWidget(self.table)
        self.text=QPlainTextEdit();self.text.setReadOnly(True);self.text.setMaximumHeight(64);layout.addWidget(self.text)
        from .json_tree import JsonTree
        self.tree=JsonTree();layout.addWidget(self.tree,1);row=QHBoxLayout();layout.addLayout(row)
        self.actions_by_name = {}
        for label,fn in [('Refresh',self.refresh),('Export JSON',lambda:self.export(False)),('Export CSV',lambda:self.export(True)),('Compare selected runs',self.compare),('Run batch from file…',self.batch)]:
            button=QPushButton(label);button.clicked.connect(fn);row.addWidget(button)
            self.actions_by_name[label] = button
        self.search_timer=QTimer(self);self.search_timer.setSingleShot(True);self.search_timer.setInterval(150);self.search_timer.timeout.connect(self.apply_filter)
        self.filter.textChanged.connect(self.schedule_filter)
        self.table.selectionModel().selectionChanged.connect(self.inspect)
        self.refresh()

    def schedule_filter(self):
        self.table.clearSelection()
        self.reset_details()
        self.text.setPlainText('Searching saved runs…')
        self.search_timer.start()

    def refresh(self):
        from ..runtime import user_directory
        from ..services.run_index import scan_runs
        self.reset_details()
        self.generation+=1;root=user_directory()/'analysis-runs';self.text.setPlainText('Indexing saved runs…')
        self.jobs.submit(self.generation,'index',lambda cancel:scan_runs(root,cancel))

    def reset_details(self, rows=()):
        # Cancellation also suppresses delivery of a result already queued in Qt.
        self.jobs.cancel('inspect')
        self.jobs.cancel('compare')
        self.loaded = None
        self.tree.clear()
        readable = all(not row['error'] for row in rows)
        for name in ('Export JSON', 'Export CSV'):
            self.actions_by_name[name].setEnabled(readable and len(rows) == 1)
        self.actions_by_name['Compare selected runs'].setEnabled(readable and len(rows) == 2)

    def selection_hint(self):
        if self.records:
            count = len(self.records)
            damaged = sum(bool(row['error']) for row in self.records)
            note = f'{count} run' + ('s' if count != 1 else '')
            if damaged:
                note += f' · {damaged} unreadable'
            return note + '. Select one to inspect or export. Ctrl-click a second run to compare.'
        if self.filter.text().strip():
            return 'No matching runs. Clear the search or try a shorter name.'
        return 'No saved runs yet. Run an analysis in Analyze, then select Refresh here.'

    def apply_filter(self):
        from .reports import report_title
        self.reset_details()
        query=self.filter.text().strip().casefold();self.records=[];values=[]
        for entry in self.entries:
            row=[local_time(entry['created_utc']),report_title(entry['kind']) if entry['kind'] else entry['state'],entry['backend'] or entry['error'],run_status(entry),entry['id']]
            if query and query not in ' '.join(row).casefold():continue
            self.records.append(entry);values.append(row)
        self.table.set_records(COLUMNS,values)
        self.text.setPlainText(self.selection_hint())
    def selected(self):return [self.records[i.row()] for i in self.table.selectionModel().selectedRows()]
    def job_finished(self,revision,kind,result):
        if kind.startswith('export#'):
            self.text.setPlainText('Exported '+str(result))
            return
        if revision!=self.generation:return
        if kind=='index':
            self.search_timer.stop()
            self.entries=result;self.apply_filter();return
        if kind=='inspect':self.loaded=result;self.tree.set_data(result,expand=2);self.text.setPlainText('Run loaded. Expand a field to inspect it.')
        elif kind=='compare':self.tree.set_data(result,expand=2);self.text.setPlainText('Comparison of the selected runs.')
    def failed(self,revision,kind,error):
        if revision==self.generation or kind.startswith('export#'):self.text.setPlainText(error)
    def inspect(self,*args):
        rows=self.selected()
        self.reset_details(rows)
        if not rows:
            self.text.setPlainText(self.selection_hint())
            return
        damaged = next((row for row in rows if row['error']), None)
        if damaged:
            self.text.setPlainText(f"{damaged['state']} record. {damaged['error']}\nOriginal file preserved at {damaged['path']}")
            return
        if len(rows) > 1:
            self.text.setPlainText('Choose Compare selected runs to see the differences.' if len(rows) == 2
                                   else 'Select one run to export or two to compare.')
            return
        from ..services.run_index import load_run
        path=rows[0]['path'];self.text.setPlainText('Loading report…');self.jobs.submit(self.generation,'inspect',lambda cancel:load_run(path,cancel))
    def export(self,csv):
        from ..analysis_runs import export_csv
        rows=self.selected()
        if len(rows)!=1 or rows[0]['error']:return
        path,_=QFileDialog.getSaveFileName(self,'Export run','analysis-run.csv' if csv else 'analysis-run.json','CSV (*.csv)' if csv else 'JSON (*.json)')
        from ..storage import atomic_json
        if path:
            source=rows[0]['path']
            def work(cancel):
                from ..services.run_index import load_run
                record=load_run(source,cancel)
                if csv:export_csv(record,path)
                else:atomic_json(path,record,cancel=cancel,indent=2)
                return path
            self.jobs.submit(self.generation,'export',work,exclusive=False)
    def compare(self):
        from ..analysis_runs import compare
        rows=self.selected()
        if len(rows)!=2 or any(row['error'] for row in rows):self.text.setPlainText('Select two readable runs to compare.');return
        self.text.setPlainText('Comparing the two runs…')
        first,second=rows[0]['path'],rows[1]['path'];self.jobs.submit(self.generation,'compare',lambda cancel:compare(first,second))
    def batch(self):
        path,_=QFileDialog.getOpenFileName(self,'Batch manifest','','JSON (*.json)')
        if not path:return
        from ..analysis_runs import batch
        from ..runtime import user_directory
        def launch():
            specification=json.loads(Path(path).read_text(encoding='utf8'));root=user_directory()/'analysis-runs'
            self.window.jobs.submit(self.window.revision,'batch',lambda cancel:batch(specification,root,cancel));self.window.statusBar().showMessage('Batch analysis running. Use Cancel calculations to stop.')
        self.window.guard(launch)
