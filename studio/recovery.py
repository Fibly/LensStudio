"""Per-session recovery with live-session exclusion and legacy recovery support."""
from pathlib import Path
import os
import uuid
from .storage import FileLock


class RecoverySession:
    def __init__(self,root):
        self.root=Path(root);self.folder=self.root/'recovery';self.folder.mkdir(parents=True,exist_ok=True)
        self.identity=f'{os.getpid()}-{uuid.uuid4().hex}'
        self.path=self.folder/(self.identity+'.autosave')
        self.lock=FileLock(self.path.with_suffix('.lock'));self.lock.acquire()
        self.closed=False

    def candidates(self):
        paths=list(self.folder.glob('*.autosave'))
        legacy=self.root/'recovery.autosave'
        if legacy.exists():paths.append(legacy)
        candidates=[]
        for path in paths:
            if path==self.path:continue
            if path==legacy:
                try:candidates.append((path.stat().st_mtime,path))
                except OSError:pass
                continue
            lock=FileLock(path.with_suffix('.lock'))
            try:
                lock.acquire(timeout=0)
            except (TimeoutError,OSError):continue
            else:lock.__exit__(None,None,None)
            try:candidates.append((path.stat().st_mtime,path))
            except OSError:pass
        return [path for _,path in sorted(candidates,key=lambda item:item[0],reverse=True)]

    def close(self):
        if not self.closed:
            self.lock.__exit__(None,None,None);self.closed=True
