"""Composition and per-document synchronization of the preview tools."""
from ..runtime import app_settings
import math
from PySide6.QtCore import QTimer,Qt,QEvent
from PySide6.QtWidgets import QWidget,QHBoxLayout,QLabel,QComboBox,QCheckBox,QScrollArea,QSizePolicy,QFrame
from .controls import numeric,tool
from .icons import icon


class ToolStrip(QScrollArea):
    """Keep controls reachable without forcing saved splitter/window widths."""
    def __init__(self,widget):
        super().__init__();self._resize_timer=QTimer(self);self._resize_timer.setSingleShot(True);self._resize_timer.timeout.connect(self.resize_to_font)
        self.setFrameShape(QFrame.NoFrame);self.setWidget(widget);self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded);self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.setMinimumWidth(0);widget.installEventFilter(self);self.resize_to_font()
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_timer.start(0)

    def resize_to_font(self):
        height = self.widget().sizeHint().height()
        if self.widget().minimumSizeHint().width() > self.viewport().width():
            height += self.horizontalScrollBar().sizeHint().height()
        if self.height()!=height:self.setFixedHeight(height)
    def eventFilter(self,watched,event):
        if watched is self.widget() and event.type() in (QEvent.LayoutRequest,QEvent.StyleChange,QEvent.FontChange):self._resize_timer.start(0)
        return super().eventFilter(watched,event)


def tool_strip(widget):return ToolStrip(widget)


class PreviewTools:
    def __init__(self,w):self.window=w;self.optical_key=None;self.bokeh_stale=False;self._editor=None
    def editor_default(self,key,default,kind=None):
        # Registry or INI reads happen once; setters update this cache.
        if self._editor is None:
            settings=app_settings('Editor')
            self._editor={'z_lock':settings.value('z_lock',True,type=bool),'layout_shading':settings.value('layout_shading','Solid'),'glass_opacity':settings.value('glass_opacity',25.)}
        return self._editor.get(key,default)
    def remember(self,key,value):
        self.editor_default(key,value);self._editor[key]=value;app_settings('Editor').setValue(key,value)
    def bokeh_visible(self):
        manager=getattr(self.window,'workspaces',None)
        return manager is None or manager.editor_visible('image.bokeh')
    def request_bokeh_if_visible(self,key):
        w=self.window
        if key!=self.optical_key or w.closing:return
        if self.bokeh_visible():self.bokeh_stale=False;w.optical_previews.request_bokeh()
        else:self.bokeh_stale=True
    def sync(self):
        w=self.window;w.scene_controls.sync()
        lock=w.session.view_state.get('z_lock',self.editor_default('z_lock',True))
        w.lens_view.z_lock=lock;w.commands['z_lock'].blockSignals(True);w.commands['z_lock'].setChecked(lock);w.commands['z_lock'].blockSignals(False)
        shading=w.session.view_state.get('layout_shading',self.editor_default('layout_shading','Solid'))
        try:opacity=float(w.session.view_state.get('glass_opacity',self.editor_default('glass_opacity',25.)))
        except (ValueError,TypeError):opacity=25.
        if not math.isfinite(opacity):opacity=25.
        if shading not in ('Solid','Fake Glass','Solid + wire','Wire'):shading='Solid'
        w.lens_shading.blockSignals(True);w.lens_shading.setCurrentText(shading);w.lens_shading.blockSignals(False)
        w.glass_opacity.blockSignals(True);w.glass_opacity.setValue(max(10.,min(70.,opacity)));w.glass_opacity.blockSignals(False)
        w.glass_opacity.setVisible(shading=='Fake Glass');w.lens_view.shading=shading;w.lens_view.glass_opacity=w.glass_opacity.value()/100
        w.lens_view.solid=shading!='Wire';w.lens_view.wire=shading in ('Solid + wire','Wire')
        factor=w.p.preview.get('desqueeze',1.)
        for image in (w.preview_image,w.optical_previews.sensor_image,w.optical_previews.best_image):
            image.set_desqueeze(factor)
            denoise=w.p.preview.get('display_denoise',False);fireflies=w.p.preview.get('display_fireflies',False)
            if (image.denoise,image.fireflies)!=(denoise,fireflies):image.denoise=denoise;image.fireflies=fireflies;image.set_exposure(image.exposure)
        # The preset follows the factor, or reads Custom.
        match=next((i for i in range(w.desqueeze_preset.count()-1) if abs(float(w.desqueeze_preset.itemText(i).rstrip('×'))-factor)<1e-9),w.desqueeze_preset.count()-1)
        w.desqueeze_preset.blockSignals(True);w.desqueeze_preset.setCurrentIndex(match);w.desqueeze_preset.blockSignals(False)
        for widget,value in [(w.desqueeze,factor),(w.denoise,w.p.preview.get('display_denoise',False)),(w.fireflies,w.p.preview.get('display_fireflies',False))]:
            widget.blockSignals(True)
            widget.setValue(value) if hasattr(widget,'setValue') else widget.setChecked(value)
            widget.blockSignals(False)
        key=(w.session.identity,w.session.optical_fingerprint)
        if self.optical_key!=key:
            self.optical_key=key;w.optical_previews.result=None;w.optical_previews.selected_shift=None;w.optical_previews.selected_profile={};w.optical_previews.update_maps();w.lens_view.bokeh_inset=None
            for image in (w.optical_previews.sensor_image,w.optical_previews.best_image):image.linear=None;image.image=None;image.setText('Updating optical bokeh…');image.update()
            w.jobs.cancel('focal_surface');w.jobs.cancel('bokeh')
            QTimer.singleShot(250,lambda:self.request_bokeh_if_visible(key))


def install(w):
    from .panels import scroll_content
    from .optical_previews import OpticalPreviews
    from .bokeh_scene import SceneControls
    from .help import show_help,attach_help
    from .preferences import guide
    w.preview_tools=PreviewTools(w);w.optical_previews=OpticalPreviews(w)
    # Layout view controls join the layout header: one control row above the canvas.
    nav_row=w.layout_tools_slot
    w.bokeh_body=scroll_content(w.optical_previews)
    c=w.commands
    c.add('bokeh','Bokeh across the frame',lambda:(w.reveal_image('bokeh'),w.optical_previews.request_bokeh()),'render')
    c.add('focal_surface','Calculate focal surface',lambda:(w.reveal_image('bokeh'),w.optical_previews.calculate()),'analysis')
    def z_lock():
        value=c['z_lock'].isChecked();w.lens_view.z_lock=value;w.session.view_state['z_lock']=value
        w.preview_tools.remember('z_lock',value)
        w.lens_view.update()
    c.add('z_lock','Z lock',z_lock,'move').setCheckable(True);c['z_lock'].setChecked(True)
    nav_row.addWidget(tool(c['z_lock'],text=True))
    w.lens_shading=QComboBox(w);w.lens_shading.hide();w.lens_shading.addItems(['Solid','Fake Glass','Solid + wire','Wire']);w.lens_shading.setToolTip('Show lens surfaces as solid glass, transparent glass, or wire outlines.')
    w.glass_opacity=numeric(10,70,'%',1,display=True,step=1.,default=25.);w.glass_opacity.setValue(25);w.glass_opacity.setMaximumWidth(115);w.glass_opacity.setToolTip('Fake glass opacity, 10 to 70%. This only changes the layout view.')
    def set_shading(value):
        w.session.view_state['layout_shading']=value;w.preview_tools.remember('layout_shading',value)
        w.lens_view.shading=value;w.lens_view.solid=value!='Wire';w.lens_view.wire=value in ('Solid + wire','Wire');w.glass_opacity.setVisible(value=='Fake Glass');w.lens_view.update()
    def opacity(value):
        w.session.view_state['glass_opacity']=value;w.preview_tools.remember('glass_opacity',value);w.lens_view.glass_opacity=value/100;w.lens_view.update()
    w.lens_shading.currentTextChanged.connect(set_shading);w.glass_opacity.valueChanged.connect(opacity);w.lens_view.solid=True;w.lens_view.wire=False
    # Shading, glass opacity and standard views share one View menu; the combo
    # stays as the state holder that sync() and the menu both use.
    from PySide6.QtWidgets import QMenu,QToolButton,QWidgetAction
    from PySide6.QtGui import QActionGroup
    # The combo holds the stored shading keys; the menu shows their captions.
    menu=QMenu(w);shading_group=QActionGroup(menu);shading_actions={}
    menu.addSection('Shading')
    for name in ('Solid','Fake Glass','Solid + wire','Wire'):
        action=menu.addAction('Fake glass' if name=='Fake Glass' else name);action.setCheckable(True);shading_group.addAction(action);shading_actions[name]=action
        action.triggered.connect(lambda checked=False,n=name:w.lens_shading.setCurrentText(n))
    opacity_row=QWidget();opacity_layout=QHBoxLayout(opacity_row);opacity_layout.setContentsMargins(24,2,12,2);opacity_layout.addWidget(QLabel('Glass opacity'));opacity_layout.addWidget(w.glass_opacity)
    opacity_action=QWidgetAction(menu);opacity_action.setDefaultWidget(opacity_row);menu.addAction(opacity_action)
    menu.addSection('Standard views')
    def view(value):
        if value=='Frame selected':w.lens_view.frame_selection()
        elif value=='Frame all':w.lens_view.fit_view()
        else:w.layout_mode.setCurrentText('3D');w.lens_view.standard_view(value)
    for name in ('Isometric','Front','Side','Top'):menu.addAction(name).triggered.connect(lambda checked=False,n=name:view(n))
    menu.addSeparator()
    for name in ('Frame selected','Frame all'):menu.addAction(name).triggered.connect(lambda checked=False,n=name:view(n))
    def prepare():
        current=w.lens_shading.currentText()
        for name,action in shading_actions.items():action.setChecked(name==current)
        opacity_row.setVisible(current=='Fake Glass');w.glass_opacity.setVisible(current=='Fake Glass')
    menu.aboutToShow.connect(prepare)
    view_button=w.layout_view_menu=QToolButton();view_button.setText('View');view_button.setIcon(icon('layout'));view_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);view_button.setPopupMode(QToolButton.InstantPopup);view_button.setMenu(menu)
    view_button.setToolTip('Shading and standard views of the layout');view_button.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
    nav_row.addWidget(view_button)
    w.scene_controls=SceneControls(w)
    from .flare_tools import FlareTools
    w.flare_tools=FlareTools(w)
    scene_layout=w.render_scene_layout
    scene_layout.insertWidget(scene_layout.indexOf(w.lighting_group)+1,w.scene_controls.widget)
    # Display options change how the image is shown, not the optics; they live
    # in one drop-down instead of a permanent strip under the image.
    from PySide6.QtWidgets import QFormLayout,QMenu,QToolButton,QWidgetAction
    options=QWidget();form=QFormLayout(options);form.setContentsMargins(12,10,12,10)
    desqueeze_row=QWidget();layout=QHBoxLayout(desqueeze_row);layout.setContentsMargins(0,0,0,0)
    preset=w.desqueeze_preset=QComboBox();preset.addItems(['1×','1.33×','1.5×','1.8×','2×','Custom']);layout.addWidget(preset)
    w.desqueeze=numeric(1,4,' ×',display=True,step=.05,default=1.);w.desqueeze.valueChanged.connect(lambda value:w.edit_preview('desqueeze',value));layout.addWidget(w.desqueeze)
    preset.textActivated.connect(lambda value:w.desqueeze.setValue(float(value.rstrip('×'))) if value!='Custom' else None)
    form.addRow('Desqueeze',desqueeze_row)
    w.export_desqueezed=QCheckBox('Desqueeze saved images');w.export_desqueezed.setToolTip('Save images with the selected horizontal desqueeze. Leave off to export sensor pixels.');w.export_desqueezed.toggled.connect(lambda _:w.refresh(update_lens=False));form.addRow(w.export_desqueezed)
    w.denoise=QCheckBox('Denoise');w.fireflies=QCheckBox('Firefly cleanup')
    for widget,key in [(w.denoise,'display_denoise'),(w.fireflies,'display_fireflies')]:widget.toggled.connect(lambda value,k=key:w.edit_preview(k,value));form.addRow(widget)
    menu=QMenu(w);holder=QWidgetAction(menu);holder.setDefaultWidget(options);menu.addAction(holder)
    display=w.display_options=QToolButton();display.setText('Display');display.setPopupMode(QToolButton.InstantPopup);display.setMenu(menu)
    display.setToolTip('Desqueeze, denoise and firefly cleanup for the displayed image');display.setAccessibleName('Display options')
    row=w.render_header_row;row.insertWidget(row.count()-1,display)
    c['help'].triggered.disconnect();c['help'].setText('Search help…');c['help'].setToolTip('Search the help topics (F1)');c['help'].setStatusTip('Search the help topics');c['help'].triggered.connect(lambda:show_help(w))
    c.add('workflow_guide','Getting started',lambda:guide(w),'info')
    def retry_gpu():
        from ..startup import clear_fallback
        clear_fallback();w.statusBar().showMessage('GPU probes will run again on the next application launch.')
    c.add('retry_gpu','Retry GPU on next launch',retry_gpu,'refresh')
    from ..help_topics import topic_for
    for key,action in c.actions.items():
        # Help topics stay in Help (F1); tooltips keep their short description.
        topic=topic_for(action.text())
        if topic:action.setProperty('help_topic',topic)
    attach_help(w)
