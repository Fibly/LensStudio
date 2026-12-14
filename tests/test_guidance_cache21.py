"""Model ranking follows current goals even when their container is reused."""
import hashlib
import json
import numpy as np
import pytest
from studio.jitter_descriptor import HEADS,SCALES
from studio.jitter_guidance2 import BroadGuidance
from studio.model import example


def constant_guidance(folder):
    # A real, validated NumPy model with literal RMS=2 and feasibility=1.
    # No training, prediction or coverage method is mocked.
    count=1323;values=np.zeros(len(HEADS));values[0]=2.;values[-1]=1.
    w={'x_mean':np.zeros(count),'x_scale':np.ones(count),
       'coverage_low':np.full(count,-1e6),'coverage_high':np.full(count,1e6),
       'y_mean':np.arcsinh(values/SCALES),'y_scale':np.ones(len(HEADS)),
       'uncertainty_floor':np.zeros(len(HEADS)),'uncertainty_multiplier':np.ones(len(HEADS)),
       'w1_0':np.zeros((count,1)),'b1_0':np.zeros(1),
       'w2_0':np.zeros((1,len(HEADS))),'b2_0':np.zeros(len(HEADS)),
       'skip_0':np.zeros((count,len(HEADS)))}
    np.savez(folder/'weights.npz',**w)
    meta={'weights_sha256':hashlib.sha256((folder/'weights.npz').read_bytes()).hexdigest(),
          'descriptor_version':2,'heads':list(HEADS),'architecture':'residual_mlp',
          'ensemble_members':1,'target':'signed test fixture',
          'coverage':{'surfaces':[1,32],'field_limit_deg':12.,'wavelength_um':[.3,1.],
                      'distance_mm':[1.,1e6],'infinity':True}}
    (folder/'metadata.json').write_text(json.dumps(meta))
    return BroadGuidance(folder)


def settings():
    return {'goals':[{'type':'rms_spot','target':0.,'weight':1.,'tolerance':1.}],
            'structure':{'enabled':False},'conditions':{'fields':[[0.,0.]],'wavelengths':[.5875618]}}


def test_model_ranking_does_not_reuse_merit_after_in_place_goal_edit(tmp_path):
    model=constant_guidance(tmp_path);p=example();s=settings()
    assert model.rank(p,s)==pytest.approx(4.)
    s['goals'][0]['target']=2.
    assert model.rank(p,s)==pytest.approx(0.,abs=1e-9)


def test_model_ranking_abstains_after_reused_settings_select_an_unsupported_head(tmp_path):
    model=constant_guidance(tmp_path);p=example();s=settings()
    assert model.rank(p,s) is not None
    s['goals'][0]['type']='flare_energy'
    assert model.rank(p,s) is None


def test_guidance_abstains_when_the_analysis_reference_wavelength_was_not_trained(tmp_path):
    model=constant_guidance(tmp_path);p=example();s=settings()
    p.analysis['reference_wavelength']=.4861327
    assert model.rank(p,s) is None


def test_explicit_training_reference_contract_supports_a_different_reference(tmp_path):
    model=constant_guidance(tmp_path);p=example();s=settings()
    model.metadata['analysis_reference_wavelength_um']=.4861327
    p.analysis['reference_wavelength']=.4861327
    assert model.rank(p,s)==pytest.approx(4.)


def test_common_engine_verification_is_not_charged_as_staged_guidance(tmp_path,monkeypatch):
    """The common fingerprint is elapsed work in both methods; only the staged
    model's extra fingerprint belongs to its ranking overhead allowance."""
    import time
    from studio import jitter_search
    from studio.jitter_contract import JitterRequest
    constant_guidance(tmp_path)
    path=tmp_path/'metadata.json';metadata=json.loads(path.read_text())
    metadata.update(model_id='fixture',training_records=1,held_out_families=[],qualification={})
    path.write_text(json.dumps(metadata))
    def slow_identity(model_path=None,*,cost=None):
        time.sleep(.25)  # Simulate the common source/native verification cost.
        if cost is not None:cost['model_seconds']=.002
        return 'fixture-engine'
    monkeypatch.setattr(jitter_search,'engine_identity',slow_identity)
    p=example();p.analysis['backend']='cpu'
    request=JitterRequest.create(p,{'evaluations':6,'seconds':2,'guidance':True,
        'experimental_guidance':True,'local_models':False,'sample_grid':9,'validation_grid':9,
        'verification_interval':0,'goals':[{'type':'rms_spot','target':0.}]})
    report=jitter_search.run(request,model_path=tmp_path).report
    assert report['model_provenance']['enabled']
    assert .002<=report['acquisition_seconds']<.2
    assert report['elapsed_seconds']>=.25


@pytest.mark.parametrize('trainer',['train_jitter9','train_jitter10_models'])
def test_trainer_rejects_reference_labels_that_the_descriptor_cannot_distinguish(trainer,tmp_path,monkeypatch):
    import importlib
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'scripts'))
    train=importlib.import_module(trainer).train
    rows=[{'descriptor':[0.],'metrics':[1.]*len(HEADS),'mask':[True]*len(HEADS),
           'family':family,'prescription':{'analysis':{'reference_wavelength':reference}}}
          for family,reference in [(0,.5875618),(48,.4861327),(96,.5875618)]]
    corpus=tmp_path/'mixed.jsonl';corpus.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    with pytest.raises(ValueError,match='reference wavelength'):
        train(corpus,tmp_path/'model',0)
