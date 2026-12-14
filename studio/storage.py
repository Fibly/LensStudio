"""Collision-safe publication and reentrant cross-process file transactions."""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import threading
import time
import uuid
import weakref


def replace_file(source,destination,cancel=None):
    """Atomic rename with bounded recovery from temporary Windows file locks.

    A reader lacking DELETE sharing can produce either access-denied or sharing
    errors. Keep the same complete source file and retry only those Windows
    errors. Persistent permissions still fail; cancellation never publishes.
    """
    deadline=time.monotonic()+.5;delay=.005
    while True:
        if cancel is not None and cancel.is_set():raise InterruptedError('Publication cancelled')
        try:os.replace(source,destination);return
        except OSError as error:
            remaining=deadline-time.monotonic()
            if getattr(error,'winerror',None) not in (5,32,33) or remaining<=0:raise
            pause=min(delay,remaining)
            if cancel is not None:
                if cancel.wait(pause):raise InterruptedError('Publication cancelled') from error
            else:time.sleep(pause)
            delay=min(.05,delay*2)


@contextmanager
def atomic_destination(path,cancel=None):
    """Publish only a complete file; clean up only this writer's unique temporary."""
    path=Path(path)
    if cancel is not None and cancel.is_set():raise InterruptedError('Publication cancelled')
    temporary=path.with_name('.ls-write-'+uuid.uuid4().hex+'.tmp')
    with temporary.open('xb'):pass
    try:
        yield temporary
        with temporary.open('r+b') as stream:os.fsync(stream.fileno())
        replace_file(temporary,path,cancel)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path,value,*,cancel=None,**kwargs):
    payload=json.dumps(value,allow_nan=False,**kwargs)
    with atomic_destination(path,cancel) as temporary:
        temporary.write_text(payload,encoding='utf8')


class FileLock:
    """An OS lock survives neither a crash nor its handle; the lock file is retained.

    Reusing the same in-process object makes nested catalog operations reentrant.
    Only short read/modify/publish transactions belong inside this lock.
    """
    def __init__(self,path):
        self.path=Path(path);self.mutex=threading.RLock();self.depth=0;self.stream=None

    def acquire(self,timeout=10):
        self.mutex.acquire()
        try:
            if self.depth==0:
                created=not self.path.exists()
                stream=self.path.open('a+b')
                if created and self.path.name.startswith('.ls-') and os.name=='nt':
                    # Export coordination files beside the user's exports stay hidden.
                    try:__import__('ctypes').windll.kernel32.SetFileAttributesW(str(self.path),0x2)
                    except (OSError,AttributeError):pass
                start=time.monotonic()
                try:
                    while True:
                        try:
                            stream.seek(0)
                            if os.name=='nt':
                                import msvcrt
                                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                            else:
                                import fcntl
                                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                            break
                        except OSError:
                            if time.monotonic()-start>=timeout:raise TimeoutError('Library is busy in another process; retry the operation')
                            time.sleep(.01)
                    self.stream=stream
                except BaseException:stream.close();raise
            self.depth+=1
            return self
        except BaseException:self.mutex.release();raise

    def __enter__(self):return self.acquire()

    def __exit__(self,*args):
        self.depth-=1
        try:
            if not self.depth:
                try:
                    self.stream.seek(0)
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(self.stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(self.stream.fileno(),fcntl.LOCK_UN)
                finally:self.stream.close();self.stream=None
        finally:self.mutex.release()


_locks=weakref.WeakValueDictionary()
_registry_lock=threading.Lock()


class DestinationBusyError(OSError):
    """Another active calculation owns this checkpoint destination."""


_active_destinations=set()
_destination_mutex=threading.Lock()


@contextmanager
def destination_lease(path,cancel=None):
    import hashlib
    path=Path(path).resolve();path.parent.mkdir(parents=True,exist_ok=True)
    key=os.path.normcase(str(path));digest=hashlib.sha256(key.encode()).hexdigest()[:24]
    if cancel is not None and cancel.is_set():raise InterruptedError('Calculation cancelled')
    with _destination_mutex:
        if key in _active_destinations:raise DestinationBusyError('Destination is busy: '+str(path))
        _active_destinations.add(key)
    lock=FileLock(path.parent/('.ls-owner-'+digest+'.lock'));acquired=False
    try:
        try:lock.acquire(timeout=0);acquired=True
        except TimeoutError as error:raise DestinationBusyError('Destination is busy: '+str(path)) from error
        yield path
    finally:
        if acquired:lock.__exit__(None,None,None)
        with _destination_mutex:_active_destinations.discard(key)


def file_lock(path):
    key=os.path.normcase(str(Path(path).resolve()))
    with _registry_lock:
        lock=_locks.get(key)
        if lock is None:lock=FileLock(key);_locks[key]=lock
        return lock


@contextmanager
def export_destination(path,cancel=None):
    """Stage a complete export set and let only the latest request publish."""
    import hashlib
    import shutil
    path=Path(path).resolve();key=hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()[:24]
    marker=path.parent/('.ls-export-'+key+'.json');lock=file_lock(marker.with_suffix('.lock'));token=uuid.uuid4().hex
    if cancel and cancel.is_set():raise InterruptedError('Export cancelled')
    with lock:atomic_json(marker,{'request':token},cancel=cancel)
    stage=path.parent/('.ls-export-stage-'+token);stage.mkdir();retain=False
    try:
        yield stage/path.name
        files=[f for f in stage.rglob('*') if f.is_file() and not any(part.startswith('.ls-') for part in f.relative_to(stage).parts)]
        for file in files:
            with file.open('r+b') as stream:os.fsync(stream.fileno())
        with lock:
            if cancel and cancel.is_set() or json.loads(marker.read_text(encoding='utf-8'))['request']!=token:raise InterruptedError('Export cancelled or superseded')
            published=[];backups=[]
            try:
                for file in files:
                    relative=file.relative_to(stage);destination=path.parent/relative
                    if destination.exists():
                        backup=stage/'.previous'/relative;backup.parent.mkdir(parents=True,exist_ok=True);replace_file(destination,backup,cancel);backups.append((destination,backup))
                    replace_file(file,destination,cancel);published.append(destination)
                # Published: the marker is only needed while a newer request may be pending.
                try:
                    if json.loads(marker.read_text(encoding='utf-8'))['request']==token:marker.unlink()
                except (OSError,ValueError,KeyError):pass
            except BaseException:
                try:
                    for destination in reversed(published):destination.unlink(missing_ok=True)
                    for destination,backup in reversed(backups):replace_file(backup,destination)
                except OSError:
                    retain=True;raise OSError('Export rollback was interrupted; previous files remain at '+str(stage/'.previous'))
                raise
    finally:
        if not retain:
            # A failed or cancelled request also removes its marker, unless a newer request owns it.
            try:
                with lock:
                    if json.loads(marker.read_text(encoding='utf-8'))['request']==token:marker.unlink()
            except (OSError,ValueError,KeyError):pass
        if not retain and stage.exists():shutil.rmtree(stage)
