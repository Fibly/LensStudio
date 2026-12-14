import time
from PySide6.QtWidgets import QApplication
from studio.jobs import Jobs


def test_result_presentation_failure_still_finishes_and_releases_job():
    app=QApplication.instance() or QApplication([]);finished=[];failed=[]
    def done(*args):raise OSError('injected presentation failure')
    jobs=Jobs(done,lambda *args:failed.append(args),finished=lambda *args:finished.append(args))
    jobs.submit(1,'analysis',lambda c:42)
    deadline=time.monotonic()+3
    while not finished and time.monotonic()<deadline:app.processEvents();time.sleep(.001)
    jobs.close()
    assert len(finished)==1 and finished[0][-1]=='failed'
    assert failed and 'presentation failure' in failed[0][-1]
    assert not jobs.pending and not jobs.active
