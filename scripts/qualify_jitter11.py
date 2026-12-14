"""Run the existing four-method held-out protocol on the paired v3 corpus."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qualify_jitter10 as protocol
if __name__=='__main__':protocol.main(corpus=Path('training/jitter11/paired-v3.jsonl'),out=Path('validation/performance11/jitter'),model_path=Path('studio/assets/jitter-model-v3'))
