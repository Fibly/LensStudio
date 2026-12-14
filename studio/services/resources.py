"""Shared calculation budgets and deferred native-resource retirement."""

from contextlib import contextmanager
import atexit
import logging
import os
from threading import BoundedSemaphore, Lock, RLock, Condition, get_ident, local
import time

_orphans: list = []
_orphan_lock = Lock()


def adopt_orphan(release):
    """Called from finalizers. Native handles are never destroyed on the
    collecting thread, which may hold unrelated locks; the GUI thread releases
    them when no calculation is running."""
    with _orphan_lock:
        _orphans.append(release)


def release_orphans():
    with _orphan_lock:
        items = _orphans[:]
        _orphans.clear()
    for release in items:
        try:
            release()
        except Exception:
            logging.getLogger('LensStudio').exception('Native resource release failed')


atexit.register(release_orphans)


class PriorityGpuQueue:
    """Serialized native calls; an aging queue prioritizes interactive batches.

    Each owner keeps its separate context lock. A handoff only happens after a
    native call has synchronized, never in the middle of shared accumulation.
    """
    def __init__(self):
        self.condition=Condition(RLock());self.owner=None;self.depth=0;self.waiting=[];self.serial=0;self.context=local();self.calls=0;self.wait_seconds=0.;self.max_wait_seconds=0.
    def __enter__(self):
        owner=get_ident();begin=time.monotonic()
        with self.condition:
            if self.owner==owner:self.depth+=1;return self
            ticket=(self.serial,getattr(self.context,'priority',1),begin);self.serial+=1;self.waiting.append(ticket)
            def first():
                now=time.monotonic()
                # Once a batch has waited 50ms, FIFO prevents starvation.
                return min(self.waiting,key=lambda t:(-1 if now-t[2]>=.05 else t[1],t[0]))
            while self.owner is not None or first()!=ticket:self.condition.wait(.01)
            self.waiting.remove(ticket);self.owner=owner;self.depth=1;wait=time.monotonic()-begin
            self.calls+=1;self.wait_seconds+=wait;self.max_wait_seconds=max(self.max_wait_seconds,wait)
        return self
    def __exit__(self,*args):
        with self.condition:
            if self.owner!=get_ident():raise RuntimeError('GPU queue released by a different thread')
            self.depth-=1
            if not self.depth:self.owner=None;self.condition.notify_all()
    def stats(self):
        with self.condition:return {'native_calls':self.calls,'wait_ms':self.wait_seconds*1000,'max_batch_wait_ms':self.max_wait_seconds*1000,'queued':len(self.waiting),'handoff':'after synchronized native call; owner context retained'}


class ScheduledCall:
    def __init__(self,function,queue):object.__setattr__(self,'function',function);object.__setattr__(self,'queue',queue)
    def __getattr__(self,name):return getattr(self.function,name)
    def __setattr__(self,name,value):setattr(self.function,name,value)
    def __call__(self,*args):
        with self.queue:return self.function(*args)


class ScheduledLibrary:
    def __init__(self,library,queue):self.library=library;self.queue=queue;self.calls={}
    def __getattr__(self,name):
        if name not in self.calls:self.calls[name]=ScheduledCall(getattr(self.library,name),self.queue)
        return self.calls[name]


class ExecutionBudget:
    def __init__(self, workers=None):
        try:
            configured = int(os.environ.get("LENSSTUDIO_WORKERS", "2")) if workers is None else workers
        except ValueError:
            configured = 2
        self.workers = max(1, min(configured, max(1, (os.cpu_count() or 1) // 4)))
        self.analysis = BoundedSemaphore(self.workers)
        self.interactive = BoundedSemaphore(1)
        self.gpu = PriorityGpuQueue()

    @contextmanager
    def operation(self, resource, cancel):
        previous=getattr(self.gpu.context,'priority',1)
        self.gpu.context.priority=0 if resource=='preview' else 2 if resource=='io' else 1
        if resource == "interactive":
            semaphore = self.interactive
        elif resource != "analysis":
            try:yield
            finally:self.gpu.context.priority=previous
            return
        else:
            semaphore = self.analysis
        acquired = False
        try:
            while not acquired:
                if cancel.is_set():
                    raise InterruptedError("Queued calculation cancelled")
                acquired = semaphore.acquire(timeout=0.01)
            if cancel.is_set():
                raise InterruptedError("Queued calculation cancelled")
            yield
        finally:
            self.gpu.context.priority=previous
            if acquired:
                semaphore.release()


BUDGET = ExecutionBudget()


class NativeResources:
    def __init__(self):
        self.scenes = []
        self.gpus = []

    def collect(self, *, active):
        if active:
            return
        release_orphans()
        for resources in (self.scenes, self.gpus):
            while resources:
                resources.pop(0).close()
