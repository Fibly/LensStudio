import re
from html import escape
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QCursor,QFont,QKeySequence,QShortcut
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLineEdit,QListWidget,QListWidgetItem,QApplication,QDoubleSpinBox,QComboBox,
                               QFormLayout,QLabel,QAbstractButton,QWidget,QSplitter,QToolButton,QMessageBox)
from ..help_topics import TOPICS,GROUPS,Topic,topic_for
from ..help_messages import MESSAGES,find_message,search_messages
from .help_content import HelpBrowser,VISUAL_ROOT

# Guides are Markdown documents from the docs folder, shown in the same window as topics.
GUIDES=(('doc:quickstart.md','Quickstart'),('doc:user-guide.md','User guide'),
        ('doc:message-reference.md','Troubleshooting guide'),('doc:whats-new.md',"What's new"),('shortcuts','Keyboard shortcuts'))
SEARCH_LIMIT=80
_SENTENCE=re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"(])')
# Pointer gestures of the layout canvas; the key bindings themselves come from the keymap.
GESTURES=(('Middle-drag','Orbit the 3D view'),('Shift+middle-drag','Pan'),('Wheel','Zoom around the pointer'),
          ('Alt+left drag','Pan the 2D layout or orbit 3D without a middle button'),('X, Y, Z during a transform','Constrain to an axis'),
          ('Escape','Cancel the current drag or transform'))


def split_body(body):
    """The first two sentences summarize a topic; the rest is detail."""
    paragraphs=[part for part in body.split('\n\n') if part.strip()]
    if not paragraphs:return '',[]
    sentences=_SENTENCE.split(paragraphs[0].replace('\n',' '))
    summary=' '.join(sentences[:2])
    rest=' '.join(sentences[2:])
    return summary,([rest] if rest else [])+paragraphs[1:]


def main_window(widget):
    while widget is not None and not hasattr(widget,'commands'):widget=widget.parentWidget()
    return widget


class HelpDialog(QDialog):
    def __init__(self,window):
        super().__init__(window);self.setWindowTitle('Lens Studio help');self.resize(1080,760);self.setMinimumSize(680,420)
        self.setAttribute(Qt.WA_DontShowOnScreen,window.testAttribute(Qt.WA_DontShowOnScreen))
        self.window_ref=main_window(window)
        self.topics=dict(TOPICS)
        self.message_entries={'message:'+message.key:message for message in MESSAGES}
        self.message_categories={
            'message-category:'+str(index):category
            for index,category in enumerate(sorted({message.category for message in MESSAGES},key=str.casefold))}
        self.topics['messages']=Topic('Messages and troubleshooting',
            'Paste the message you see into Search Help, or choose an area below. Each message explains what it means and what to try next.',
            'error warning status problem issue troubleshoot message failed')
        for key,category in self.message_categories.items():
            self.topics[key]=Topic(category,'Browse messages from '+category+'.','error warning status '+category)
        commands=getattr(self.window_ref,'commands',None)
        for key,action in (commands.actions.items() if commands is not None else ()):
            name=action.text().replace('&','');key_topic=topic_for(name)
            body=action.toolTip()+('\n\n'+TOPICS[key_topic].body if key_topic else '')
            related=TOPICS.get(key_topic)
            self.topics['command_'+key]=Topic(name,body,key,related.links if related else (),related.visuals if related else ())
        self.topics['shortcuts']=Topic('Keyboard shortcuts','Shortcuts for commands, the layout editor and the canvas.','keys keyboard shortcut hotkey')
        from .preferences import guide_folder
        folder=guide_folder()
        for key,title in GUIDES:
            if key.startswith('doc:'):
                path=folder/key[4:] if folder is not None else None
                try:body=path.read_text(encoding='utf8') if path is not None and path.is_file() else ''
                except OSError:body=''
                self.topics[key]=Topic(title,body,'guide manual walkthrough '+title.lower())
        layout=QVBoxLayout(self);bar=QHBoxLayout();layout.addLayout(bar)
        self.back=QToolButton();self.back.setText('Back');self.back.setToolTip('Previous page');self.back.clicked.connect(self.go_back);bar.addWidget(self.back)
        self.contents=QToolButton();self.contents.setText('Contents');self.contents.setToolTip('Browse guides and messages');self.contents.clicked.connect(self.show_contents);bar.addWidget(self.contents)
        self.search=QLineEdit();self.search.setPlaceholderText('Search Help or paste an error or status message');bar.addWidget(self.search,1)
        self.search.setClearButtonEnabled(True);self.search.setAccessibleName('Search help')
        self.find_shortcut=QShortcut(QKeySequence.Find,self);self.find_shortcut.activated.connect(self.search.setFocus)
        from .global_windows import pin_button
        self.pin=pin_button(self,'help');bar.addWidget(self.pin)
        self.result_note=QLabel();self.result_note.setWordWrap(True);self.result_note.setAccessibleName('Help search results');layout.addWidget(self.result_note)
        row=QSplitter();layout.addWidget(row,1);self.list=QListWidget();self.body=HelpBrowser();self.list.setMinimumWidth(180);self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);self.list.setTextElideMode(Qt.ElideRight);self.list.setAccessibleName('Help topics');row.addWidget(self.list);row.addWidget(self.body);row.setSizes([270,790]);row.setStretchFactor(1,1)
        self.body.topicRequested.connect(self.show_topic)
        self.body.anchorClicked.connect(lambda _url:self.update_back())
        self.history=[];self.current=None;self.remember=True
        self.search.textChanged.connect(self.filter);self.list.currentRowChanged.connect(self.select);self.keys=[];self.filter('',select=False)
        self.update_back()

    def header(self,text):
        item=QListWidgetItem(text);item.setFlags(Qt.NoItemFlags);font=QFont(self.list.font());font.setBold(True);item.setFont(font)
        self.list.addItem(item);self.keys.append(None)

    def entry(self,key):
        message=self.message_entries.get(key)
        title=message.text if message is not None else self.topics[key].title
        self.list.addItem(title);self.list.item(self.list.count()-1).setToolTip(title);self.keys.append(key)

    def show_contents(self):
        self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False)
        self.filter('',select=False);self.show_topic('welcome')

    def filter(self,value,select=True):
        words=re.findall(r'[^\W_]+',value.casefold());self.list.blockSignals(True);self.list.clear();self.keys=[]
        if not words:
            shown=set()
            self.header('Start here')
            for key in ('welcome','learning_path','messages'):
                if key in self.topics:self.entry(key);shown.add(key)
            self.header('Guides')
            for key,_title in GUIDES:
                if key not in shown:self.entry(key);shown.add(key)
            self.header('Messages by area')
            for key in self.message_categories:self.entry(key)
            for group,keys in GROUPS:
                keys=[key for key in keys if key in self.topics and key not in shown]
                if not keys:continue
                self.header(group)
                for key in keys:
                    self.entry(key);shown.add(key)
            commands=sorted((k for k in self.topics if k.startswith('command_')),key=lambda k:self.topics[k].title.casefold())
            if commands:
                self.header('Commands')
                for key in commands:self.entry(key)
            self.result_note.setText('Choose a guide, search for a control, or paste a message from Activity.')
        else:
            matches=[]
            for key,topic in self.topics.items():
                haystack=(topic.title+' '+topic.body+' '+topic.keywords+' '+' '.join(topic.steps)).casefold()
                if all(word in haystack for word in words):matches.append(key)
            matches.sort(key=lambda key:(not all(word in self.topics[key].title.casefold() for word in words),
                                         self.topics[key].title.casefold()))
            exact=find_message(value)
            message_keys=['message:'+message.key for message in search_messages(value)]
            if exact is not None:
                first='message:'+exact.key
                matches=[first]+matches+[key for key in message_keys if key!=first]
            else:matches+=message_keys
            for key in matches[:SEARCH_LIMIT]:self.entry(key)
            total=len(matches)
            if total>SEARCH_LIMIT:self.result_note.setText(f'Showing {SEARCH_LIMIT} of {total} matches. Add another word to narrow the results.')
            elif total:self.result_note.setText(f'{total} match'+('' if total==1 else 'es')+'. Select a result to read its steps.')
            else:self.result_note.setText('No matches. Try a shorter phrase, a control name, or the message without its file path.')
        self.list.blockSignals(False)
        first=next((i for i,key in enumerate(self.keys) if key is not None),None)
        if first is None:
            self.body.setHtml('<h2>No matching result</h2><p>Try a few words from the message or describe the task, such as missing surface or save a design.</p>'
                              '<p>Open Activity on the bottom status line to copy the full message and note what you were doing.</p>'
                              '<p><a href="help:messages">Browse messages and troubleshooting</a></p>')
            self.current=None;self.update_back()
        elif not select or not words and self.current in self.keys:
            if self.current in self.keys:
                self.list.blockSignals(True);self.list.setCurrentRow(self.keys.index(self.current));self.list.blockSignals(False)
        else:
            # Results follow the typing without filling Back with every keystroke.
            self.remember=False
            try:self.list.setCurrentRow(first)
            finally:self.remember=True

    def select(self,index):
        if not 0<=index<len(self.keys) or self.keys[index] is None:return
        self.open(self.keys[index],self.remember)

    def open(self,key,remember=True):
        if remember and self.current is not None and self.current!=key:self.history.append(self.current)
        self.current=key
        if key.startswith('doc:'):self.show_document(key[4:])
        elif key in self.message_entries:self.body.setHtml(self.message_html(self.message_entries[key]))
        elif key=='messages':self.body.setHtml(self.messages_html())
        elif key in self.message_categories:self.body.setHtml(self.message_category_html(self.message_categories[key]))
        elif key=='shortcuts':self.body.setHtml(self.shortcuts_html())
        else:self.body.setHtml(self.topic_html(self.topics[key]))
        self.update_back()

    def messages_html(self):
        html=('<h2>Messages and troubleshooting</h2>'
              '<p>Paste an error, warning or status message into Search Help above. You can also search in your own words, such as missing surface.</p>'
              '<p>Open Activity on the bottom status line to review recent messages. A status such as Ready describes what the program is doing; it does not always need a fix.</p>'
              '<h3>Browse by area</h3><ul>')
        for key,category in self.message_categories.items():
            count=sum(message.category==category for message in MESSAGES)
            html+='<li><a href="help:'+key+'">'+escape(category)+'</a> · '+str(count)+' messages</li>'
        html+='</ul>'
        if 'troubleshooting' in self.topics:html+='<p><a href="help:troubleshooting">Start with the troubleshooting checklist</a></p>'
        return html

    def message_category_html(self,category):
        messages=sorted((message for message in MESSAGES if message.category==category),key=lambda message:message.text.casefold())
        return ('<h2>'+escape(category)+'</h2><p>Choose the message you see, or paste it into Search Help to find it directly.</p><ul>'
                +''.join('<li><a href="help:message:'+escape(message.key,quote=True)+'">'+escape(message.text)+'</a></li>' for message in messages)
                +'</ul><p><a href="help:messages">All message areas</a></p>')

    def message_html(self,message):
        html=('<h2>'+escape(message.text)+'</h2><p>'+escape(message.kind)+' · '+escape(message.category)+'</p>'
              '<h3>What it means</h3><p>'+escape(message.meaning)+'</p>'
              '<h3>What to do</h3><ol>'+''.join('<li>'+escape(step)+'</li>' for step in message.steps)+'</ol>')
        if '{value}' in message.text:html+='<p>Numbers, names and paths in this message vary with your design.</p>'
        if message.topic in self.topics:html+='<p><a href="help:'+escape(message.topic,quote=True)+'">'+escape(self.topics[message.topic].title)+'</a></p>'
        return html+'<p><a href="help:messages">Browse all messages</a></p>'

    def topic_html(self,topic):
        summary,details=split_body(topic.body)
        html='<h2>'+escape(topic.title)+'</h2>'
        if summary:html+='<p>'+escape(summary)+'</p>'
        if topic.steps:html+='<h3>How to</h3><ol>'+''.join('<li>'+escape(step)+'</li>' for step in topic.steps)+'</ol>'
        for visual in topic.visuals:
            source=escape(QUrl.fromLocalFile(str(VISUAL_ROOT/visual.image)).toString(),quote=True)
            html+='<p><a href="'+source+'"><img src="'+source+'" alt="'+escape(visual.caption,quote=True)+'"></a></p><p><i>'+escape(visual.caption)+'</i></p>'
        if details:html+='<h3>Details</h3>'+''.join('<p>'+escape(part).replace('\n','<br>')+'</p>' for part in details)
        if topic.links:html+='<h3>Related</h3>'+''.join('<p><a href="'+escape(url,quote=True)+'">'+escape(title)+'</a></p>' for title,url in topic.links)
        return html

    def shortcuts_html(self):
        def table(title,rows):
            if not rows:return ''
            return '<h3>'+escape(title)+'</h3><table cellspacing="0" cellpadding="4">'+''.join(
                '<tr><td width="200"><b>'+escape(keys)+'</b></td><td>'+escape(text)+'</td></tr>' for keys,text in rows)+'</table>'
        window=self.window_ref;commands=[]
        for action in (window.commands.actions.values() if window is not None else ()):
            keys=', '.join(s.toString(QKeySequence.NativeText) for s in action.shortcuts())
            if keys:commands.append((keys,action.text().replace('&','').rstrip('…')))
        editor=[]
        view=getattr(window,'lens_view',None);keymap=getattr(view,'keymap',None)
        if keymap is not None:
            editor=[(key,action.replace('_',' ').capitalize()) for action,key in keymap.bindings.items()]
        return ('<h2>Keyboard shortcuts</h2><p>Edit > Editor shortcuts and snapping changes the layout editor keys.</p>'
                +table('Commands',sorted(commands,key=lambda row:row[1].casefold()))+table('Layout editor',editor)+table('Canvas',GESTURES))

    def show_document(self,name):
        from .preferences import guide_folder
        # A guide opened from Help starts a new chapter trail. Only links followed
        # inside that visit belong to the browser's Back history.
        self.body.history=[];self.body.history_index=-1;self.body.current_document=None
        folder=guide_folder();path=folder/name if folder is not None else None
        if path is not None and path.is_file():self.body.show_markdown(path)
        else:self.body.setHtml(self.topic_html(self.topics['welcome']))

    def go_back(self):
        if self.current is not None and self.current.startswith('doc:') and self.body.history_index>0:
            self.body.go_back();self.update_back();return
        if not self.history:return
        key=self.history.pop()
        self.show_topic(key,remember=False)

    def update_back(self):
        self.back.setEnabled(bool(self.history) or bool(self.current and self.current.startswith('doc:') and self.body.history_index>0))

    def show_topic(self,key,remember=True):
        if key not in self.topics and key not in self.message_entries:return
        if key not in self.keys:
            self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False);self.filter('',select=False)
        if key not in self.keys:
            # Control topics are reachable by search and F1 rather than the contents list.
            title=self.message_entries[key].text if key in self.message_entries else self.topics[key].title
            self.search.blockSignals(True);self.search.setText(title);self.search.blockSignals(False);self.filter(title,select=False)
        if key in self.keys:
            self.list.blockSignals(True);self.list.setCurrentRow(self.keys.index(key));self.list.blockSignals(False)
        self.open(key,remember)


def context_topic(window):
    """The topic of the control under the pointer, otherwise of the focused control."""
    for widget in (QApplication.widgetAt(QCursor.pos()),QApplication.focusWidget()):
        while widget is not None:
            topic=widget.property('help_topic')
            if topic:return topic
            widget=widget.parentWidget()
    return None


def show_help(window,topic=None):
    """Open the one Help window, at a topic or at the control under the pointer."""
    if topic is None:topic=context_topic(window)
    root=main_window(window) or window
    dialog=getattr(root,'help_dialog',None)
    alive=False
    if dialog is not None:
        try:dialog.isVisible();alive=True
        except RuntimeError:pass  # closed with its parent
    modal=QApplication.activeModalWidget()
    if modal is not None and modal is not dialog and not (alive and modal.isAncestorOf(dialog)):
        # The first Help window also needs to sit above an active modal editor.
        root=modal
        dialog=getattr(root,'help_dialog',None);alive=False
        if dialog is not None:
            try:dialog.isVisible();alive=True
            except RuntimeError:pass
    if not alive:
        dialog=HelpDialog(root if root is not None else window)
        root.help_dialog=dialog
    if window is not root:window.help_dialog=dialog
    if topic in dialog.topics or topic in dialog.message_entries:dialog.show_topic(topic)
    elif dialog.current is None:dialog.show_topic('welcome')
    dialog.show();dialog.raise_();dialog.activateWindow();dialog.search.setFocus()
    return dialog


def show_message_help(window,text):
    """Explain a visible message, or offer an honest search fallback for an unknown one."""
    dialog=show_help(window,'messages')
    text=str(text).strip()
    if not text:return dialog
    dialog.search.setText(text)
    message=find_message(text)
    if message is not None:
        dialog.show_topic('message:'+message.key)
    else:
        # No result is current, so choosing the first related result opens it.
        dialog.list.blockSignals(True);dialog.list.setCurrentRow(-1);dialog.list.blockSignals(False)
        dialog.current=None
        dialog.result_note.setText('No exact explanation found. The results may contain a related topic; try a shorter phrase.')
        dialog.body.setHtml('<h2>No exact message explanation</h2><p>'+escape(text)+'</p>'
                            '<p>Try the main words from the message, or choose a related result on the left.</p>'
                            '<p>Open Activity on the bottom status line and keep the full message, the action you tried and the design you were using. This makes the problem easier to reproduce.</p>'
                            '<p><a href="help:messages">Browse messages and troubleshooting</a></p>')
        dialog.update_back()
    return dialog


def about(window):
    from ..runtime import VERSION
    import platform
    from PySide6 import __version__ as pyside
    backend=getattr(getattr(window,'activity',None),'backend',None)
    engine=backend.toolTip() or backend.text() if backend is not None else ''
    text=f'Lens Studio {VERSION}\n\nPython {platform.python_version()} · Qt for Python {pyside}'+(f'\n{engine}' if engine else '')
    QMessageBox.about(window,'About Lens Studio',text)


def install_help_commands(w):
    c=w.commands
    c.add('learning_path','Learn Lens Studio',lambda:show_help(w,'learning_path'),'info',None,'Follow short lessons from your first lens to optimization')
    c.add('message_help','Messages and troubleshooting',lambda:show_help(w,'messages'),'help',None,'Find an error, warning or status message and read what to do next')
    c.add('shortcuts','Keyboard shortcuts',lambda:show_help(w,'shortcuts'),'info',None,'View keyboard shortcuts for commands and the layout editor')
    c.add('whats_new',"What's new",lambda:show_help(w,'doc:whats-new.md'),'info',None,'Read the changes in this version of Lens Studio')
    c.add('about','About Lens Studio',lambda:about(w),'info',None,'View the application version and calculation engine details')


def attach_help(window):
    def attach(widget,title):
        # The help topic is reachable with F1; the tooltip stays one short line.
        key=topic_for(title)
        original=widget.toolTip()
        if not original:
            units=widget.suffix().strip() if isinstance(widget,QDoubleSpinBox) else ''
            original=title.rstrip(':')+(f' ({units})' if units else '')
            if original:widget.setToolTip(original)
        if key is None and isinstance(widget,QDoubleSpinBox):key='precision'
        if key is None:return
        identity='control_'+title.casefold().replace(' ','_')
        body=TOPICS[key].body+('\nUnits: '+(widget.suffix().strip() or 'dimensionless')+'. '+TOPICS['precision'].body if isinstance(widget,QDoubleSpinBox) else '')
        TOPICS[identity]=Topic(title,body,title+' '+key,TOPICS[key].links,TOPICS[key].visuals,TOPICS[key].steps)
        widget.setProperty('help_topic',identity)
    for form in window.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            label=form.itemAt(row,QFormLayout.LabelRole);field=form.itemAt(row,QFormLayout.FieldRole)
            if not label or not field or not label.widget() or not field.widget():continue
            title=label.widget().text() if isinstance(label.widget(),QLabel) else ''
            attach(field.widget(),title)
    for widget in window.findChildren(QWidget):
        if widget.property('help_topic'):continue
        title=widget.text().replace('&','') if isinstance(widget,QAbstractButton) else widget.accessibleName()
        if isinstance(widget,QComboBox):title=title or ' / '.join(widget.itemText(i) for i in range(widget.count()))
        if isinstance(widget,QDoubleSpinBox):title=title or 'Numeric control'
        if title and isinstance(widget,(QAbstractButton,QComboBox,QDoubleSpinBox)):attach(widget,title)
    for name,key in [('zoom','zoom'),('zoom_number','zoom'),('preview_image','preview'),('flare_panel','flare'),('lens_view','navigation'),('optical_previews','bokeh'),
                     ('analysis_panel','analysis')]:
        widget=getattr(window,name,None)
        if widget is not None:widget.setProperty('help_topic',key)
    flare=getattr(window,'flare_panel',None)
    if flare is not None:flare.table.setProperty('help_topic','flare')
    if hasattr(window,'optical_previews'):
        for field in (window.optical_previews.field_x,window.optical_previews.field_y):field.setProperty('help_topic','bokeh')
    if hasattr(window,'scene_controls'):
        for field in window.scene_controls.numbers.values():field.setProperty('help_topic','bokeh_scene')
