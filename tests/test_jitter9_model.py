import json
import numpy as np
import pytest
from studio.model import example
from studio.jitter_contract import JitterRequest
from studio.jitter_model import PilotGuidance as Guidance,descriptor


def test_pilot_checksum_coverage_and_default_admission(tmp_path):
    model=Guidance();p=example('Zoom study')
    settings=JitterRequest.create(p,{'goals':[{'type':'rms_spot'}],'conditions':{'fields':[[0,0]],'wavelengths':[.5875618]}}).settings
    assert model.metadata['training_records']==3750 and len(model.metadata['held_out_families'])==12
    assert not model.admission(p,settings)['enabled'] and model.admission(p,settings)['experimental']
    p.surfaces[0].kind='cylinder';assert not model.coverage(p,settings)[0]
    folder=tmp_path/'model';folder.mkdir();(folder/'metadata.json').write_text(json.dumps(model.metadata));(folder/'weights.npz').write_bytes(b'bad model')
    with pytest.raises(ValueError,match='checksum'):Guidance(folder)


def test_ranking_respects_condition_selectors(monkeypatch):
    model=Guidance();p=example('Zoom study')
    settings=JitterRequest.create(p,{'goals':[{'type':'rms_spot','target':1,'selector':{'fields':[[2,1]]}}],
                                     'conditions':{'fields':[[0,0],[2,1]],'wavelengths':[.5875618]}}).settings
    monkeypatch.setattr(model,'coverage',lambda p,s:(True,''))
    monkeypatch.setattr(model,'predict',lambda v:(np.array([[100,50,50,.8,1],[1,50,50,.8,1]],float),np.zeros((2,5))))
    assert model.rank(p,settings)==0
    vector=descriptor(p,next(__import__('studio.jitter_contract',fromlist=['condition_rows']).condition_rows(settings,p)))
    assert len(vector)==322 and np.isfinite(vector).all()
