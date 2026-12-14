"""Forward exits have an explicit sampling identity; backward samples do not alias."""
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor,TimeoutError
from threading import RLock

@dataclass(frozen=True)
class TraceKey:
    optical_digest:bytes
    sampler:str='entrance_projection_v1'
    direction:str='forward_world_exit'
    weighting:str='incident_solid_angle_and_enabled_transport'

@dataclass(frozen=True)
class RayBundle:
    key:TraceKey
    bands:tuple
    qualification:bool|None=None

class Subscribers:
    def __init__(self):self.lock=RLock();self.events={};self.closed=False
    def add(self,cancel):
        token=object()
        with self.lock:self.events[token]=cancel
        return token
    def remove(self,token):
        with self.lock:self.events.pop(token,None)
    def is_set(self):
        with self.lock:return self.closed or not self.events or all(e is not None and e.is_set() for e in self.events.values())

class SharedTraceJobs:
    """A subscriber may leave while another still needs identical transport."""
    def __init__(self):self.lock=RLock();self.pending={};self.executor=None;self.closed=False
    def run(self,key,compute,cancel):
        with self.lock:
            if self.closed:raise InterruptedError('Trace service is closed')
            if self.executor is None:self.executor=ThreadPoolExecutor(2,thread_name_prefix='LensTrace')
            entry=self.pending.get(key)
            if entry is not None and entry[1].is_set():
                # A new subscriber cannot revive transport that has already
                # observed cancellation after every earlier subscriber left.
                self.pending.pop(key,None);entry=None
            if entry is None:
                subscribers=Subscribers();token=subscribers.add(cancel)
                future=self.executor.submit(compute,subscribers);entry=(future,subscribers);self.pending[key]=entry
                future.add_done_callback(lambda done:self.finished(key,done))
            else:
                future,subscribers=entry;token=subscribers.add(cancel)
        try:
            while True:
                if cancel is not None and cancel.is_set():raise InterruptedError('Trace subscriber cancelled')
                try:return future.result(timeout=.01)
                except TimeoutError:
                    # A completed calculation can itself raise TimeoutError.
                    # Only an unfinished future represents a polling timeout.
                    if future.done():return future.result()
        finally:subscribers.remove(token)
    def finished(self,key,future):
        with self.lock:
            if self.pending.get(key,(None,))[0] is future:self.pending.pop(key,None)
    def close(self,wait=True):
        with self.lock:
            self.closed=True
            for future,subscribers in self.pending.values():subscribers.closed=True
            executor=self.executor;self.executor=None
        if executor:executor.shutdown(wait=wait,cancel_futures=True)
