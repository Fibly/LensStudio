"""Bounded exact-condition reuse; results never carry a caller's mutable state."""
from collections import OrderedDict
import copy,hashlib,json,os,threading
import numpy as np


class AnalysisCache:
    def __init__(self,max_bytes=32*1024*1024,max_entries=16):
        if max_bytes<1 or max_entries<1:raise ValueError('Cache limits must be positive')
        self.lock=threading.RLock();self.entries=OrderedDict();self.bytes=0;self.max_bytes=max_bytes;self.max_entries=max_entries
    def key(self,p,kind,settings):
        from .runtime import VERSION
        from .optical_layout import ABI_VERSION
        from .analysis_runs import serial
        from .fingerprints import computational_document
        data={'prescription':computational_document(p),'kind':kind,'settings':settings,'version':VERSION,'abi':ABI_VERSION,'backend_override':os.environ.get('LENSSTUDIO_BACKEND')}
        return hashlib.sha256(json.dumps(serial(data),sort_keys=True,allow_nan=False).encode()).digest()
    def get(self,key,cancel=None):
        if cancel is not None and cancel.is_set():raise InterruptedError('Analysis cancelled')
        with self.lock:
            row=self.entries.get(key)
            if row is None:return None
            self.entries.move_to_end(key);return copy.deepcopy(row[0])
    def put(self,key,result,cancel=None):
        if cancel is not None and cancel.is_set():raise InterruptedError('Analysis cancelled')
        def reusable(value):
            if isinstance(value,dict):
                for flag in ('qualified','sampling_sufficient'):
                    if isinstance(value.get(flag),(bool,np.bool_)) and not value[flag]:return False
                return not value.get('fallback_reason') and all(reusable(v) for v in value.values())
            if isinstance(value,(list,tuple)):return all(reusable(v) for v in value)
            return True
        if not reusable(result):return
        def size(value):
            if isinstance(value,np.ndarray):return value.nbytes
            if isinstance(value,dict):return sum(size(k)+size(v) for k,v in value.items())
            if isinstance(value,(list,tuple)):return sum(map(size,value))
            return len(value)*4 if isinstance(value,str) else 64
        amount=size(result)
        if amount>self.max_bytes:return
        snapshot=copy.deepcopy(result)
        with self.lock:
            if key in self.entries:self.bytes-=self.entries.pop(key)[1]
            while self.entries and (self.bytes+amount>self.max_bytes or len(self.entries)>=self.max_entries):self.bytes-=self.entries.popitem(last=False)[1][1]
            self.entries[key]=(snapshot,amount);self.bytes+=amount


reference_results=AnalysisCache()
