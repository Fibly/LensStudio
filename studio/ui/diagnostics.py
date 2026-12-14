"""Engineering charts with explicit units and responsive plot layouts."""
from PySide6.QtWidgets import QWidget,QMenu,QApplication,QDialog,QVBoxLayout
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtCore import QPointF, QRectF, Qt,Signal
import numpy as np
from .theme import COLORS, SERIES
from .plots import axes, limits, curve, safe_paint


def field_coordinates(rows):
    """One field axis for every row: the signed position along the field line
    when every field lies on one line through the axis, otherwise the field
    magnitude. Returns (coordinates, radial unit vectors, axis label)."""
    # The launch direction is (tan fx, tan fy, 1): directions and polar
    # angles come from the tangents, not from the angle pair.
    fields = np.array([[r['field_deg'], r.get('field_y_deg', 0.)] for r in rows], float).reshape(-1, 2)
    tangents = np.tan(np.deg2rad(fields))
    norms = np.hypot(tangents[:, 0], tangents[:, 1])
    polar = np.rad2deg(np.arctan(norms))
    radial = np.divide(tangents, norms[:, None], out=np.zeros_like(tangents), where=norms[:, None] > 0)
    if not len(rows) or norms.max() <= 0:
        return polar, radial, 'Field angle · °'
    direction = tangents[np.argmax(norms)] / norms.max()
    along = tangents @ direction
    if np.allclose(tangents - along[:, None] * direction, 0, atol=1e-9 * max(1., norms.max())):
        axis = 0 if abs(direction[0]) >= abs(direction[1]) else 1
        sign = 1. if direction[axis] >= 0 else -1.
        # Along one line, lateral color is measured in a single direction, so
        # fields on either side of the axis read consistently.
        radial = np.tile(direction * sign, (len(rows), 1))
        label = ('Field X · °', 'Field Y · °')[axis] if abs(abs(direction[axis]) - 1) < 1e-12 else 'Field angle along the field line · °'
        return np.sign(along) * sign * polar, radial, label
    return polar, radial, 'Field angle · °'


def pupil_text(info):
    """The paraxial pupil summary as readable lines."""
    if not info.get('explicit_stop') or 'entrance' not in info:
        return info.get('note', '')
    lines = [f'Aperture stop: surface {info["stop_surface"]}, radius {info["stop_radius_mm"]:.4g} mm']
    if info.get('qualified') is False and info.get('note'):
        return '\n'.join([*lines, info['note']])
    for name in ('entrance', 'exit'):
        parts = []
        for axis, value in zip('XY', info[name]):
            if value.get('valid'):
                parts.append(f'{axis} at z {value["z_mm"]:.4g} mm, diameter {2*value["radius_mm"]:.4g} mm, magnification {value["magnification"]:.4g}')
            else:
                parts.append(f'{axis} {value.get("note", "not resolved").lower()}')
        lines.append(name.capitalize() + ' pupil: ' + '; '.join(parts))
    numbers = [f'{axis} {value:.3g}' for axis, value in zip('XY', info.get('f_number_xy', [])) if value is not None]
    if numbers:
        lines.append('Paraxial f-number: ' + ', '.join(numbers))
    return '\n'.join(lines)


class DiagnosticCharts(QWidget):
    conditionSelected=Signal(int)
    CHARTS = ('field_curvature', 'distortion', 'transmission', 'lateral_color')

    def __init__(self, only=None):
        super().__init__()
        # only: one chart key from CHARTS shown alone (an Analysis area of that type).
        self.only = only
        self.result = None;self.index=0;self.sample_points=[];self.reference=None;self.setMouseTracking(True);self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('Linked field performance charts');self.setAccessibleDescription('Select a plotted sample to link its field, wavelength, launch pupil and numerical row. Numerical values are also available in the ray analysis table.')
        from .theme import scaled
        self.setMinimumHeight(scaled(160) if only else scaled(560))

    def resizeEvent(self, event):
        from .theme import scaled
        if not self.only:
            self.setMinimumHeight(scaled(560) if self.width() >= 680 else scaled(1040))
        super().resizeEvent(event)

    def mouseMoveEvent(self,event):
        if self.sample_points:
            screen,index,key,value=min(self.sample_points,key=lambda row:(row[0]-event.position()).manhattanLength())
            if (screen-event.position()).manhattanLength()<35:
                row=self.result['rows'][index]
                self.setToolTip(f'{key}: {value:.6g}\nField {row["field_deg"]:g}°, {row.get("field_y_deg",0.):g}° · {row["wavelength_um"]:.4g} µm\nCondition {index+1}')
    def mousePressEvent(self,event):
        if self.sample_points:
            screen,index,_,_=min(self.sample_points,key=lambda row:(row[0]-event.position()).manhattanLength())
            if (screen-event.position()).manhattanLength()<35:self.conditionSelected.emit(index)

    @safe_paint
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(COLORS['surface.canvas']))
        if not self.result:
            p.setPen(QColor(COLORS['text.secondary']))
            p.drawText(self.rect(), Qt.AlignCenter, 'Calculate ray analysis to inspect field performance')
            return
        rows = self.result['rows'];self.sample_points=[]
        coordinate, radial, field_label = field_coordinates(rows)
        waves = sorted({r['wavelength_um'] for r in rows})
        # Chromatic differences are relative to the analysis reference wavelength.
        reference = min(waves, key=lambda w: abs(w-self.reference)) if self.reference is not None else waves[len(waves)//2]
        centroids = np.array([[r['centroid_x_mm'], r['centroid_y_mm']] for r in rows], float)
        reference_centroid = {}
        for i, r in enumerate(rows):
            if r['wavelength_um'] == reference:
                reference_centroid[(r['field_deg'], r.get('field_y_deg', 0.))] = centroids[i]

        def lateral(i):
            r = rows[i];base = reference_centroid.get((r['field_deg'], r.get('field_y_deg', 0.)))
            return float((centroids[i]-base)@radial[i]) if base is not None else np.nan
        wave_labels = [f'{w:.4g} µm' for w in waves]
        # Parabasal focus is the conventional field curvature; results without
        # chief-ray probes fall back to the finite-aperture directional focus.
        parabasal = any(np.isfinite(r.get('parabasal_tangential_focus_mm', np.nan)) for r in rows)
        keys = ('parabasal_tangential_focus_mm', 'parabasal_sagittal_focus_mm') if parabasal else ('tangential_focus_shift_mm', 'sagittal_focus_shift_mm')
        specs = [
            ('Field curvature' if parabasal else 'Field curvature · finite-aperture RMS', 'Focus shift · mm', 1, [(keys[0], Qt.SolidLine, 'Tangential'), (keys[1], Qt.DashLine, 'Sagittal')], None),
            ('Distortion', 'Distortion · %', 1, [('distortion_percent', Qt.SolidLine, '')], None),
            ('Geometric transmission', 'Transmitted fraction', 1, [('throughput_fraction', Qt.SolidLine, '')], (0., 1.)),
            (f'Lateral color · relative to {reference:.4g} µm', 'Shift along field · µm', 1000, [(lateral, Qt.SolidLine, '')], None),
        ]
        if self.only:
            specs = [specs[self.CHARTS.index(self.only)]]
        cols = 1 if self.only else 2 if self.width() >= 680 else 1
        height = self.height() / (len(specs)//cols if self.only is None else 1)
        order = np.argsort(coordinate, kind='stable')
        for index, (title, unit, factor, series, fixed) in enumerate(specs):
            curves = []
            for wi, wavelength in enumerate(waves):
                members = [int(i) for i in order if rows[i]['wavelength_um'] == wavelength]
                for key, style, tag in series:
                    values = [(coordinate[i], (key(i) if callable(key) else rows[i].get(key, np.nan))*factor) for i in members]
                    curves.append((wi, style, tag, members, values))
            allpoints = np.asarray([point for entry in curves for point in entry[4]], float)
            if not len(allpoints):
                continue
            low, high = limits(allpoints)
            rect = QRectF((index % cols)*self.width()/cols, (index//cols)*height, self.width()/cols, height)
            legends = list(wave_labels);styles = [Qt.SolidLine]*len(waves);colors = [SERIES[i % len(SERIES)] for i in range(len(waves))]
            if len(series) > 1:
                legends += ['Tangential', 'Sagittal'];styles += [Qt.SolidLine, Qt.DashLine];colors += [COLORS['text.secondary']]*2
            plot, point = axes(p, rect, low, high, title, field_label, unit, legends, ylim=fixed, styles=styles, colors=colors)
            for wi, style, tag, members, values in curves:
                curve(p, values, point, SERIES[wi % len(SERIES)], plot, True, style)
                for value, row_index in zip(values, members):
                    if np.isfinite(value).all():
                        screen = point(value);self.sample_points.append((screen, row_index, (tag+' · ' if tag else '')+unit, value[1]))
                        if row_index == self.index:p.setPen(QPen(QColor(COLORS['text.primary']), 1.5));p.setBrush(Qt.NoBrush);p.drawEllipse(screen, 5, 5)


class PupilMap(QWidget):
    conditionSelected=Signal(int)
    def __init__(self):
        super().__init__()
        self.result = None
        self.index = 0
        # The drawing scales to the widget, so a short area shrinks it instead of clipping it.
        self.setMinimumHeight(140)
        self.samples=[];self.setMouseTracking(True);self.setFocusPolicy(Qt.StrongFocus);self.setAccessibleName('Launch pupil samples');self.setAccessibleDescription('Pointer inspection identifies pupil coordinates and transmission. Arrow keys select the linked optical condition.')
        self.setContextMenuPolicy(Qt.CustomContextMenu);self.customContextMenuRequested.connect(self.numerical_menu)
    def mouseMoveEvent(self,event):
        if self.samples:
            screen,xy,valid=min(self.samples,key=lambda row:(row[0]-event.position()).manhattanLength())
            if (screen-event.position()).manhattanLength()<30:self.setToolTip(f'Pupil XY: {xy[0]:.12g}, {xy[1]:.12g} mm · '+('transmitted' if valid else 'clipped'))
    def keyPressEvent(self,event):
        if self.result and event.key() in (Qt.Key_Left,Qt.Key_Right):self.conditionSelected.emit(max(0,min(len(self.result['rows'])-1,self.index+(-1 if event.key()==Qt.Key_Left else 1))))
        else:super().keyPressEvent(event)
    def numerical_menu(self,pos):
        if not self.result or not self.result.get('pupils'):return
        menu=QMenu(self);action=menu.addAction('Inspect pupil numerical samples')
        if menu.exec(self.mapToGlobal(pos))==action:
            from .data_table import DataTable
            entry=self.result['pupils'][self.index];dialog=QDialog(self);dialog.setWindowTitle('Launch pupil · mm');dialog.resize(600,450);layout=QVBoxLayout(dialog);table=DataTable();table.set_records(['X · mm','Y · mm','Transmitted'],[[*xy,bool(valid)] for xy,valid in zip(entry['xy'],entry['valid'])]);layout.addWidget(table);dialog.show();self.data_dialog=dialog

    @safe_paint
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(COLORS['surface.canvas']))
        if not self.result or not self.result.get('pupils'):
            p.setPen(QColor(COLORS['text.secondary']))
            p.drawText(self.rect(), Qt.AlignCenter, 'Run ray analysis (F5) to show the launch pupil.')
            return
        entry = self.result['pupils'][min(self.index, len(self.result['pupils'])-1)]
        xy = entry['xy']
        radius = max(float(np.max(abs(xy))), 1e-9)
        row = self.result['rows'][min(self.index, len(self.result['rows'])-1)]
        p.setPen(QColor(COLORS['text.primary']))
        room = max(0, self.width() - 24)
        metrics = p.fontMetrics()
        p.drawText(12, 22, metrics.elidedText(f'Launch pupil · {row["field_deg"]:g}°' + (f', {row["field_y_deg"]:g}°' if row.get('field_y_deg') else '') + f' · {row["wavelength_um"]:.4g} µm', Qt.ElideRight, room))
        p.setPen(QColor(COLORS['text.secondary']))
        p.drawText(12, 43, metrics.elidedText(f'{sum(entry["valid"])} / {len(xy)} transmitted · dots transmitted, crosses clipped', Qt.ElideRight, room))
        center = QPointF(self.width()/2, (self.height()+45)/2)
        scale = min(self.width()-30, self.height()-75)*.45/radius
        p.setPen(QPen(QColor(COLORS['border.default']), 1, Qt.DashLine))
        p.drawLine(QPointF(center.x()-radius*scale, center.y()), QPointF(center.x()+radius*scale, center.y()))
        p.drawLine(QPointF(center.x(), center.y()-radius*scale), QPointF(center.x(), center.y()+radius*scale))
        self.samples=[]
        for point, valid in zip(xy, entry['valid']):
            screen=QPointF(center.x()+point[0]*scale, center.y()-point[1]*scale)
            # Shape as well as colour distinguishes clipped samples.
            if valid:
                p.setPen(Qt.NoPen);p.setBrush(QColor(COLORS['state.success']));p.drawEllipse(screen,2,2)
            else:
                p.setPen(QPen(QColor(COLORS['state.error']),1.2));p.setBrush(Qt.NoBrush)
                p.drawLine(screen+QPointF(-2.5,-2.5),screen+QPointF(2.5,2.5));p.drawLine(screen+QPointF(-2.5,2.5),screen+QPointF(2.5,-2.5))
            self.samples.append((screen,point,valid))
        p.setPen(QColor(COLORS['text.secondary']))
        p.drawText(12, self.height()-8, metrics.elidedText(f'Pupil coordinates · mm     extent ±{radius:.4g}', Qt.ElideRight, room))


class NumericalPlot(QWidget):
    inspected=Signal(object)
    def __init__(self, title, curves=None, scatter=None, x_label='', y_label=''):
        super().__init__()
        self.title = title
        self.curves = curves or []
        self.scatter = scatter
        self.x_label = x_label
        self.y_label = y_label
        self.setMinimumSize(260, 180);self.failed_points=[];self.hover=None;self.sample_points=[]
        # Optional fixed ranges, and per-curve line styles and colours by name.
        self.xlim=None;self.ylim=None;self.styles={};self.colors={};self.note=''
        # Shown before anything is plotted; samples that are all non-finite say so instead.
        self.empty_text='No data yet'
        self.setMouseTracking(True);self.setFocusPolicy(Qt.StrongFocus);self.setAccessibleName(title);self.setAccessibleDescription(x_label+'; '+y_label+'. Inspect samples with the pointer; open the numerical table from the context menu.')
        self.setContextMenuPolicy(Qt.CustomContextMenu);self.customContextMenuRequested.connect(self.context_menu)

    def context_menu(self,pos):
        # Copy the sample nearest the menu position, not the last hover tooltip.
        menu=QMenu(self);menu.addAction('Inspect numerical samples',self.numerical_table)
        record=min(self.sample_points,key=lambda pair:(pair[0]-QPointF(pos)).manhattanLength())[1] if self.sample_points else None
        text=record['curve']+' · '+', '.join(f'{v:.12g}' for v in record['xy'])+(' · value '+str(record['value']) if 'value' in record else '') if record else ''
        copy=menu.addAction('Copy sample values',lambda:QApplication.clipboard().setText(text))
        copy.setEnabled(record is not None);menu.exec(self.mapToGlobal(pos))

    def numerical_table(self):
        from .data_table import DataTable
        dialog=QDialog(self);dialog.setWindowTitle(self.title+' · numerical samples');dialog.resize(700,480);layout=QVBoxLayout(dialog);table=DataTable(['Curve',self.x_label,self.y_label]);layout.addWidget(table)
        rows=[[name,*list(point)] for name,values in self.curves for point in values]
        if self.scatter is not None:rows=[['Map',*list(point),float(value)] for point,value in zip(*self.scatter)]
        table.set_records(['Curve',self.x_label,self.y_label,*(['Map value'] if self.scatter is not None else [])],rows);dialog.show();self.data_dialog=dialog

    def mouseMoveEvent(self,event):
        if not self.sample_points:return
        screen,record=min(self.sample_points,key=lambda pair:(pair[0]-event.position()).manhattanLength())
        if (screen-event.position()).manhattanLength()<40:
            if self.hover!=screen:
                self.hover=screen;self.setToolTip(record['curve']+' · '+', '.join(f'{v:.12g}' for v in record['xy'])+(' · value '+str(record['value']) if 'value' in record else ''));self.inspected.emit(record);self.update()
        elif self.hover is not None:
            # Away from every sample: clear the stale marker and tooltip.
            self.hover=None;self.setToolTip('');self.update()

    def leaveEvent(self,event):self.hover=None;self.update();super().leaveEvent(event)

    @safe_paint
    def paintEvent(self, event):
        # The plot body is cached; pointer motion only repaints the marker.
        key=(self.width(),self.height(),self.devicePixelRatioF(),id(self.curves),self.xlim,self.ylim,self.note,tuple(sorted(self.styles.items(),key=str)),tuple(sorted(self.colors.items(),key=str)),tuple(len(c[1]) for c in self.curves),id(self.scatter),len(self.failed_points),self.title,getattr(self,'value_label',None))
        if key!=getattr(self,'_body_key',None) or getattr(self,'_body',None) is None:
            from PySide6.QtGui import QPixmap
            ratio=self.devicePixelRatioF();body=QPixmap(round(self.width()*ratio),round(self.height()*ratio));body.setDevicePixelRatio(ratio)
            painter=QPainter(body)
            try:self._plot=self.paint_body(painter)
            finally:painter.end()
            self._body=body;self._body_key=key
        p=QPainter(self);p.drawPixmap(0,0,self._body)
        plot=getattr(self,'_plot',None)
        if self.hover is not None and plot is not None:
            p.setPen(QPen(QColor(COLORS['accent']),1,Qt.DashLine));p.drawLine(QPointF(self.hover.x(),plot.top()),QPointF(self.hover.x(),plot.bottom()));p.drawLine(QPointF(plot.left(),self.hover.y()),QPointF(plot.right(),self.hover.y()))

    def paint_body(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        arrays = [np.asarray(c[1], float) for c in self.curves]
        if self.scatter is not None:
            arrays = [np.asarray(self.scatter[0], float)]
        if len(self.failed_points):arrays.append(np.asarray(self.failed_points,float))
        p.fillRect(self.rect(), QColor(COLORS['surface.canvas']))
        if not arrays or not any(len(a) for a in arrays):
            p.setPen(QColor(COLORS['text.secondary']))
            p.drawText(self.rect(), Qt.AlignCenter, 'No finite samples to display' if self.curves or self.scatter is not None else self.empty_text)
            return None
        low, high = limits(np.concatenate(arrays))
        names=[c[0] for c in self.curves];colors=[self.colors.get(name,SERIES[i % len(SERIES)]) for i,name in enumerate(names)]
        plot, point = axes(p, QRectF(self.rect()), low, high, self.title, self.x_label, self.y_label, names, xlim=self.xlim, ylim=self.ylim, styles=[self.styles.get(name,Qt.SolidLine) for name in names], colors=colors)
        self.sample_points=[]
        if self.note:
            p.setPen(QColor(COLORS['text.secondary']));p.drawText(QRectF(self.rect().left()+12,self.rect().top()+8,self.rect().width()-24,22),Qt.AlignRight|Qt.AlignVCenter,self.note)
        for i, (_, values) in enumerate(self.curves):
            curve(p, values, point, colors[i], plot, False, self.styles.get(names[i],Qt.SolidLine))
            for value in values:
                if np.isfinite(value).all():self.sample_points.append((point(value),{'curve':self.curves[i][0],'xy':list(value)}))
        if self.scatter is not None:
            xy, values = self.scatter
            finite = np.isfinite(xy).all(1) & np.isfinite(values)
            span = max(float(np.max(abs(values[finite]))) if np.any(finite) else 0., 1e-12)
            p.save()
            p.setClipRect(plot)
            for v, value in zip(xy[finite], values[finite]):
                fraction = (float(value)/span+1)/2
                p.setPen(Qt.NoPen)
                p.setBrush(QColor.fromRgbF(.3+.65*fraction, .45, .95-.6*fraction))
                p.drawEllipse(point(v), 2.5, 2.5)
                self.sample_points.append((point(v),{'curve':'Map','xy':v.tolist(),'value':float(value)}))
            p.restore()
            p.setPen(QColor(COLORS['text.secondary']))
            p.drawText(12, 46, f'Map value · ±{span:.4g} · '+getattr(self,'value_label','native report units'))
        p.setPen(QPen(QColor(COLORS['state.error']),2))
        for value in self.failed_points:
            at=point(value);p.drawLine(at+QPointF(-4,-4),at+QPointF(4,4));p.drawLine(at+QPointF(-4,4),at+QPointF(4,-4))
        return plot
