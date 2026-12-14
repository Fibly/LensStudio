"""Modeless managed library; indexing/import workers never touch document revisions."""
from pathlib import Path
import json
from PySide6.QtCore import Qt,QSize,QMimeData,QTimer
from PySide6.QtGui import QIcon,QPainter,QPalette
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLineEdit,QPushButton,QTabWidget,QListWidget,QListWidgetItem,QLabel,QFileDialog,QInputDialog,QAbstractItemView,QToolButton,QMenu)
from ..library import Library,lenssim_folders
from ..jobs import Jobs

SHAPE_MIME='application/x-lensstudio-shape'


class ShapeList(QListWidget):
    empty_text=''

    def changeEvent(self, event):
        super().changeEvent(event)
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self.fit_grid()

    def fit_grid(self):
        from .theme import scaled
        self.setIconSize(QSize(scaled(160), scaled(90)))
        self.setGridSize(QSize(scaled(216), scaled(108) + 4 * self.fontMetrics().lineSpacing()))

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.count()==0 and self.empty_text:
            # An empty catalog says what belongs here and how to add it.
            painter=QPainter(self.viewport());painter.setPen(self.palette().color(QPalette.Disabled,QPalette.Text))
            painter.drawText(self.viewport().rect().adjusted(24,24,-24,-24),Qt.AlignCenter|Qt.TextWordWrap,self.empty_text)
    def mimeTypes(self):return [SHAPE_MIME]
    def mimeData(self,items):
        data=QMimeData()
        if items:data.setData(SHAPE_MIME,json.dumps(items[0].data(Qt.UserRole)).encode())
        return data
    def supportedDropActions(self):return Qt.CopyAction


class LibraryWindow(QDialog):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.library=Library();self.setWindowTitle('Project, lens and shape library');self.resize(960,680);self.setModal(False)
        self.jobs=Jobs(self.job_finished,self.failed);self.finished.connect(lambda _code:self.jobs.cancel());self.generation=0;self.catalog_generation=0;self.entries=[];self.seeded=False;self.catalog_valid=True
        self.search_timer=QTimer(self);self.search_timer.setSingleShot(True);self.search_timer.setInterval(150);self.search_timer.timeout.connect(self.apply_filter)
        layout=QVBoxLayout(self);bar=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText('Search names, tags, types…');self.search.textChanged.connect(lambda:self.search_timer.start());bar.addWidget(self.search,1)
        def menu_button(text,items):
            button=QToolButton();button.setText(text);button.setPopupMode(QToolButton.InstantPopup);button.setToolButtonStyle(Qt.ToolButtonTextOnly);menu=QMenu(button)
            for label,fn in items:menu.addAction(label,fn)
            button.setMenu(menu);return button
        self.import_button=menu_button('Import',[('Files…',self.import_files),('From URL…',self.import_url),('Lens Sim folders…',self.import_lenssim)]);bar.addWidget(self.import_button)
        b=QPushButton('Location…');b.setToolTip('Choose the folder that holds the library');b.clicked.connect(self.location);bar.addWidget(b)
        from .global_windows import pin_button
        self.pin=pin_button(self,'library');bar.addWidget(self.pin)
        layout.addLayout(bar);self.tabs=QTabWidget();layout.addWidget(self.tabs,1);self.lists={}
        empty={'project':'No saved projects. Use Add current > Project copy, or import project files.',
               'preset':'No lens presets. Use Add current > Lens preset, or import prescriptions.',
               'shape':'No shapes. Select surfaces in the layout and use Add current > Selected shape.'}
        for kind,title in [('project','Projects'),('preset','Lens presets'),('shape','Shapes')]:
            view=ShapeList();view.empty_text=empty[kind];view.setViewMode(QListWidget.IconMode);view.setResizeMode(QListWidget.Adjust);view.fit_grid();view.setWordWrap(True);view.setSelectionMode(QAbstractItemView.SingleSelection)
            view.setDragEnabled(kind=='shape');view.setDragDropMode(QAbstractItemView.DragOnly if kind=='shape' else QAbstractItemView.NoDragDrop);view.itemDoubleClicked.connect(self.activate);view.currentItemChanged.connect(self.update_actions)
            view.setContextMenuPolicy(Qt.CustomContextMenu);view.customContextMenuRequested.connect(lambda point,v=view:self.context_menu(v,point));self.lists[kind]=view;self.tabs.addTab(view,title)
        # Secondary actions at the left, the primary action at the right.
        actions=QHBoxLayout()
        actions.addWidget(menu_button('Add current',[('Project copy…',lambda:self.save_document('project')),('Lens preset…',lambda:self.save_document('preset')),('Selected shape…',self.save_shape)]))
        actions.addStretch(1)
        self.primary=QPushButton('Open');self.primary.setObjectName('primary');self.primary.setDefault(True);self.primary.clicked.connect(self.activate);actions.addWidget(self.primary)
        self.tabs.currentChanged.connect(self.update_actions)
        layout.addLayout(actions);self.status=QLabel(str(self.library.root));self.status.setObjectName('caption');self.status.setWordWrap(True);layout.addWidget(self.status);self.update_actions();self.refresh();self.prepare_thumbnails()
        self.glass_page(build=False);self.setWindowTitle('Library')
        self.empty_hints = empty
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName('Search projects, presets and shapes')
        self.tabs.currentChanged.connect(self.sync_catalog)
        window.ui_events.document_changed.connect(self.sync_catalog)
        self.sync_catalog()

    def sync_catalog(self, *args):
        glass = self.tabs.currentWidget() is self.glass_holder
        self.search.setVisible(not glass)
        self.primary.setVisible(not glass)
        if glass:
            self.glass_page()

    def update_actions(self,*args):
        entry=self.selected() if self.tabs.count() else None
        shape=(entry or {}).get('kind')=='shape' or (entry is None and self.tabs.currentWidget() is self.lists.get('shape'))
        self.primary.setText('Insert into design' if shape else 'Open');self.primary.setEnabled(entry is not None)

    def context_menu(self,view,point):
        item=view.itemAt(point)
        if item is None:return
        view.setCurrentItem(item);menu=QMenu(self)
        menu.addAction(self.primary.text(),self.activate);menu.addAction('Rename and tags…',self.metadata)
        menu.exec(view.viewport().mapToGlobal(point))

    def selected(self):
        view=self.tabs.currentWidget()
        if view not in self.lists.values():return None
        item=view.currentItem();return item.data(Qt.UserRole) if item else None

    def show_page(self,page):
        """Open on a catalog: projects, presets, shapes or glass."""
        if page=='glass':
            self.glass_page()
            self.tabs.setCurrentWidget(self.glass_holder)
        elif page in self.lists:self.tabs.setCurrentWidget(self.lists[page])

    def glass_page(self,build=True):
        """The glass catalog and comparison for the current document."""
        from .productivity import GlassComparison
        from PySide6.QtWidgets import QWidget
        if not hasattr(self,'glass_holder'):
            self.glass_holder=QWidget();QVBoxLayout(self.glass_holder).setContentsMargins(0,0,0,0);self.tabs.addTab(self.glass_holder,'Glass');self.glass=None
        if not build:return None
        current=getattr(self,'glass',None)
        try:alive=current is not None and current.document_session is self.window.session and current.isEnabled()
        except RuntimeError:alive=False
        if not alive:
            from .global_windows import valid
            if valid(current):
                self.glass_holder.layout().removeWidget(current)
                self.window.documents.retire(current)
            self.glass=GlassComparison(self.window);self.glass.setWindowFlags(Qt.Widget)
            # An embedded page: Escape closes Library instead of hiding the page.
            from .global_windows import embed
            embed(self.glass);self.glass_holder.layout().addWidget(self.glass);self.glass.show()
        return self.glass

    def refresh(self,*args):
        library=self.library
        self.jobs.submit(self.generation,'index',lambda cancel:sorted(library.entries(),key=lambda e:e.get('opened',0),reverse=True))

    def apply_filter(self,*args):
        term=self.search.text().strip().casefold();selected=self.selected() if self.tabs.count() else None
        self.catalog_generation=getattr(self,'catalog_generation',0)+1;generation=self.catalog_generation
        for key,view in self.lists.items():
            view.empty_text = 'No matches in this tab. Clear the search or try a shorter name.' if term else self.empty_hints[key]
            view.clear()
            view.viewport().update()
        entries=self.entries
        entries=[e for e in entries if not term or term in ' '.join([e['name'],e.get('shape_kind',''),*e.get('tags',[])]).casefold()]
        def populate(offset=0):
            if generation!=self.catalog_generation:return
            for entry in entries[offset:offset+40]:
                caption=entry['name']+'\n'+entry.get('shape_kind',entry['kind'])+f' · {entry["surfaces"]} surfaces';summary=entry.get('optical_summary',{})
                if entry.get('motion_validation',{}).get('warnings'):caption+='\n⚠ Limited motion travel'
                if summary.get('efl_xy_mm') and all(isinstance(v,(int,float)) for v in summary['efl_xy_mm']):caption+='\nEFL '+' / '.join(dict.fromkeys(f'{v:.3g}' for v in summary['efl_xy_mm']))+' mm'
                item=QListWidgetItem(caption);item.setData(Qt.UserRole,{**entry,'root':str(self.library.root)});thumb=self.library.root/entry['id']/'thumbnail-v2.svg'
                if thumb.exists():item.setIcon(QIcon(str(thumb)))
                item.setToolTip('\n'.join([entry['name'],', '.join(entry.get('tags',[])),*entry.get('warnings',[])]));self.lists[entry['kind']].addItem(item)
                if selected and selected['id']==entry['id']:self.lists[entry['kind']].setCurrentItem(item)
            if offset+40<len(entries):QTimer.singleShot(0,lambda:populate(offset+40))
        populate()

    def prepare_thumbnails(self):
        if not getattr(self,'catalog_valid',True):return
        library=self.library
        def work(cancel):
            entries=library.entries()
            errors=[]
            for e in entries:
                if cancel.is_set():raise InterruptedError('Thumbnail generation cancelled')
                try:library.thumbnail(e['id']);library.optical_summary(e['id']);library.motion_findings(e['id'])
                except Exception as exc:errors.append({'name':e['name'],'error':str(exc)})
            return errors
        self.jobs.submit(self.generation,'thumbnails',work)

    def job_finished(self,revision,kind,result):
        if revision!=self.generation:return
        if kind=='index':
            self.entries=result;self.catalog_valid=True;self.apply_filter()
            kinds=[e['kind'] for e in result]
            if result and self.tabs.currentIndex()==0 and 'project' not in kinds:
                # Open on the first catalog that has entries.
                self.tabs.setCurrentIndex(next(i for i,kind in enumerate(('project','preset','shape')) if kind in kinds))
            if not self.seeded:
                self.seeded=True
                if not result:
                    self.lists['preset'].empty_text = 'Loading lens presets…'
                    self.lists['preset'].viewport().update()
                    self.import_sources(list((Path(__file__).resolve().parents[2]/'examples').glob('*.lens')))
            return
        if kind=='open':self.window.documents.add(result,dirty=True);return
        if kind=='import':
            successes=sum(r['success'] for r in result);failures=[r['source']+': '+r['error'] for r in result if not r['success']];self.status.setText(f'Imported {successes} of {len(result)}.'+(' '+' | '.join(failures) if failures else ''))
            self.refresh();self.prepare_thumbnails()
        elif kind=='save':self.status.setText('Saved '+result['name']);self.refresh();self.prepare_thumbnails()
        else:self.refresh()

    def failed(self,revision,kind,error):
        if revision==self.generation:
            if kind=='index':self.catalog_valid=False
            if kind=='import':self.apply_filter()
            from .activity import kind_label
            self.status.setText(kind_label(kind)+' failed: '+error)

    def import_sources(self,sources):
        library=self.library;self.status.setText(f'Importing {len(sources)} prescriptions…')
        def work(cancel):
            rows=[]
            for source in sources:
                if cancel.is_set():raise InterruptedError('Library import cancelled')
                try:entry=library.import_file(source);rows.append({'source':str(source),'success':True,'id':entry['id'],'warnings':entry.get('warnings',[])})
                except Exception as exc:rows.append({'source':str(source),'success':False,'error':str(exc)})
            from ..storage import atomic_json
            atomic_json(library.root/'last-bulk-import.json',rows,cancel=cancel,indent=2);return rows
        self.jobs.submit(self.generation,'import',work)

    def import_files(self):
        paths,_=QFileDialog.getOpenFileNames(self,'Import prescriptions','','Prescriptions (*.lens *.lenspack *.json *.zmx *.txt)')
        if paths:self.import_sources(paths)

    def import_url(self):
        url,ok=QInputDialog.getText(self,'Import OpticalBench / GOI','Prescription URL')
        if ok and url:self.import_sources([url])

    def import_lenssim(self):
        folders=lenssim_folders();choices=[str(p) for p in folders]+['Choose a folder…'];choice,ok=QInputDialog.getItem(self,'Lens Sim preset folder','Copy presets from',choices,0,False)
        if not ok:return
        if choice==choices[-1]:choice=QFileDialog.getExistingDirectory(self,'Lens Sim preset folder')
        if choice:self.import_sources(list(Path(choice).rglob('*.txt')))

    def save_document(self,kind):
        p=self.window.p.clone();name,ok=QInputDialog.getText(self,'Save to library','Name',text=p.name)
        if ok:self.jobs.submit(self.generation,'save',lambda c:self.library.save_project(p,name,kind))

    def save_shape(self):
        selection=self.window.lens_view.selection;p=self.window.p.clone();kind,ok=QInputDialog.getItem(self,'Save shape','Type',['profile','element','assembly'],2,False)
        if not ok:return
        name,ok=QInputDialog.getText(self,'Save shape','Name')
        if ok and name:
            library=self.library;self.tabs.setCurrentIndex(2);self.jobs.submit(self.generation,'save',lambda cancel:library.save_shape(p,selection,name,kind))

    def activate(self,*args):
        entry=self.selected()
        if not entry:return
        if entry['kind']=='shape':self.window.insert_library_shape(self.library,entry['id'])
        else:
            library=self.library;identity=entry['id'];self.jobs.submit(self.generation,'open',lambda cancel:library.open(identity))

    def metadata(self):
        entry=self.selected()
        if not entry:return
        name,ok=QInputDialog.getText(self,'Library details','Name',text=entry['name'])
        if not ok:return
        tags,ok=QInputDialog.getText(self,'Library details','Tags, separated by commas',text=', '.join(entry.get('tags',[])))
        if ok:
            library=self.library;identity=entry['id'];values=[t.strip() for t in tags.split(',') if t.strip()]
            self.jobs.submit(self.generation,'metadata',lambda cancel:library.update_metadata(identity,name,values))

    def location(self):
        path=QFileDialog.getExistingDirectory(self,'Choose a managed library',str(self.library.root))
        if not path:return
        self.generation+=1;self.jobs.cancel()
        from ..runtime import user_directory
        from ..storage import atomic_json
        atomic_json(user_directory()/'library-settings.json',{'root':path});self.library=Library(path);self.refresh();self.prepare_thumbnails();self.status.setText(path)

    def closeEvent(self,event):
        self.hide();event.ignore()
