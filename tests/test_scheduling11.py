from threading import Thread,Event
import time
from studio.services.resources import ExecutionBudget

def test_gpu_handoff_prioritizes_interactive_batches_without_interleaving_owners():
    budget=ExecutionBudget(1);order=[];queued=Event()
    def run(name,resource):
        with budget.operation(resource,Event()):
            queued.set()
            with budget.gpu:
                with budget.gpu:order.append(name)
    with budget.gpu:
        low=Thread(target=run,args=('analysis','analysis'));low.start();queued.wait(1);queued.clear()
        high=Thread(target=run,args=('preview','preview'));high.start();queued.wait(1)
        deadline=time.monotonic()+1
        while len(budget.gpu.waiting)<2 and time.monotonic()<deadline:time.sleep(.001)
    low.join(2);high.join(2)
    assert order==['preview','analysis'] and budget.gpu.stats()['queued']==0

def test_shared_trace_shutdown_rejects_new_work():
    from studio.trace_cache import SharedTraceJobs,TraceKey
    import pytest
    jobs=SharedTraceJobs();jobs.close()
    with pytest.raises(InterruptedError,match='closed'):jobs.run(TraceKey(b'closed'),lambda cancel:1,None)
