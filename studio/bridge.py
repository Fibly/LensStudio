import json,secrets,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from PySide6.QtCore import QTimer

def payload(p):
    from .exchange import lenssim_values
    return lenssim_values(p)

class StateServer:
    def __init__(self):
        self.token=secrets.token_urlsafe(32);self.state={'revision':-1,'values':{}};self.status='Waiting for Blender';self.last_contact=0.;self.applied_revision=-1;self.lock=threading.Lock();owner=self
        self.viewport_contact=0.;self.viewport_rendered=False;self.connected=False
        self.companion_version='';self.blender_version='';self.camera_identity=''
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def auth(self):
                # Bytes comparison: a header with non-ASCII text is refused, not an error.
                try:supplied=self.headers.get('Authorization','').encode('ascii')
                except UnicodeEncodeError:supplied=b''
                if not secrets.compare_digest(supplied,('Bearer '+owner.token).encode('ascii')):self.send_error(401);return False
                return True
            def do_GET(self):
                if not self.auth():return
                if self.path not in ('/state','/capabilities'):self.send_error(404);return
                with owner.lock:
                    owner.last_contact=time.monotonic()
                    from .runtime import VERSION
                    data=json.dumps(owner.state if self.path=='/state' else {'protocols':[1],'studio_version':VERSION,'minimum_companion':'0.1.1','viewport_pause':True,'camera_identity':True,'published_revision':owner.state['revision'],'units':{'length':'mm','angle':'degrees'}}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def do_POST(self):
                if not self.auth():return
                if self.path!='/status':self.send_error(404);return
                try:length=int(self.headers.get('Content-Length','0'))
                except ValueError:self.send_error(400);return
                if not 0<length<8192:self.send_error(400);return
                try:
                    report=json.loads(self.rfile.read(length))
                    status=str(report.get('status',''))[:1000];revision=report.get('applied_revision',-1)
                    rendered=report.get('viewport_rendered',False);connected=report.get('connected',True)
                    if type(rendered) is not bool or type(connected) is not bool or type(revision) is not int:raise ValueError('Invalid status fields')
                    companion=report.get('companion_version','');blender=report.get('blender_version','');camera=report.get('camera_identity','')
                    if any(not isinstance(value,str) or len(value)>256 for value in (companion,blender,camera)):raise ValueError('Invalid companion identity')
                except Exception:self.send_error(400);return
                with owner.lock:
                    owner.status=status;owner.applied_revision=revision;owner.last_contact=time.monotonic()
                    owner.viewport_contact=owner.last_contact;owner.viewport_rendered=rendered;owner.connected=connected
                    owner.companion_version=companion;owner.blender_version=blender;owner.camera_identity=camera
                self.send_response(204);self.end_headers()
        class Server(ThreadingHTTPServer):
            daemon_threads=True
            def get_request(self):
                connection,address=super().get_request();connection.settimeout(2);return connection,address
        self.server=Server(('127.0.0.1',0),Handler);self.thread=threading.Thread(target=lambda:self.server.serve_forever(poll_interval=.05),daemon=True);self.thread.start()
    def update(self,p,revision):
        values=payload(p)
        count=sum(k.startswith('r') and k[1:].isdigit() for k in values)
        with self.lock:
            if revision<self.state['revision']:return
            self.state={'protocol':1,'revision':revision,'values':values,'surface_count':count}
    def connection_status(self):
        with self.lock:
            if not self.last_contact:return 'Waiting for Blender'
            if time.monotonic()-self.last_contact>5 or not self.connected:return 'Disconnected / waiting to reconnect'
            identity=f' | companion {self.companion_version or "legacy"} | Blender {self.blender_version or "version unreported"} | camera {self.camera_identity or "identity unreported"}'
            return f'{self.status} | published {self.state["revision"]}, applied {self.applied_revision}'+identity
    def rendered_viewport_active(self):
        # Only a fresh main-thread viewport report leases the pause, never GET polling.
        with self.lock:return self.connected and self.viewport_rendered and time.monotonic()-self.viewport_contact<2
    def close(self):self.server.shutdown();self.server.server_close();self.thread.join(timeout=2)

class Bridge:
    def __init__(self,window):
        self.window=window;self.server=StateServer();self.pending=None;self.timer=QTimer(window);self.timer.setSingleShot(True);self.timer.timeout.connect(self.flush)
        self.monitor=QTimer(window);self.monitor.timeout.connect(self.poll_viewport);self.monitor.start(300)
    def poll_viewport(self):
        if not self.window.closing:self.window.set_blender_preview_paused(self.server.rendered_viewport_active())
    def close(self):
        self.monitor.stop();self.timer.stop();self.server.close()
    def schedule(self,p,revision):self.pending=(p.clone(),revision);self.timer.start(250)
    def flush(self):
        try:
            self.server.update(*self.pending)
            # Only a connected Blender receives the design; before that there is nothing to report.
            if self.server.last_contact:self.window.statusBar().showMessage('Design ready for Blender · '+self.server.status)
        except ValueError as e:self.window.statusBar().showMessage('Blender compatibility: '+str(e))
    def show_setup(self):
        self.schedule(self.window.p,self.window.revision)
        from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QLineEdit,QDialogButtonBox,QHBoxLayout,QPushButton,QApplication,QCheckBox
        d=QDialog(self.window);d.setWindowTitle('Connect Blender');layout=QVBoxLayout(d);layout.addWidget(QLabel('In Blender, install lens_studio_bridge.zip from the Lens Studio folder with Edit > Preferences > Get Extensions > Install from Disk.\nSelect a Lens Sim camera, then enter the port and session token below in its Lens Studio panel (Camera properties).\nAutomatic previews pause while that camera uses Rendered viewport.'))
        for label,value in [('Port',str(self.server.server.server_port)),('Token',self.server.token)]:
            layout.addWidget(QLabel(label));field=QLineEdit(value);field.setReadOnly(True);row=QHBoxLayout();row.addWidget(field);copy=QPushButton('Copy');copy.clicked.connect(lambda checked=False,v=value:QApplication.clipboard().setText(v));row.addWidget(copy);layout.addLayout(row)
            if label=='Token':
                field.setEchoMode(QLineEdit.Password);reveal=QCheckBox('Show session token');reveal.toggled.connect(lambda checked,f=field:f.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password));layout.addWidget(reveal)
        status=QLabel(self.server.connection_status());layout.addWidget(status);timer=QTimer(d);timer.timeout.connect(lambda:status.setText(self.server.connection_status()));timer.start(300);buttons=QDialogButtonBox(QDialogButtonBox.Close);buttons.rejected.connect(d.reject);layout.addWidget(buttons)
        try:d.exec()
        finally:
            from .ui.dialogs import delete_dialog
            delete_dialog(d)
