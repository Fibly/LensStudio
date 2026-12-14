"""Training and qualification preserve installed or previously saved models."""
from pathlib import Path
import pytest


@pytest.mark.parametrize('trainer',['train_jitter9','train_jitter10_models'])
def test_training_rejects_installed_model_output_before_reading_the_corpus(trainer,tmp_path,monkeypatch):
    import importlib
    root=Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root/'scripts'))
    module=importlib.import_module(trainer)
    with pytest.raises(ValueError,match='staging'):
        module.train(tmp_path/'missing-corpus.jsonl',root/'studio/assets/never-created-test-model',0)
    assert not (root/'studio/assets/never-created-test-model').exists()


def test_training_never_replaces_a_previous_candidate(tmp_path,monkeypatch):
    root=Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root/'scripts'))
    from train_jitter10_models import train
    output=tmp_path/'candidate';output.mkdir();weights=output/'weights.npz';weights.write_bytes(b'preserve')
    with pytest.raises(ValueError,match='empty|exists'):
        train(tmp_path/'missing-corpus.jsonl',output,0)
    assert weights.read_bytes()==b'preserve'
