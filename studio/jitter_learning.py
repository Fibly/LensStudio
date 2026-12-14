"""Bounded local measured records; no predictions, pickle or network training."""
import hashlib,json
from pathlib import Path
from .storage import atomic_json


def contract_key(settings,engine,project=None):
    # Different conditions, variables, targets or fidelity never share a local GP.
    fields=('variables','goals','conditions','constraints','structure','focus_policy','focus_groups','sample_grid','validation_grid','scene_assets')
    contract={'engine':engine,**{k:settings.get(k) for k in fields}}
    if project is not None:
        from .fingerprints import computational_document
        contract['optics']=computational_document(project,scene=True)
        contract['optics'].pop('jitter',None)
    return hashlib.sha256(json.dumps(contract,sort_keys=True,separators=(',',':')).encode()).hexdigest()


class LocalLearning:
    def __init__(self,settings,engine,root=None,*,project=None):
        if root is None:
            from .runtime import user_directory
            root=user_directory()/'jitter-learning'
        self.key=contract_key(settings,engine,project);self.path=Path(root)/(self.key+'.json');self.error=None
    def load(self):
        try:
            value=json.loads(self.path.read_text(encoding='utf-8'))
            if value.get('contract')!=1 or value.get('key')!=self.key:return []
            rows=value.get('records',[])
            # Preserve physics qualification and never accept a corrupt stored merit.
            return [r for r in rows[-192:] if r['data']['qualification']['numerical'] and r['data']['qualification']['complete_conditions'] and
                    isinstance(r['data']['merit'],(int,float)) and __import__('math').isfinite(r['data']['merit'])]
        except FileNotFoundError:return []
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:self.error=str(error);return []
    def save(self,records):
        rows={}
        for record in records:
            row={k:record[k] for k in ('project','point','variables','data')}
            row.update({k:record[k] for k in ('promotion','fidelity','grid','seconds','uncertainty','fidelity_prediction') if k in record})
            key=hashlib.sha256(json.dumps(row['project'],sort_keys=True).encode()).hexdigest();rows[key]=row
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            atomic_json(self.path,{'contract':1,'key':self.key,'kind':'measured physical evaluations','records':list(rows.values())[-192:]})
            return min(192,len(rows))
        except OSError as error:self.error=str(error);return 0
