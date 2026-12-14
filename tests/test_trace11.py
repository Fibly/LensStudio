import threading,time
from concurrent.futures import ThreadPoolExecutor
from studio.trace_cache import SharedTraceJobs,TraceKey

def test_identical_forward_requests_share_transport_but_cancel_independently():
    jobs=SharedTraceJobs();first=threading.Event();second=threading.Event();began=threading.Event();release=threading.Event();calls=[]
    def compute(cancel):
        calls.append(1);began.set()
        while not release.wait(.001):
            assert not cancel.is_set()
        return 'immutable rays'
    key=TraceKey(b'same')
    with ThreadPoolExecutor(2) as clients:
        a=clients.submit(jobs.run,key,compute,first);assert began.wait(1)
        b=clients.submit(jobs.run,key,compute,second)
        end=time.monotonic()+1
        while len(jobs.pending[key][1].events)<2 and time.monotonic()<end:time.sleep(.001)
        first.set()
        try:a.result(1)
        except InterruptedError:pass
        else:raise AssertionError('Cancelled subscriber received a frame')
        release.set();assert b.result(1)=='immutable rays' and len(calls)==1
    jobs.close()

def test_backward_samples_have_a_distinct_identity_and_all_subscribers_can_cancel():
    assert TraceKey(b'same')!=TraceKey(b'same',direction='backward_sensor_exit')
    jobs=SharedTraceJobs();cancel=threading.Event();began=threading.Event();ended=threading.Event()
    def compute(shared):
        began.set()
        while not shared.is_set():time.sleep(.001)
        ended.set();raise InterruptedError()
    with ThreadPoolExecutor(1) as clients:
        result=clients.submit(jobs.run,TraceKey(b'same'),compute,cancel);assert began.wait(1);cancel.set()
        try:result.result(1)
        except InterruptedError:pass
        assert ended.wait(1)
    jobs.close()

def test_late_subscriber_does_not_revive_a_cancelled_native_batch():
    jobs=SharedTraceJobs();cancel=threading.Event();began=threading.Event();release=threading.Event()
    key=TraceKey(b'late');calls=[]
    def compute(shared):
        calls.append(len(calls)+1)
        if len(calls)==1:
            began.set();release.wait(2)
            assert shared.is_set()
            raise InterruptedError('Obsolete batch')
        return 'fresh transport'
    try:
        with ThreadPoolExecutor(2) as clients:
            old=clients.submit(jobs.run,key,compute,cancel);assert began.wait(1)
            cancel.set()
            try:old.result(1)
            except InterruptedError:pass
            else:raise AssertionError('Cancelled subscriber received a frame')
            fresh=clients.submit(jobs.run,key,compute,threading.Event())
            assert fresh.result(1)=='fresh transport' and len(calls)==2
            release.set()
    finally:release.set();jobs.close()
