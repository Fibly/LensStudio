"""Windows readers and transient filters must not break atomic publication."""
import ctypes
import errno
from threading import Event,Timer
import pytest
from studio import storage


def test_atomic_json_waits_for_a_temporary_windows_reader(tmp_path):
    path=tmp_path/'document.json';path.write_text('{"old":true}',encoding='utf8')
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[ctypes.c_wchar_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p]
    kernel.CreateFileW.restype=ctypes.c_void_p
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    # Read/write sharing without DELETE sharing deliberately holds rename.
    handle=kernel.CreateFileW(str(path),0x80000000,3,None,3,0,None)
    assert handle not in (None,ctypes.c_void_p(-1).value),ctypes.get_last_error()
    timer=Timer(.04,lambda:kernel.CloseHandle(handle));timer.start()
    try:storage.atomic_json(path,{'new':True})
    finally:timer.join()
    assert path.read_text(encoding='utf8')=='{"new": true}'
    assert not list(tmp_path.glob('.ls-write-*'))


def windows_error(code):
    error=PermissionError(errno.EACCES,'simulated Windows file denial');error.winerror=code;return error


def test_persistent_denial_remains_bounded_and_preserves_old_file(tmp_path,monkeypatch):
    path=tmp_path/'document.json';path.write_text('old',encoding='utf8');calls=[];clock=[0.]
    error=windows_error(5)
    def denied(*args):calls.append(args);raise error
    monkeypatch.setattr(storage.os,'replace',denied)
    monkeypatch.setattr(storage.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(storage.time,'sleep',lambda dt:clock.__setitem__(0,clock[0]+dt))
    with pytest.raises(PermissionError) as raised:storage.atomic_json(path,{'new':True})
    assert raised.value is error and 1<len(calls)<40 and clock[0]<=.51
    assert path.read_text(encoding='utf8')=='old' and not list(tmp_path.glob('.ls-write-*'))


def test_nontransient_io_error_is_not_retried(tmp_path,monkeypatch):
    calls=[]
    def failed(*args):calls.append(args);raise OSError(errno.EIO,'device failure')
    monkeypatch.setattr(storage.os,'replace',failed)
    with pytest.raises(OSError):storage.atomic_json(tmp_path/'document.json',{'new':True})
    assert len(calls)==1 and not list(tmp_path.glob('.ls-write-*'))


def test_cancel_during_publication_retry_keeps_previous_export(tmp_path,monkeypatch):
    path=tmp_path/'report.txt';path.write_text('previous',encoding='utf8');cancel=Event();calls=[]
    def blocked(*args):calls.append(args);cancel.set();raise windows_error(32)
    monkeypatch.setattr(storage.os,'replace',blocked)
    with pytest.raises(InterruptedError):
        with storage.export_destination(path,cancel) as stage:stage.write_text('new',encoding='utf8')
    assert path.read_text(encoding='utf8')=='previous' and len(calls)==1
    assert not list(tmp_path.glob('.ls-write-*'))
