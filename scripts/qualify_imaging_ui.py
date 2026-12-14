import sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.argv.append('--smoke')
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from studio.app import Window,STYLE
app=QApplication(sys.argv);app.setStyle('Fusion');app.setStyleSheet(STYLE);w=Window();w.resize(1280,800);w.show()
output=Path('validation/imaging-ui');output.mkdir(exist_ok=True)
def capture():
    w.grab().save(str(output/('workspace-scale-'+os.environ.get('QT_SCALE_FACTOR','1')+'.png')))
    # Analysis conditions are edited in the inspector's Analysis tab.
    w.show_analysis_conditions();app.processEvents()
    w.properties.grab().save(str(output/'conditions.png'));w.close()
QTimer.singleShot(4500,capture);app.exec()
