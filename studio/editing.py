"""Structured desktop editors sharing the native project model."""
import copy
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QTableWidget,QTableWidgetItem,QPushButton,QDialogButtonBox
from .model import Material

def table_dialog(parent,title,headers,rows,parse,help_text='',extra=None):
    from .ui.controls import configure_table,dialog_heading
    from .ui.editor_schemas import schemas
    from .ui.icons import icon
    dialog=QDialog(parent);dialog.setWindowTitle(title);dialog.resize(980,640);layout=QVBoxLayout(dialog)
    dialog_heading(layout,title,help_text)
    if extra:layout.addLayout(extra)
    table=QTableWidget(len(rows),len(headers));table.setHorizontalHeaderLabels(headers)
    for i,row in enumerate(rows):
        for j,value in enumerate(row):table.setItem(i,j,QTableWidgetItem(str(value)))
    configure_table(table,schemas(title,headers,parent));table.resizeColumnsToContents();layout.addWidget(table);bar=QHBoxLayout()
    def add_row():
        source=table.currentRow() if table.currentRow()>=0 else table.rowCount()-1
        values=[table.item(source,j).text() if source>=0 and table.item(source,j) else '' for j in range(table.columnCount())]
        row=table.rowCount();table.insertRow(row)
        for j,value in enumerate(values):table.setItem(row,j,QTableWidgetItem(value))
        table.setCurrentCell(row,0);table.editItem(table.item(row,0))
    add=QPushButton('Add row');add.setIcon(icon('new'));add.clicked.connect(add_row);bar.addWidget(add)
    remove=QPushButton('Remove selected');remove.setIcon(icon('delete'));remove.clicked.connect(lambda:[table.removeRow(r) for r in sorted({i.row() for i in table.selectedIndexes()} or {table.currentRow()},reverse=True) if r>=0]);bar.addWidget(remove);bar.addStretch();layout.addLayout(bar)
    error=QLabel();error.setObjectName('error');error.setWordWrap(True);error.hide();layout.addWidget(error)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel|QDialogButtonBox.Help);result=[]
    def accept():
        try:
            values=[[table.item(i,j).text().strip() if table.item(i,j) else '' for j in range(table.columnCount())] for i in range(table.rowCount())]
            value=parse(values);result.append(value);dialog.accept()
        except Exception as e:
            from .ui.messages import describe_error
            error.setText(describe_error(e));error.show()
    buttons.accepted.connect(accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
    from .ui.help import attach_help,show_help
    from PySide6.QtGui import QShortcut,QKeySequence
    from .help_topics import topic_for
    # F1 opens the control's topic; the Help button and F1 elsewhere open the editor's own topic.
    dialog.setProperty('help_topic',topic_for(title))
    attach_help(dialog);QShortcut(QKeySequence('F1'),dialog,activated=lambda:show_help(dialog))
    buttons.helpRequested.connect(lambda:show_help(dialog,dialog.property('help_topic')))
    from .ui.inline_editors import finish
    return finish(parent,dialog,lambda:result[0] if result else None)

def materials(parent,p):
    rows=[[m.name,m.formula,', '.join(map(str,m.coefficients)),*m.wavelength_range,m.catalog] for m in p.materials.values()]
    def parse(rows):
        q=p.clone();q.materials={}
        for name,formula,coefficients,lo,hi,catalog in rows:
            if name in q.materials:raise ValueError('Material names must be unique')
            coefficients=[float(x) for x in coefficients.split(',')]
            if formula not in ('constant','cauchy','sellmeier','schott'):raise ValueError('Formula must be constant, cauchy, sellmeier or schott')
            count={'constant':1,'cauchy':2,'sellmeier':6,'schott':6}[formula]
            if len(coefficients)!=count:raise ValueError(f'{formula} requires {count} coefficients')
            q.materials[name]=Material(name,formula,coefficients,[float(lo),float(hi)],catalog,copy.deepcopy(p.materials[name].metadata) if name in p.materials else {})
        q.validate();return q
    return table_dialog(parent,'Glass catalog',['Name','Formula','Coefficients (comma separated)','Min wavelength (µm)','Max wavelength (µm)','Catalog'],rows,parse,'Sellmeier coefficients: B1,C1,B2,C2,B3,C3. Native wavelengths are micrometres; catalog identity is preserved.')

def configurations(parent,p):
    groups=sorted({s.group for s in p.surfaces if s.group}|{g for c in p.configurations for g in c['groups']})
    rows=[[c['name'],c['position'],*[c['groups'].get(g,0) for g in groups]] for c in p.configurations]
    def parse(rows):
        q=p.clone();q.configurations=[{'name':r[0],'position':float(r[1]),'groups':{g:float(v or 0) for g,v in zip(groups,r[2:])}} for r in rows]
        from .design import validate_conditions
        # Configurations need valid geometry; Jitter search limits do not apply here.
        validate_conditions(q,q.jitter,manufacturing=False);return q
    return table_dialog(parent,'Zoom configurations',['Name','Position (0 to 1)',*[g+' offset mm' for g in groups]],rows,parse,'Assign group names in the surface spreadsheet first. Offsets move complete named groups; the image plane remains fixed. Intermediate positions are checked.')

def render_settings(parent,p):
    from .ui.render_settings import edit_render_settings
    return edit_render_settings(parent, p)
