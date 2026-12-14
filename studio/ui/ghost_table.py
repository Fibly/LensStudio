"""Visible-row formatting of immutable flare summaries, without cell objects."""
import numpy as np
from PySide6.QtCore import Qt,QAbstractTableModel,Signal
from PySide6.QtWidgets import QTableView

class GhostModel(QAbstractTableModel):
    headings=('Path','Relative energy','Rays')
    def __init__(self,parent=None):
        super().__init__(parent);self.paths=();self.values=np.empty((0,2));self.rgb_energy=False
    def rowCount(self,parent=None):return 0 if parent is not None and parent.isValid() else len(self.paths)
    def columnCount(self,parent=None):return 0 if parent is not None and parent.isValid() else 3
    def headerData(self,section,orientation,role=Qt.DisplayRole):
        if role==Qt.DisplayRole:return self.headings[section] if orientation==Qt.Horizontal else section+1
        if role==Qt.ToolTipRole and orientation==Qt.Horizontal:
            return ('Surfaces where the light reflects, numbered from 1',
                    'Sum of linear RGB irradiance integrated over the sensor' if self.rgb_energy
                    else 'Energy on the sensor relative to unit incident pupil power',
                    'Traced vertices that reach the sensor; unavailable measurements are shown as a dash')[section]
    def data(self,index,role=Qt.DisplayRole):
        if not index.isValid():return
        if role==Qt.TextAlignmentRole:return int(Qt.AlignLeft|Qt.AlignVCenter)
        if role==Qt.DisplayRole:
            row,col=index.row(),index.column()
            # Surfaces are numbered from 1, as everywhere in the interface.
            # Energies share one scientific format so the column reads and compares evenly.
            if col == 0:return ' · '.join(str(surface+1) for surface in self.paths[row])
            value = self.values[row, col-1]
            if not np.isfinite(value):return 'Not measured'
            return f'{value:.2e}' if col == 1 else str(int(value))
        if role==Qt.ToolTipRole and index.column()==1:return f'{self.values[index.row(),0]:.6g}'
    def set_metrics(self,metrics):
        paths=tuple(tuple(m['path']) for m in metrics)
        self.rgb_energy = any(m.get('energy_rgb') for m in metrics)
        values=np.asarray([(m.get('energy'),m.get('valid_rays')) for m in metrics],float).reshape(-1,2)
        values.setflags(write=False)
        if paths!=self.paths:
            self.beginResetModel();self.paths=paths;self.values=values;self.endResetModel()
        else:
            self.values=values
            if paths:self.dataChanged.emit(self.index(0,1),self.index(len(paths)-1,2),[Qt.DisplayRole])

class GhostTable(QTableView):
    cellClicked=Signal(int,int)
    def __init__(self):
        super().__init__();self.setModel(GhostModel(self))
        self.clicked.connect(lambda index:self.cellClicked.emit(index.row(),index.column()))
    def set_metrics(self,metrics):self.model().set_metrics(metrics)
    def setRowCount(self,count):
        if count!=0:raise ValueError('Set flare metrics instead of allocating rows')
        self.set_metrics([])
    def rowCount(self):return self.model().rowCount()
