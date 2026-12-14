import threading
import logging
import time
from collections import deque
from PySide6.QtCore import QObject, Signal, Slot, QRunnable, QThreadPool, QTimer
import shiboken6

_local = threading.local()
PREVIEW_KINDS = ('render','draft','flare','flare_fast','flare_refine','flare_physical')


def base_kind(kind):
    """Kinds submitted with exclusive=False carry a '#identity' suffix."""
    return kind.split('#', 1)[0]


class Signals(QObject):
    terminal = Signal(int, int, str, str, object)
    progress = Signal(int, str, str)

class Job(QRunnable):
    def __init__(self, identity, revision, kind, fn, cancel, signals):
        super().__init__()
        self.setAutoDelete(False)
        self.identity, self.revision, self.kind = identity, revision, kind
        self.fn, self.cancel, self.signals = fn, cancel, signals;self.resource='analysis'
        self.submitted_time=time.perf_counter();self.started_time=None;self.acquired_time=None;self.finished_time=None
    def run(self):
        status, result = 'cancelled', None
        _local.job = self
        self.started_time=time.perf_counter()
        try:
            if not self.cancel.is_set():
                from .services.resources import BUDGET
                with BUDGET.operation(self.resource,self.cancel):
                    self.acquired_time=time.perf_counter();result = self.fn(self.cancel)
                status = 'cancelled' if self.cancel.is_set() else 'done'
        except Exception as e:
            if not isinstance(e,InterruptedError):logging.getLogger('LensStudio').exception('Calculation failed: %s',self.kind)
            from .errors import JobError
            status, result = ('cancelled' if self.cancel.is_set() else 'failed'), JobError.from_exception(e)
        finally:
            _local.job = None
            self.finished_time=time.perf_counter()
            self.result=result
            self.signals.terminal.emit(self.identity, self.revision, self.kind, status, result)

class Jobs(QObject):
    def __init__(self, done, failed, progress=None, finished=None, discarded=None):
        super().__init__()
        self.pool = QThreadPool(self); self.pool.setMaxThreadCount(2)
        self.preview_pool=QThreadPool(self);self.preview_pool.setMaxThreadCount(1)
        self.active, self.pending = {}, {}
        self.done, self.failed, self.finished = done, failed, finished
        self.discarded=discarded
        self.identity = 0
        self.timings=deque(maxlen=2048)
        self.closing=False;self.retired=[]
        self.reap_timer=QTimer(self);self.reap_timer.setInterval(200);self.reap_timer.timeout.connect(self._reap)
        self.signals = Signals(self); self.signals.terminal.connect(self._complete)
        if progress: self.signals.progress.connect(progress)
    def progress_callback(self, revision, kind, formatter=None):
        """Progress reporter for the next job of this kind.

        A report is accepted only from the job that is currently active for the
        kind. Inside a worker that is the calling thread's job; from helper
        threads it is the newest job submitted after this callback was created.
        """
        created, last = self.identity, [0.]
        def owner():
            for entry in [self.active.get(k) for k in list(self.active) if base_kind(k) == kind]:
                if entry is None:continue
                job, cancel = entry
                worker = getattr(_local, 'job', None)
                if cancel.is_set():continue
                if worker is job:return job
                if worker is None and job.identity > created:return job
            return None
        def report(iteration, value):
            now = time.monotonic()
            job = owner()
            if job is not None and now-last[0] >= .1:
                last[0] = now
                message = (formatter(iteration, value) if formatter else
                           f'{iteration:,}/{value:,} samples' if kind == 'export' else
                           f'Evaluation {iteration}; search merit {value:.6g}')
                self.signals.progress.emit(revision, job.kind, message)
        def verified(iteration,value):
            job = owner()
            if job is not None:
                self.signals.progress.emit(revision,job.kind,f'Evaluation {iteration}; '+(f'CPU verified merit {value:.6g}' if value is not None else 'CPU verification did not converge'))
        report.verified=verified
        return report
    def submit(self, revision, kind, fn, *, resource=None, exclusive=True):
        """Queue fn(cancel). An exclusive submission replaces the pending job of
        the same kind; exports and other user-requested outputs pass
        exclusive=False so a second request never silently cancels the first."""
        if self.closing:return None
        self.identity += 1
        if exclusive:self.cancel(kind)
        else:kind=f'{kind}#{self.identity}'
        base=base_kind(kind); cancel = threading.Event()
        job = Job(self.identity, revision, kind, fn, cancel, self.signals)
        io_kinds=('save','portable','recovery','open','inventory','detail','index','current','reference','dashboard','report-export','export','manifest','spectral-csv','thumbnails')
        job.resource=resource or ('preview' if base in PREVIEW_KINDS else 'io' if base.split('-')[0] in io_kinds or base in io_kinds else
                                  'interactive' if base in ('bokeh','motion_diagnostics') else 'analysis')
        self.active[kind] = (job, cancel); self.pending[job.identity] = job
        job.pool=self.preview_pool if base in PREVIEW_KINDS else self.pool
        job.pool.start(job,1 if base in ('render','draft') else 0); return job.identity
    @Slot(int, int, str, str, object)
    def _complete(self, identity, revision, kind, status, result):
        job = self.pending.pop(identity, None)
        if job is None: return
        delivered=time.perf_counter()
        if job.cancel.is_set():status='cancelled'
        current = self.active.get(kind)
        try:
            if current and current[0].identity == identity:
                del self.active[kind]
                if status == 'done': self.done(revision, kind, result)
                elif status == 'failed': self.failed(revision, kind, result)
                elif result is not None and self.discarded:self.discarded(revision,kind,result)
            elif result is not None and self.discarded:self.discarded(revision,kind,result)
        except Exception as exc:
            status='failed';logging.getLogger('LensStudio').exception('Result presentation failed: %s',kind)
            try:self.failed(revision,kind,str(exc))
            except Exception:logging.getLogger('LensStudio').exception('Failure presentation failed: %s',kind)
        finally:
            try:
                if self.finished:self.finished(identity,revision,kind,status)
            finally:
                self.timings.append({'identity':identity,'revision':revision,'kind':kind,'status':status,
                    'pool_wait_ms':(job.started_time-job.submitted_time)*1000 if job.started_time is not None else None,
                    'admission_wait_ms':(job.acquired_time-job.started_time)*1000 if job.acquired_time is not None else None,
                    'work_ms':(job.finished_time-job.acquired_time)*1000 if job.acquired_time is not None and job.finished_time is not None else None,
                    'delivery_wait_ms':(delivered-job.finished_time)*1000 if job.finished_time is not None else None,
                    'gui_delivery_ms':(time.perf_counter()-delivered)*1000})
                # QThreadPool takes C++ ownership even with autoDelete disabled.
                # Release payloads now, and the native wrapper only after its
                # pool confirms the worker has returned (or it was taken out).
                job.fn=None;job.result=None;self.retired.append(job);self._reap()
                if self.retired and not self.reap_timer.isActive():self.reap_timer.start()
    def _reap(self):
        ready={pool:pool.waitForDone(0) for pool in (self.pool,self.preview_pool)}
        # A one-thread pool runs jobs in turn: once any job has started there
        # after another finished, the earlier run() has returned, even while the
        # pool stays busy (progressive renders queue the next batch at once).
        latest={pool:max((job.started_time for job in (*self.pending.values(),*self.retired) if job.pool is pool and job.started_time is not None),default=None)
                for pool in (self.pool,self.preview_pool) if pool.maxThreadCount()==1}
        remaining=[]
        for job in self.retired:
            later=latest.get(job.pool)
            if getattr(job,'taken',False) or ready[job.pool] or later is not None and job.finished_time is not None and later>job.finished_time:shiboken6.delete(job)
            else:remaining.append(job)
        self.retired=remaining
        if not remaining:self.reap_timer.stop()
    def cancel(self, kind=None, *, keep=()):
        """Cancel pending jobs of one kind (matching suffixed submissions too),
        or every job except the base kinds listed in keep."""
        for job in list(self.pending.values()):
            base=base_kind(job.kind)
            if kind is None and base not in keep or kind is not None and (job.kind == kind or base == kind):
                job.cancel.set()
                if job.pool.tryTake(job):
                    job.taken=True
                    self.signals.terminal.emit(job.identity, job.revision, job.kind, 'cancelled', None)
    def close(self):
        self.begin_close()
        self.cancel(); self.pool.waitForDone();self.preview_pool.waitForDone()
        for job in list(self.pending.values()):
            self._complete(job.identity, job.revision, job.kind, 'cancelled', getattr(job,'result',None))
        self._reap()
    def drained(self):
        drained=self.pool.waitForDone(0) and self.preview_pool.waitForDone(0)
        self._reap();return drained
    def begin_close(self):
        self.closing=True;self.cancel()
