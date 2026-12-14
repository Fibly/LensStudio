"""Format detection and source-preserving, diagnostic prescription import."""
from dataclasses import dataclass,field
from pathlib import Path,PurePosixPath
import ast
import math
import re
import urllib.parse
import urllib.request
from .model import Project,Surface,Material,example


@dataclass
class ImportResult:
    project: Project
    report: dict
    raw: bytes=b''
    source_name: str=''
    projects: list=field(default_factory=list)


def numeric_expression(text,variables):
    """Small arithmetic grammar for published distance references; no eval."""
    text=text.strip()
    if text.lower() in ('infinity','inf','∞'):return float('inf')
    if len(text)>256:raise ValueError('Distance expression is too long')
    try:node=ast.parse(text,mode='eval').body
    except (SyntaxError,MemoryError,RecursionError) as error:raise ValueError('Distance expression is not valid arithmetic') from error
    def evaluate(n,depth=0):
        if depth>24:raise ValueError('Expression is too deeply nested')
        if isinstance(n,ast.Constant) and type(n.value) in (int,float):return float(n.value)
        if isinstance(n,ast.Name) and n.id in variables:return float(variables[n.id])
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.UAdd,ast.USub)):return evaluate(n.operand,depth+1)*(1 if isinstance(n.op,ast.UAdd) else -1)
        if isinstance(n,ast.BinOp):
            a=evaluate(n.left,depth+1);b=evaluate(n.right,depth+1)
            if isinstance(n.op,ast.Add):return a+b
            if isinstance(n.op,ast.Sub):return a-b
            if isinstance(n.op,ast.Mult):return a*b
            if isinstance(n.op,ast.Div):return a/b
        raise ValueError('Unsupported prescription expression: '+text)
    return evaluate(node)


def opticalbench_projects(text):
    sections={};section='';variables={};title='OpticalBench prescription';warnings=[]
    for line in text.splitlines():
        line=line.strip()
        if not line or line.startswith(('#',';')):continue
        if line.startswith('[') and ']' in line:
            section=re.sub(r'[^a-z]','',line[1:line.index(']')].lower());sections.setdefault(section,[])
        else:sections.setdefault(section,[]).append(line)
    for line in sections.get('descriptivedata',[]):
        parts=re.split(r'\t+|\s*=\s*',line,maxsplit=1)
        if len(parts)==2 and parts[0].lower() in ('title','name'):title=parts[1]
    variable_rows=[]
    for line in sections.get('variabledistances',[]):
        parts=re.split(r'\t+|\s*=\s*|\s{2,}',line)
        if len(parts)<2:warnings.append('Unsupported variable distance record: '+line);continue
        try:values=[numeric_expression(v,variables) for v in parts[1:] if v.strip()]
        except (ValueError,SyntaxError,ZeroDivisionError):warnings.append('Unresolved variable distance record: '+line);continue
        if values:variable_rows.append((parts[0],values));variables[parts[0]]=values[0]
    supported={'descriptivedata','variabledistances','lensdata','constants'}
    for key,records in sections.items():
        if key and key not in supported and records:warnings.append(f'Unsupported OpticalBench section [{key}]: '+str(len(records))+' records preserved in source text; not applied')
    configurations=max([len(values) for _,values in variable_rows]+[1]);projects=[]
    if configurations>64:raise ValueError('OpticalBench data has more than 64 configurations')
    for config in range(configurations):
        values={name:row[min(config,len(row)-1)] for name,row in variable_rows};p=example();p.name=title+(f' · configuration {config+1}' if configurations>1 else '');p.surfaces=[]
        for line in sections.get('lensdata',[]):
            parts=line.split('\t') if '\t' in line else re.split(r'\s+',line)
            parts=[part.strip() for part in parts]
            if len(parts)<3 or not re.match(r'^\d',parts[0]):continue
            label,radius,thickness=parts[:3]
            if label=='0':continue
            stop='AS' in label.upper() or radius.upper()=='AS'
            r=0. if stop else numeric_expression(radius,values)
            t=numeric_expression(thickness,values)
            nd=float(parts[3]) if len(parts)>3 and parts[3] else 1.
            vd=float(parts[4]) if len(parts)>4 and parts[4] else 0.
            diameter=numeric_expression(parts[4],values) if stop and len(parts)>4 and parts[4] else numeric_expression(parts[5],values) if len(parts)>5 and parts[5] else (p.surfaces[-1].aperture*2 if p.surfaces else 25.)
            material='Air'
            if nd>1:
                material='Glass'+str(len(p.materials));p.materials[material]=Material.from_abbe(material,nd,vd) if vd>0 else Material(material,coefficients=[nd])
            p.surfaces.append(Surface(0 if not math.isfinite(r) else r,t,diameter/2,material,'stop' if stop else 'plane' if not math.isfinite(r) or r==0 else 'sphere'))
        if not p.surfaces:raise ValueError('No recognized OpticalBench lens data')
        p.sensor_distance=p.surfaces[-1].thickness;p.surfaces[-1].thickness=0.
        p.provenance={'format':'OpticalBench','source_text':text,'source_constants':sections.get('constants',[]),'configuration':config,'warnings':warnings,'material_note':'nd/Vd represented by two-term Cauchy'}
        p.validate();projects.append(p)
    return projects


def resolve_bench_url(source):
    url=urllib.parse.urlsplit(str(source))
    if url.hostname not in ('www.photonstophotos.net','photonstophotos.net') or url.username or url.password:raise ValueError('Use a Photons to Photos OpticalBench or GOI URL')
    if url.fragment:
        relative=urllib.parse.unquote(url.fragment.split(',')[0]);path=PurePosixPath(relative)
        if path.is_absolute() or '..' in path.parts:raise ValueError('Unsafe prescription URL')
        source=urllib.parse.urljoin('https://www.photonstophotos.net/GeneralTopics/Lenses/OpticalBench/',relative)
    else:source=urllib.parse.urlunsplit(('https',url.netloc,url.path,url.query,''))
    if not urllib.parse.urlsplit(source).path.endswith('.txt'):raise ValueError('The URL must identify downloadable prescription text')
    return source


def import_project(source,cancel=None):
    try:return _import_project(source,cancel)
    except (TypeError,AttributeError,KeyError,IndexError,RecursionError,OverflowError,ZeroDivisionError,MemoryError,SyntaxError) as error:
        from .model import malformed_message
        raise ValueError('Could not read '+Path(str(source)).name+': '+malformed_message(error)) from error


def _import_project(source,cancel=None):
    from . import exchange
    is_url=str(source).startswith(('http://','https://'))
    if is_url:
        url=resolve_bench_url(source);limit=16*1024*1024;chunks=[];size=0
        with urllib.request.urlopen(url,timeout=20) as response:
            while True:
                if cancel is not None and cancel.is_set():raise InterruptedError('Download cancelled')
                chunk=response.read(256*1024)
                if not chunk:break
                chunks.append(chunk);size+=len(chunk)
                if size>limit:raise ValueError('Prescription download exceeds 16 MiB')
        raw=b''.join(chunks)
        name=PurePosixPath(urllib.parse.urlsplit(url).path).name;text=exchange.decode_text(raw);projects=opticalbench_projects(text);p=projects[0]
    else:
        path=Path(source);raw=path.read_bytes();name=path.name;ext=path.suffix.lower();projects=[]
        if ext=='.zos':raise ValueError('Binary Zemax .zos is outside the supported import set; export a sequential text .zmx prescription and companion AGF')
        if ext=='.lenspack':
            from .project_bundle import import_bundle
            p=import_bundle(path)
        elif ext=='.zmx':p=exchange.read_zmx(path)
        elif ext in ('.lens','.json'):p=Project.from_dict(__import__('json').loads(raw))
        else:
            text=exchange.decode_text(raw)
            if '[lensdata]' in re.sub(r'\s+','',text.lower()):projects=opticalbench_projects(text);p=projects[0]
            elif re.search(r'^\s*SURF\s+\d',text,re.M):p=exchange.read_zmx(path)
            elif re.search(r'^\s*ior1\s*=',text,re.M):p=exchange.read_lenssim(path)
            else:raise ValueError('Unrecognized prescription text; choose Lens Sim or OpticalBench data')
    # A native project keeps its authored source; an imported prescription records where it came from.
    if Path(source).suffix.lower() not in ('.lens','.json','.lenspack') or not p.provenance.get('source'):p.provenance['source']=str(source)
    from .motion_validation import refresh_motion_findings
    motion=refresh_motion_findings(p)
    report={'source':str(source),'format':p.provenance.get('format',Path(name).suffix),'warnings':p.provenance.get('warnings',[]),'errors':[],'configurations':len(projects) or 1}
    report['motion_validation']=motion
    return ImportResult(p,report,raw,name,projects or [p])
