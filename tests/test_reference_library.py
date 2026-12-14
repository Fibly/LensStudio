import json
import numpy as np
import pytest
from studio.model import example
from studio.optics import autofocus


def corpus(tmp_path):
    records=[]
    for i in range(5):
        p=example();p.fields=[0,3];p.wavelengths=[.5875618]
        for s in p.surfaces:s.aperture=3;s.radius*=1+i*.01
        p=autofocus(p,2000);path=tmp_path/f'{i}.lens';p.save(path)
        records.append({'path':path.name,'family':f'fixture-{i}','source':'Original numerical test fixture',
                        'verified_prescription':True,'altered':False})
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps({'schema':1,'records':records}))
    return manifest,records


def test_reference_training_holds_out_whole_families(tmp_path):
    from studio.reference_library import train_library
    manifest,_=corpus(tmp_path);result=train_library(manifest)
    train={r['family'] for r in result['entries'] if r['split']=='train'}
    held={r['family'] for r in result['entries'] if r['split']=='holdout'}
    assert train and held and train.isdisjoint(held)
    assert sum(g['count'] for g in result['priors'])==len(train)
    assert np.isfinite(result['priors'][0]['covariance']).all()


def test_altered_or_unverified_prescriptions_cannot_train(tmp_path):
    from studio.reference_library import train_library
    manifest,records=corpus(tmp_path)
    records[0]['altered']=True;records[1]['verified_prescription']=False
    manifest.write_text(json.dumps({'schema':1,'records':records}))
    result=train_library(manifest)
    assert len(result['rejected'])==2
    assert all(r['family'] not in ('fixture-0','fixture-1') for r in result['entries'])


def test_prior_guidance_preserves_bounds_materials_and_apertures(tmp_path):
    from studio.reference_library import train_library,guide_proposal
    manifest,_=corpus(tmp_path);library=train_library(manifest)
    p=example();p.fields=[0];p.wavelengths=[.5875618]
    q=guide_proposal(p,p,library,p.jitter,np.random.default_rng(1),.5)
    assert q is not None
    for a,b in zip(p.surfaces,q.surfaces):
        assert abs(b.radius/a.radius-1)<=p.jitter['radius_fraction']+1e-12
        assert b.material==a.material and b.aperture==a.aperture


def test_duplicate_prescription_cannot_leak_into_holdout(tmp_path):
    from studio.reference_library import train_library
    manifest,records=corpus(tmp_path);records.append({**records[0],'family':'duplicate'})
    manifest.write_text(json.dumps({'schema':1,'records':records}))
    result=train_library(manifest)
    assert any('Duplicate' in r['reason'] for r in result['rejected'])


def test_trained_jitter_still_requires_exact_improvement(tmp_path):
    from studio.reference_library import train_library
    from studio.design import jitter_optimize
    manifest,_=corpus(tmp_path);library=train_library(manifest);path=tmp_path/'trained.json';path.write_text(json.dumps(library))
    p=example();p.fields=[0];p.wavelengths=[.5875618]
    for s in p.surfaces:s.aperture=3
    q,report=jitter_optimize(p,{'iterations':12,'sample_grid':7,'reference_model':str(path),'max_new_aspheres':0})
    assert report['reference_guided_proposals']==4
    assert report['best_score']<=report['initial_score']


def test_malformed_covariance_is_rejected(tmp_path):
    from studio.reference_library import load_library
    p=tmp_path/'bad.json';p.write_text(json.dumps({'schema':1,'kind':'LensStudio empirical shape prior','priors':[{'topology':'sphere G','mean':[1,2],'covariance':[[1,2],[2,1]]}]}))
    with pytest.raises(ValueError,match='covariance'):load_library(p)
