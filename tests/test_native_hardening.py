import subprocess
import sys
import pytest


@pytest.mark.parametrize('operation',['chart_nan','scene_nan','empty_chart','width_nan','overflow_dimensions'])
def test_estimate_native_boundary_rejects_bad_input_without_crashing(operation):
    script='''import sys,os
if os.name=='nt':
 import ctypes
 ctypes.windll.kernel32.SetErrorMode(0x8003)
import numpy as np
from studio.optics import _core
m=np.zeros((117,6));charts=[np.zeros((2,2,3),np.float32)];width=1200.;w,h=1,1
operation=sys.argv[1]
if operation.endswith('nan') and operation!='width_nan':m[0,0]=np.nan
if operation=='empty_chart':charts=[np.zeros((0,0,3),np.float32)]
if operation=='width_nan':width=float('nan')
if operation=='overflow_dimensions':w=h=2**30
try:
 if operation=='scene_nan':_core.estimate_scene(m[None,:,:],0,w,h)
 else:_core.estimate_chart(m,charts,width,w,h)
except ValueError:sys.exit(0)
raise AssertionError('Invalid native input accepted')
'''
    result=subprocess.run([sys.executable,'-c',script,operation],capture_output=True,text=True,timeout=15)
    assert result.returncode==0,(operation,result.returncode,result.stderr)
