"""Portable native project bundles with hash-verified local assets."""
from pathlib import Path,PurePosixPath
import hashlib,json,zipfile,re,stat,uuid,shutil
from .model import Project
from .storage import atomic_destination,file_lock,replace_file

def save_bundle(project,path,cancel=None):
    p=project.clone();assets={}
    def include(source,name):
        if cancel is not None and cancel.is_set():raise InterruptedError('Bundle save cancelled')
        source=Path(source)
        if not source.is_file():raise ValueError('Missing project dependency: '+str(source))
        data=source.read_bytes();assets[name]=data;return name
    def collect(document,prefix):
        jitter=document.get('jitter',{});preview=document.get('preview',{})
        if jitter.get('reference_model'):jitter['reference_model']=include(jitter['reference_model'],prefix+'reference-model.json')
        for index,goal in enumerate(jitter.get('workbench',{}).get('goals',[])):
            if goal.get('reference_image'):goal['reference_image']=include(goal['reference_image'],prefix+f'optimizer-reference-{index}.npy')
        source=preview.get('scene_path')
        if source:
            source=Path(source);name=prefix+'subject'+source.suffix.lower();include(source,name)
            if source.suffix.lower()=='.gltf':
                data=json.loads(assets[name])
                for kind in ('buffers','images'):
                    for index,item in enumerate(data.get(kind,[])):
                        uri=item.get('uri','')
                        if not uri or uri.startswith('data:'):continue
                        if '://' in uri:raise ValueError('Remote glTF dependencies must be downloaded and reviewed before bundling')
                        from urllib.parse import unquote
                        dependency=source.parent/unquote(uri);member=f'{prefix}{kind}-{index}{dependency.suffix}';include(dependency,member);item['uri']=PurePosixPath(member).name
                assets[name]=json.dumps(data).encode('utf8')
            preview['scene_path']=name
        for index,snapshot in enumerate(document.get('snapshots',{}).values()):collect(snapshot,prefix+f'snapshot-{index}/')
    document=p.to_dict();collect(document,'assets/')
    manifest={name:hashlib.sha256(data).hexdigest() for name,data in assets.items()}
    with atomic_destination(path,cancel) as temp:
        with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('project.json',json.dumps(document,allow_nan=False));z.writestr('assets.json',json.dumps(manifest))
            for name,data in assets.items():
                if cancel is not None and cancel.is_set():raise InterruptedError('Bundle save cancelled')
                z.writestr(name,data)

def import_bundle(path):
    """Stage a complete source copy before extraction; never write beside the source."""
    from .runtime import user_directory
    import uuid,shutil
    path=Path(path);folder=user_directory()/'imports'/uuid.uuid4().hex;folder.mkdir(parents=True)
    staged=folder/path.name
    try:shutil.copy2(path,staged);return load_bundle(staged)
    except Exception:
        shutil.rmtree(folder);raise


BUNDLE_LIMIT=512*1024*1024
DOCUMENT_LIMIT=64*1024*1024


def _read(z,name,limit):
    """A member's bytes, read no further than the limit whatever its header says."""
    with z.open(name) as stream:data=stream.read(limit+1)
    if len(data)>limit:raise ValueError('Project bundle member exceeds its size limit: '+name)
    return data


def load_bundle(path):
    try:return _load_bundle(path)
    except (TypeError,AttributeError,KeyError,IndexError,RecursionError,OverflowError,ZeroDivisionError) as error:
        from .model import malformed_message
        raise ValueError('The project bundle is not valid: '+malformed_message(error)) from error


def _load_bundle(path):
    path=Path(path);root=path.with_suffix('.assets').resolve()
    if root.parent!=path.resolve().parent:raise ValueError('Asset directory resolves outside the project directory')
    with zipfile.ZipFile(path) as z:
        members=z.infolist()
        if sum(i.file_size for i in members)>512*1024*1024:raise ValueError('Project bundle exceeds 512 MiB uncompressed limit')
        names=set()
        for info in members:
            folded=info.filename.casefold()
            if folded in names:raise ValueError('Duplicate project bundle member')
            names.add(folded)
            if stat.S_ISLNK(info.external_attr>>16):raise ValueError('Unsafe project asset symlink')
        if 'project.json' not in names or 'assets.json' not in names:raise ValueError('The project bundle has no project or asset manifest')
        p=Project.from_dict(json.loads(_read(z,'project.json',DOCUMENT_LIMIT)));manifest=json.loads(_read(z,'assets.json',DOCUMENT_LIMIT));assets={};remaining=BUNDLE_LIMIT
        if not isinstance(manifest,dict):raise ValueError('Invalid project asset manifest')
        for name,digest in manifest.items():
            member=PurePosixPath(name)
            reserved=lambda part:part.split('.')[0].upper() in {'CON','PRN','AUX','NUL','CONIN$','CONOUT$',*[f'COM{i}' for i in (*range(1,10),'¹','²','³')],*[f'LPT{i}' for i in (*range(1,10),'¹','²','³')]}
            if not name.startswith('assets/') or member.is_absolute() or name!=member.as_posix() or any(part in ('.','..') or part.endswith((' ','.')) or reserved(part) for part in member.parts) or re.search(r'[\\<>:"|?*\x00-\x1f]',name):raise ValueError('Unsafe project asset path')
            if not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Invalid project asset checksum')
            if name.casefold() not in names:raise ValueError('Missing project bundle member: '+name)
            # Declared sizes can be false; the read itself is bounded.
            data=_read(z,name,remaining);remaining-=len(data)
            if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('Project asset checksum mismatch')
            assets[name]=data
        if any(not i.is_dir() and i.filename not in {'project.json','assets.json',*manifest} for i in members):raise ValueError('Unlisted project bundle member')
    # Content-addressed versions prevent a later open from mutating dependencies
    # retained by an already-open document or a running optical job.
    destination_root=root/hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
    def resolve(document):
        for goal in document.get('jitter',{}).get('workbench',{}).get('goals',[]):
            if goal.get('reference_image'):
                name=goal['reference_image']
                if name not in manifest:raise ValueError('Missing bundled optimizer image reference')
                goal['reference_image']=str(destination_root.joinpath(*PurePosixPath(name).parts))
        for field,key in ((document.get('jitter',{}),'reference_model'),(document.get('preview',{}),'scene_path')):
            if field.get(key):
                if field[key] not in assets:raise ValueError('Unbundled project dependency')
                field[key]=str(destination_root/field[key])
        for snapshot in document.get('snapshots',{}).values():resolve(snapshot)
    document=p.to_dict();resolve(document);p=Project.from_dict(document)
    if assets:
        root.mkdir(parents=True,exist_ok=True)
        with file_lock(root/'.extract.lock'):
            if destination_root.exists():
                for name,digest in manifest.items():
                    destination=destination_root/name
                    if not destination.resolve().is_relative_to(root) or not destination.is_file() or hashlib.sha256(destination.read_bytes()).hexdigest()!=digest:raise ValueError('Previously extracted project assets have changed')
            else:
                stage=root/('.stage-'+uuid.uuid4().hex);stage.mkdir()
                try:
                    for name,data in assets.items():
                        destination=stage/name
                        if not destination.resolve().is_relative_to(stage):raise ValueError('Asset destination resolves outside the project directory')
                        destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(data)
                    replace_file(stage,destination_root)
                finally:
                    if stage.exists():shutil.rmtree(stage)
    return p
