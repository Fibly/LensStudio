"""Qualification cannot reuse unrelated calibration, data or engine evidence."""
import copy
import pytest


def calibration():
    return {'split':'calibration','corpus_sha256':'corpus-a','models':{'weights.npz':'weights-a'},
            'identity':{'source_identity':'engine-a'},
            'reference_by_family':{kind:'conventional' for kind in ('ordinary','aspheric','anamorphic')},
            'family_qualification':{kind:{'trials':9} for kind in ('ordinary','aspheric','anamorphic')},
            'families':[{'family':3*i+j,'kind':kind,'runs':[{'seed':seed} for seed in (42,43,44)]}
                        for i,kind in enumerate(('ordinary','aspheric','anamorphic')) for j in range(3)]}


@pytest.mark.parametrize('change,reason',[
    ({'models':{'weights.npz':'other'}},'model'),
    ({'corpus_sha256':'other'},'corpus'),
    ({'identity':{'source_identity':'other'}},'engine'),
    ({'split':'test'},'calibration'),
    ({'reference_by_family':{'ordinary':'pretrained','aspheric':'local','anamorphic':'local'}},'reference'),
    ({'family_qualification':{'ordinary':{'trials':1},'aspheric':{'trials':9},'anamorphic':{'trials':9}}},'complete')
])
def test_held_out_admission_rejects_unmatched_or_incomplete_calibration(change,reason):
    from scripts.qualify_jitter14 import validate_calibration
    record=calibration();record.update(copy.deepcopy(change))
    with pytest.raises(ValueError,match='(?i)'+reason):
        validate_calibration(record,{'weights.npz':'weights-a'},'corpus-a','engine-a')


def test_matching_complete_calibration_is_accepted_without_mutating_it():
    from scripts.qualify_jitter14 import validate_calibration
    record=calibration();before=copy.deepcopy(record)
    validate_calibration(record,{'weights.npz':'weights-a'},'corpus-a','engine-a')
    assert record==before


def test_qualifier_checks_the_model_corpus_identity_before_search(tmp_path):
    import json
    from test_guidance_cache21 import constant_guidance
    from scripts.qualify_jitter14 import qualify
    folder=tmp_path/'model';folder.mkdir();model=constant_guidance(folder)
    model.metadata['corpus_sha256']='a different corpus'
    (folder/'metadata.json').write_text(json.dumps(model.metadata))
    corpus=tmp_path/'corpus.jsonl';corpus.write_text('')
    with pytest.raises(ValueError,match='different corpus'):
        qualify(corpus,folder,tmp_path/'output',families=3,seeds=1)


def successful_trials(families=3,seeds=(42,43,44)):
    baseline={'elapsed_seconds':4.,'verified_merit':10.,'apply_allowed':True,
              'verified_progress':[{'elapsed_seconds':.75,'verified_merit':10.,'matched_merit':10.,'sampling_converged':True}]}
    hybrid={'elapsed_seconds':1.,'verified_merit':1.,'apply_allowed':True,'pretrained_ranked_proposals':1,
            'guidance_budget':{'target_passed':True},
            'verified_progress':[{'elapsed_seconds':.25,'verified_merit':1.,'matched_merit':1.,'sampling_converged':True}]}
    return [{'family':i*families+j,'kind':kind,
             'runs':[{'seed':seed,'conventional':baseline,'local':baseline,'hybrid':hybrid} for seed in seeds]}
            for i,kind in enumerate(('ordinary','aspheric','anamorphic')) for j in range(families)]


@pytest.mark.parametrize('families,seeds',[(1,tuple(range(42,51))),(3,(42,42,42))])
def test_repeated_trials_cannot_replace_independent_families_and_seeds(families,seeds):
    from scripts.qualify_jitter14 import summarize
    result=summarize(successful_trials(families,seeds))
    assert result['admitted_families']==[]
    assert not result['expansion_allowed']


def test_complete_independent_family_and_seed_design_can_pass_the_existing_gates():
    from scripts.qualify_jitter14 import summarize
    result=summarize(successful_trials())
    assert set(result['admitted_families'])=={'ordinary','aspheric','anamorphic'}
    assert result['expansion_allowed']


def test_calibration_counters_cannot_replace_the_actual_independent_trial_design():
    from scripts.qualify_jitter14 import validate_calibration
    record=calibration();record['families']=successful_trials(1,tuple(range(42,51)))
    with pytest.raises(ValueError,match='(?i)independent'):
        validate_calibration(record,{'weights.npz':'weights-a'},'corpus-a','engine-a')
