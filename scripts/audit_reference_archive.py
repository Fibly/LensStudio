"""Read-only inventory: does not extract, execute or qualify private prescriptions."""
import argparse,collections,hashlib,json,zipfile
from pathlib import Path

def audit(source):
    records=[];fingerprints={};families=collections.Counter()
    with zipfile.ZipFile(source) as archive:
        for name in archive.namelist():
            if '/lenses/' not in name or not name.endswith('.json'):continue
            raw=archive.read(name)
            try:data=json.loads(raw)
            except ValueError:records.append({'file':name,'issues':['Invalid JSON']});continue
            issues=[];elements=data.get('elements',[]);notes=data.get('notes','');family=data.get('patent','')
            if not elements:issues.append('No recognized prescription')
            if 'no aspheric terms' in notes:issues.append('Source format cannot represent aspheres; compare the original prescription')
            if 'widened' in notes:issues.append('Clear apertures were modified')
            if not family:issues.append('No patent/design family identifier')
            if not data.get('source'):issues.append('No source attribution')
            if any(e.get('type')=='aperture' for e in elements):issues.append('Aperture offset and f-number conventions require verified conversion')
            fingerprint=hashlib.sha256(json.dumps(elements,sort_keys=True).encode()).hexdigest()
            if elements and fingerprint in fingerprints:issues.append('Duplicate prescription: '+fingerprints[fingerprint])
            elif elements:fingerprints[fingerprint]=name
            if family:families[family]+=1
            records.append({'file':name,'name':data.get('name'),'family':family,'source':data.get('source'),'sha256':hashlib.sha256(raw).hexdigest(),'issues':issues,'admitted_for_training':False})
    return {'source_archive':str(source),'entries':len(records),'recognized_prescriptions':sum(bool(r.get('name')) for r in records),'distinct_patent_identifiers':len(families),'admitted_for_training':0,'note':'Inventory and provenance screening only. No original prescription has been verified by this script. Existing quality flags and commercial names are not independent evidence.','records':records}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('archive');parser.add_argument('--output',default='validation/private-reference-audit.json');args=parser.parse_args();result=audit(args.archive);Path(args.output).write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps({k:v for k,v in result.items() if k!='records'},indent=2))
