"""Explicit, conservative optical interchange. Unsupported records are reported."""
from pathlib import Path
import csv, json, math
import numpy as np
from .model import Surface,Material,example

def compatibility(p,format):
    issues=[]
    from .geometry import transformed
    if format not in ('lens','agf') and transformed(p):issues.append('This exporter cannot represent assembly/local transforms; use the native project format.')
    if format=='lenssim' and p.stop_uid:issues.append('Lens Sim cannot represent a refracting optical surface as the designated aperture stop.')
    if format!='lens' and any(m.index_offset or m.dispersion_offset for m in p.materials.values()):issues.append('Material perturbations require native format; this adapter cannot encode index/dispersion offsets.')
    if format=='zmx':
        if any(s.kind=='cylinder' for s in p.surfaces):issues.append('Cylindrical surfaces are not supported by this ZMX adapter.')
        if any(s.kind=='asphere' and any(s.coefficients[7:]) for s in p.surfaces):issues.append('ZMX EVENASPH supports A4 through A16 in this adapter; higher nonzero terms require the native or Lens Sim format.')
        if any(f.get('weight',1.)!=1. for f in p.analysis.get('fields',[])):issues.append('Nonuniform field weights require native format; this ZMX adapter cannot encode them.')
        if any(s.reflectance for s in p.surfaces):issues.append('Surface reflectance curves cannot be encoded by this ZMX adapter.')
    if format=='lenssim':
        if any(s.reflectance for s in p.surfaces):issues.append('Surface reflectance curves cannot be represented by Lens Sim; remove them explicitly before conversion.')
        stops=[i for i,s in enumerate(p.surfaces) if s.kind=='stop']
        if len(stops)>1 or any(i==0 or i==len(p.surfaces)-1 or p.surfaces[i-1].material!='Air' or p.surfaces[i+1].material=='Air' for i in stops):issues.append('Lens Sim stop conversion supports one stop in an internal air gap immediately before a glass element.')
        for i,s in enumerate(p.surfaces[:-1]):
            if s.material=='Air':continue
            b=p.surfaces[i+1]
            if s.kind=='cylinder' or b.kind=='cylinder':
                if any(v.kind not in ('cylinder','plane') and v.radius!=0 for v in (s,b)) or (s.kind==b.kind=='cylinder' and abs(s.angle-b.angle)>1e-8):issues.append('Lens Sim requires a common cylindrical axis for both sides of an element.')
        if p.surfaces[-1].material!='Air':issues.append('A final air exit surface is required.')
        if any(m.formula not in ('constant','cauchy') for m in p.materials.values()):issues.append('Dispersion requires an explicit nd/Vd approximation; automatic conversion is disabled.')
    return list(dict.fromkeys(issues))

def conversion_report(p,format):
    errors=compatibility(p,format);warnings=[]
    if format!='lens':
        if any(c['groups'] for c in p.configurations) or p.focusing.get('enabled') or p.motion.get('enabled'):warnings.append('Motion relationships are not represented: export one static configuration, or use Export as > Zoom configurations (ZMX).')
        if p.links:warnings.append('Parameter relationships are not retained in this format.')
        if p.barrel.get('enabled') or p.barrel.get('sections'):warnings.append('Barrel/baffle geometry and clipping settings are not retained by this exporter.')
        if any(p.physics.get(k) for k in ('coatings','polarization','absorption','thermal','radiometry')):warnings.append('Enabled physical models and calibrated settings are not retained by this exporter.')
        warnings.append('Native snapshots, optimizer state, reference models and preview settings are not included.')
    if format=='step':warnings.append('CAD geometry approximates analytical surfaces; review the exported tolerance sidecar.')
    if format=='lenssim':warnings.append('Lens Sim materials use nd/Vd; richer dispersion requires an explicit approximation.')
    return {'format':format,'can_export':not errors,'errors':errors,'warnings':warnings}

def write_zmx_configurations(p,path,cancel=None):
    from .storage import export_destination
    with export_destination(path,cancel) as staged:return _write_zmx_configurations(p,staged,cancel)

def _write_zmx_configurations(p,path,cancel=None):
    path=Path(path);files=[];table=[]
    for i,config in enumerate(p.configurations):
        if cancel and cancel.is_set():raise InterruptedError('Export cancelled')
        q=p.clone();q.zoom=config['position'];name=f'{path.stem}-{i+1:02}.zmx';write_zmx(q,path.with_name(name))
        files.append({'file':name,'name':config['name'],'position':config['position']})
        table.append([config['name'],config['position'],name,json.dumps(config['groups']),q.preview['distance']])
    with path.with_name(path.stem+'-configurations.csv').open('w',newline='',encoding='utf8') as f:
        writer=csv.writer(f);writer.writerow(['configuration','zoom_position','prescription','group_offsets_mm','subject_distance_mm']);writer.writerows(table)
    return {'files':files,'note':'Each file is a static configuration; full motion relationships remain in the native project.'}

def write_zmx(p,path):
    problems=compatibility(p,'zmx')
    if problems:raise ValueError('\n'.join(problems))
    from .optics import field_specs
    fields=field_specs(p);weights=p.analysis.get('wavelength_weights') or [1.]*len(p.wavelengths)
    distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance'];z=p.positions(distance=distance)
    # Finite sources are physical object coordinates. ZMX angle fields are
    # referenced to its entrance pupil, so encode these as Object Height.
    coordinates=[(f['x'],f['y']) if np.isinf(distance) else tuple(-distance*np.tan(np.deg2rad([f['x'],f['y']]))) for f in fields]
    lines=['VERS 190513 80 0','MODE SEQ','NAME '+p.name,'UNIT MM X W X CM MR CPMM','ENPD '+str(2*p.surfaces[0].aperture),f'FTYP {0 if np.isinf(distance) else 1} 0 1 0 0 0 0','XFLN '+' '.join(str(f[0]) for f in coordinates),'YFLN '+' '.join(str(f[1]) for f in coordinates)]
    lines+=['WAVM %d %.12g %.12g'%(i+1,w,weights[i]) for i,w in enumerate(p.wavelengths)]
    lines+=['SURF 0','  TYPE STANDARD','  CURV 0','  DISZ '+('INFINITY' if np.isinf(distance) else '%.16g'%(distance+z[0]))]
    medium='Air'
    for i,s in enumerate(p.surfaces):
        lines+=['SURF '+str(i+1),'  TYPE '+('EVENASPH' if s.kind=='asphere' else 'STANDARD'),'  CURV %.16g'%(0 if s.kind in ('plane','stop') or s.radius==0 else 1/s.radius),'  DISZ %.16g'%((z[i+1]-z[i]) if i<len(z)-1 else p.image_plane()-z[-1]),'  DIAM %.16g'%s.aperture,'  CONI %.16g'%s.conic]
        if s.kind=='stop' or s.uid==p.stop_uid:lines+=['  STOP']
        medium=medium if s.kind=='stop' else s.material
        if medium!='Air':lines+=['  GLAS '+medium+' 0 0 0 0 0 0 0 0']
        if s.kind=='asphere':lines+=['  PARM %d %.16g'%(j+2,a) for j,a in enumerate(s.coefficients[:7])]
    lines+=['SURF '+str(len(z)+1),'  TYPE STANDARD','  CURV 0','  DISZ 0','  DIAM '+str(p.sensor_width/2)]
    Path(path).write_text('\n'.join(lines),encoding='utf8');write_agf(p.materials,Path(path).with_suffix('.agf'))

def decode_text(raw):
    """Prescription and catalog text: UTF-16 with a byte-order mark, UTF-8, or
    the Windows-1252 code page that older optical tools write."""
    if raw.startswith((b'\xff\xfe',b'\xfe\xff')):return raw.decode('utf-16')
    try:return raw.decode('utf-8-sig')
    except UnicodeDecodeError:return raw.decode('cp1252',errors='replace')


class GlassCatalog(dict):
    """Materials read from an AGF; skipped lists glasses the catalog defines
    with dispersion formulas this application does not model."""
    def __init__(self):super().__init__();self.skipped=[]


def read_zmx(path):
    raw=Path(path).read_bytes();text=decode_text(raw)
    p=example();p.surfaces=[];p.wavelengths=[];issues=[];records=[];current=None;xfields=[];yfields=[];weights=[];warnings=[];field_type=0
    agf=Path(path).with_suffix('.agf')
    if agf.exists():
        catalog=read_agf(agf);p.materials.update(catalog)
        if catalog.skipped:warnings.append('Catalog glasses with unsupported dispersion formulas were not imported: '+', '.join(catalog.skipped))
    harmless={'VERS','MODE','UNIT','ENPD','FTYP','YFLN','GCAT','NAME','XFLN','WAVM','SURF','TYPE','CURV','DISZ','DIAM','CONI','GLAS','STOP','PARM','COMM'}
    for line in text.splitlines():
        parts=line.strip().split()
        if not parts:continue
        key=parts[0];args=parts[1:]
        if key not in harmless:issues.append('Unsupported ZMX record: '+key);continue
        if key=='NAME':p.name=' '.join(args)
        elif key=='MODE' and args[0]!='SEQ':issues.append('Only sequential MODE SEQ is supported')
        elif key=='UNIT' and args[0]!='MM':issues.append('Only millimetre prescriptions supported')
        elif key=='FTYP':
            if args[0] not in ('0','1'):issues.append('Only angle and object-height field coordinates (FTYP 0 or 1) are supported')
            else:field_type=int(args[0])
        elif key=='XFLN':xfields=list(map(float,args));p.fields=xfields
        elif key=='YFLN':yfields=list(map(float,args))
        elif key=='WAVM':p.wavelengths.append(float(args[1]));weights.append(float(args[2]) if len(args)>2 else 1.)
        elif key=='ENPD':warnings.append('ENPD '+args[0]+' mm retained in source; sampling/clipping uses explicit stop and physical DIAM clear apertures. Verify the entrance-pupil specification before scientific use.')
        elif key=='SURF':current={};records.append(current)
        elif current is not None:current.setdefault(key,[]).append(args)
    incident='Air'
    for rec in records[1:-1]:
        kind=rec.get('TYPE',[['STANDARD']])[0][0]
        if kind not in ('STANDARD','EVENASPH'):issues.append('Unsupported surface type '+kind);continue
        val=lambda k,default:float(rec.get(k,[[str(default)]])[0][0])
        c=val('CURV',0);material=rec.get('GLAS',[['Air']])[0][0]
        if material not in p.materials:issues.append('Missing glass definition '+material);continue
        s=Surface(1/c if c else 0,val('DISZ',0),val('DIAM',10),material,('asphere' if kind=='EVENASPH' else 'sphere' if c else 'plane'),val('CONI',0))
        if 'STOP' in rec:
            p.stop_uid=s.uid
            if kind=='STANDARD' and c==0 and incident==material:s.kind='stop';s.material='Air'
        for index,value,*_ in rec.get('PARM',[]):
            j=int(index)-2
            if kind=='EVENASPH' and 0<=j<7:s.coefficients[j]=float(value)
            elif float(value)!=0:issues.append('Unsupported asphere coefficient '+index)
        p.surfaces.append(s)
        incident=material
    if issues:raise ValueError('\n'.join(dict.fromkeys(issues)))
    if not p.surfaces:raise ValueError('No supported lens surfaces')
    p.sensor_distance=p.surfaces[-1].thickness;p.surfaces[-1].thickness=0
    if not p.wavelengths:p.wavelengths=[.5875618]
    if weights:p.analysis['wavelength_weights']=weights
    distance=float(records[0].get('DISZ',[['INFINITY']])[0][0])
    if np.isnan(distance) or distance<=0:raise ValueError('The ZMX object distance must be positive or INFINITY')
    p.analysis['conjugate']='infinity' if np.isinf(distance) else 'finite'
    if np.isfinite(distance):p.preview['distance']=distance
    if field_type==1 and not np.isfinite(distance):raise ValueError('ZMX Object Height fields require a finite object distance')
    if field_type==0 and np.isfinite(distance) and any(v!=0 for v in [*xfields,*yfields]):raise ValueError('Finite ZMX angle fields use an entrance-pupil reference; convert them to Object Height (FTYP 1) before import')
    count=max(len(xfields),len(yfields),1);fields=[(xfields[i] if i<len(xfields) else 0.,yfields[i] if i<len(yfields) else 0.) for i in range(count)]
    if field_type==1:fields=[tuple(np.rad2deg(np.arctan(-np.asarray(f)/distance))) for f in fields]
    p.analysis['fields']=[{'x':float(x),'y':float(y),'weight':1.} for x,y in fields];p.fields=[f['x'] for f in p.analysis['fields']]
    p.provenance={'source':str(path),'format':'Sequential ZMX','source_records':text.splitlines(),'warnings':warnings}
    p.validate();return p

def write_agf(materials,path):
    lines=['CC Lens Studio user materials']
    for key,m in materials.items():
        if key=='Air':continue
        nd=m.index(.5875618);den=m.index(.4861327)-m.index(.6562725);vd=(nd-1)/den if abs(den)>1e-14 else 1e9
        if m.formula=='sellmeier':formula=2;coef=m.coefficients
        elif m.formula=='schott':formula=1;coef=m.coefficients
        elif m.formula in ('constant','cauchy'):
            a=m.coefficients[0];b=m.coefficients[1] if m.formula=='cauchy' else 0;formula=1;coef=[a*a,0,2*a*b,b*b,0,0]
        else:raise ValueError('Unsupported AGF dispersion '+m.formula)
        lines+=['NM %s %d 0 %.12g %.12g 0 0 0'%(key,formula,nd,vd),'GC '+m.catalog,'CD '+' '.join('%.16g'%v for v in coef),'LD '+' '.join(map(str,m.wavelength_range))]
        lines+=m.metadata.get('agf_records',[])
    Path(path).write_text('\n'.join(lines),encoding='utf8')
    import hashlib
    Path(str(path)+'.identity.json').write_text(json.dumps({'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'catalogs':{name:m.catalog for name,m in materials.items()}},indent=2),encoding='utf8')

def read_agf(path):
    result=GlassCatalog();current=None
    for line in decode_text(Path(path).read_bytes()).splitlines():
        row=line.split()
        if not row:continue
        if row[0]=='NM':
            formula={'1':'schott','2':'sellmeier'}.get(row[2]) if len(row)>2 else None
            if not formula:
                # One unsupported glass must not reject the whole catalog.
                current=None;result.skipped.append(row[1] if len(row)>1 else '?');continue
            current=Material(row[1],formula,[],catalog=Path(path).stem);result[row[1]]=current
        elif row[0]=='CD' and current:current.coefficients=list(map(float,row[1:]))
        elif row[0]=='LD' and current:current.wavelength_range=list(map(float,row[1:3]))
        elif current:current.metadata.setdefault('agf_records',[]).append(line)
    sidecar=Path(str(path)+'.identity.json')
    if sidecar.exists():
        import hashlib
        identity=json.loads(sidecar.read_text(encoding='utf8'))
        if identity.get('sha256')!=hashlib.sha256(Path(path).read_bytes()).hexdigest():raise ValueError('AGF identity sidecar does not match the catalog')
        for name,m in result.items():m.catalog=identity.get('catalogs',{}).get(name,m.catalog)
    for m in result.values():m.index(.5875618)
    return result

def lenssim_values(p):
    problems=compatibility(p,'lenssim')
    if problems:raise ValueError('\n'.join(problems))
    from .optics import focal_lengths
    stops=[i for i,s in enumerate(p.surfaces) if s.kind=='stop'];stop=None
    if stops:
        from .optics import pupil_info
        index=stops[0];positions=p.positions();sensor_plane=p.image_plane();stop=(sum(s.material!='Air' for s in p.surfaces[:index]),p.surfaces[index].aperture,positions[index+1]-positions[index],pupil_info(p)['f_number_xy'][0]);p=p.clone()
        # Freeze the selected configuration before removing its stop record.
        for j in range(len(p.surfaces)-1):p.surfaces[j].thickness=positions[j+1]-positions[j]
        p.sensor_distance=sensor_plane-positions[-1]
        for surface in p.surfaces:surface.group=''
        p.configurations=[{'name':'Selected','position':0.,'groups':{}}];p.focusing={'enabled':False,'groups':[],'samples':[]}
        p.surfaces[index-1].thickness+=p.surfaces[index].thickness;p.surfaces.pop(index)
    z=p.positions();fnumber=abs(focal_lengths(p)[0])/(2*min(s.aperture for s in p.surfaces));values={'lens name':p.name,'lens info':p.name,'unit scale':.001,'default sensor size':p.sensor_width,'aperture idx':0,'aperture r':min(s.aperture for s in p.surfaces),'f s pos start':p.image_plane()-z[0],'focus mode':2,'sensor pos':p.image_plane()-z[0],'f number':fnumber,'f stop':fnumber};element=0;asphere=0
    for j,a in enumerate(p.surfaces[:-1]):
        if a.material=='Air':continue
        b=p.surfaces[j+1];element+=1;i=element;m=p.materials[a.material];nd=m.index(.5875618);delta=m.index(.4861327)-m.index(.6562725);vd=(nd-1)/delta if abs(delta)>1e-12 else 1e9
        values.update({f'ior{i}':nd,f'V{i}':vd,f'd{2*i-1}':z[j+1]-z[j],f'd{2*i}':(z[j+2]-z[j+1]) if b.material=='Air' and j+2<len(z) else 0.})
        for k,s in ((2*i-1,a),(2*i,b)):
            values[f'r{k}']=s.radius if s.kind not in ('plane','stop') and s.radius else 1e9;values[f'dia{k}']=2*s.aperture
            if s.kind=='asphere':
                asphere+=1;slot=f'{asphere:02}';values['asphere surface idx '+slot]=k;values['K '+slot]=s.conic
                for c,coefficient in enumerate(s.coefficients,1):values[f'C{c} '+slot]=coefficient;values[f'C{c} exponent '+slot]=0.
        if a.kind=='cylinder' or b.kind=='cylinder':
            angle=a.angle if a.kind=='cylinder' else b.angle;values[f't{i}']=2;values[f'rot{i}']=math.radians(angle)
        else:values[f't{i}']=0;values[f'rot{i}']=0.
    if stop:
        index,radius,back_gap,fnumber=stop;values['aperture idx']=index;values['aperture r']=radius;values['aperture d']=back_gap;values[f'd{2*index}']-=back_gap
        if fnumber:values['f number']=fnumber;values['f stop']=fnumber
    return values

def approximate_lenssim_materials(p):
    q=p.clone();report=[]
    for name,m in p.materials.items():
        if m.formula in ('constant','cauchy'):continue
        nd=m.index(.5875618);vd=(nd-1)/(m.index(.4861327)-m.index(.6562725));approx=Material.from_abbe(name,nd,vd);approx.catalog=m.catalog;approx.wavelength_range=m.wavelength_range.copy();waves=np.linspace(*m.wavelength_range,101);error=max(abs(m.index(float(w))-approx.index(float(w))) for w in waves);q.materials[name]=approx
        report.append({'material':name,'source_formula':m.formula,'approximation':'Two-term Cauchy matched to nd and Abbe number','wavelength_range_um':m.wavelength_range,'sampled_max_index_error':error,'samples':101})
    return q,report

def write_lenssim(p,path):
    p.validate()
    Path(path).write_text('\n'.join(f'{k} = {v}' for k,v in lenssim_values(p).items()),encoding='utf8')

def read_lenssim(path):
    import re
    d={}
    for line in decode_text(Path(path).read_bytes()).splitlines():
        if '=' in line:
            k,v=line.split('=',1);d[k.strip()]=v.strip()
    scale=float(d.get('unit scale',1.))*1000
    if not math.isfinite(scale) or scale<=0:raise ValueError('Lens Sim unit scale must be finite and positive')
    p=example();p.name=d.get('lens name',Path(path).stem);p.surfaces=[];raw=[];raw_to_uid={};warnings=[]
    for i in range(1,101):
        if f'ior{i}' not in d or float(d[f'ior{i}'])==0:break
        nd=float(d[f'ior{i}']);vd=float(d.get(f'V{i}',0))
        m=Material.from_abbe(f'Glass{i}',nd,vd) if vd>0 else Material(f'Glass{i}',coefficients=[nd])
        p.materials[m.name]=m
        element_type=int(d.get(f't{i}',0))
        if element_type not in (0,1,2):raise ValueError(f'Unsupported Lens Sim element type t{i}={element_type}')
        kind='cylinder' if element_type else 'sphere';angle=math.degrees(float(d.get(f'rot{i}',0)))+(90 if element_type==1 else 0)
        fallback=max(float(d.get(f'dia{2*i-1}',0)),float(d.get(f'dia{2*i}',0)),float(d.get('aperture r',12.5))*2)
        for k,material in ((2*i-1,m.name),(2*i,'Air')):
            radius=float(d.get(f'r{k}',0));diameter=float(d.get(f'dia{k}',0))
            surface=Surface(0 if abs(radius)>=1e8 else radius*scale,float(d.get(f'd{k}',0))*scale,(diameter if diameter>0 else fallback)*scale/2,material,'plane' if abs(radius)>=1e8 or radius==0 else kind,angle=angle,aperture_unbounded=diameter<=0)
            for slot in range(1,21):
                suffix=f'{slot:02}'
                if int(d.get('asphere surface idx '+suffix,0))==k:
                    surface.kind='asphere';surface.conic=float(d.get('K '+suffix,0))
                    surface.coefficients=[float(d.get(f'C{j} '+suffix,0))*10**float(d.get(f'C{j} exponent '+suffix,0))*scale**(-2*j-1) for j in range(1,13)]
            raw_to_uid[k]=surface.uid;raw.append(surface)
    if not raw:raise ValueError('No recognized Lens Sim elements')
    if 'ior101' in d and float(d.get('ior101',0) or 0)!=0:warnings.append('Only the first 100 Lens Sim elements were imported.')
    stop_idx=int(d.get('aperture idx',0));stop=None
    # The source adds aperture d to the gap following its indexed element.
    # Negative aperture d is meaningful, including an external rear stop.
    if stop_idx:
        if not 0<2*stop_idx<=len(raw):raise ValueError('Lens Sim aperture index is outside the prescription')
        gap=2*stop_idx-1;stop_z=sum(s.thickness for s in raw[:gap+1]);apd=float(d.get('aperture d',0))*scale
        raw[gap].thickness+=apd
        if raw[gap].thickness < -1e-6:raise ValueError('Lens Sim stop leaves a negative physical gap')
        raw[gap].thickness=max(0.,raw[gap].thickness)
        stop=Surface(0,0,float(d.get('aperture r',12.5))*scale,'Air','stop')
    else:stop_z=0
    entries=[];z=0.
    for surface in raw:
        entries.append((z,surface));z+=surface.thickness
    if stop:entries.append((stop_z,stop))
    # Snap only arithmetic roundoff, then break coincident-vertex ties using
    # the indexed source element. Its rear interface precedes the stop, while
    # the following element's front interface follows it. Appending a stop after
    # every coincident interface places an internal stop inside the next glass.
    if stop:
        nearest=min((position for position,surface in entries if surface is not stop),key=lambda position:abs(position-stop_z))
        if abs(nearest-stop_z)<=max(1e-12,abs(stop_z)*1e-14):entries[-1]=(nearest,stop)
    source_order={surface.uid:i for i,surface in enumerate(raw)}
    if stop:source_order[stop.uid]=2*stop_idx-.5
    entries.sort(key=lambda e:(e[0],source_order[e[1].uid]))
    merged=[];remap={}
    for position,surface in entries:
        if merged and merged[-1][1].material=='Air' and abs(merged[-1][0]-position)<1e-10 and merged[-1][1].radius==surface.radius and merged[-1][1].kind==surface.kind and merged[-1][1].coefficients==surface.coefficients:
            remap[merged[-1][1].uid]=surface.uid;merged[-1]=(position,surface)
        else:merged.append((position,surface))
    p.surfaces=[surface for _,surface in merged]
    for i,surface in enumerate(p.surfaces):surface.thickness=merged[i+1][0]-merged[i][0] if i+1<len(merged) else 0.
    laws=[]
    for control,prefix,count in [('zoom','zoom',6),('focus','rack focus',5)]:
        for slot in range(1,count+1):
            label=f'{prefix}{slot:02}' if control=='zoom' else f'{prefix}{slot:02}'
            idx=int(d.get(label+' idx',0))
            if not idx:continue
            uid=raw_to_uid.get(idx*2)
            if uid is None:raise ValueError('Motion law references a missing Lens Sim element')
            uid=remap.get(uid,uid)
            affected=[s.uid for k,s in enumerate(raw) if k>=idx*2]
            if stop and stop_idx>=idx:affected.append(stop.uid)
            affected=[remap.get(u,u) for u in affected]
            laws.append({'name':label,'control':control,'after_uid':uid,'affected_uids':list(dict.fromkeys(affected)),'min':float(d.get(label+' min',0))*scale,'max':float(d.get(label+' max',0))*scale})
        label=prefix+' aperture d'
        if stop and (float(d.get(label+' min',0)) or float(d.get(label+' max',0))):
            laws.append({'name':label,'control':control,'after_uid':stop.uid,'affected_uids':[s.uid for _,s in merged if s is not stop and raw.index(s)>=stop_idx*2] ,'min':float(d.get(label+' min',0))*scale,'max':float(d.get(label+' max',0))*scale})
    controls={}
    legacy_idx=int(d.get('rack focus idx',0))
    if legacy_idx and not any(law['control']=='focus' for law in laws):
        samples=[float(d[key]) for key in sorted((k for k in d if re.fullmatch(r'rack focus p lut\d+',k)),key=lambda k:int(k.rsplit('lut',1)[1]))]
        if not 0<legacy_idx*2<len(raw) or len(samples)<2:raise ValueError('Legacy rack-focus law requires an internal gap and at least two source LUT samples')
        affected=[remap.get(s.uid,s.uid) for s in raw[legacy_idx*2:]]
        if stop and stop_idx>=legacy_idx:affected.append(stop.uid)
        controls['legacy_rack_focus']={'value':1.,'label':'Legacy rack focus LUT index','unit':'factor'}
        laws.append({'name':'Legacy rack focus LUT','control':'legacy_rack_focus','after_uid':remap.get(raw[legacy_idx*2-1].uid,raw[legacy_idx*2-1].uid),'affected_uids':list(dict.fromkeys(affected)),'min':samples[0],'max':samples[-1],'samples':[[i/(len(samples)-1),value] for i,value in enumerate(samples)]})
        warnings.append('Legacy rack-focus LUT positions (source mm) retained as a normalized sample-index control; source distance table is preserved without inventing a subject-distance mapping')
    p.motion={'enabled':bool(laws),'focus_factor':0.,'controls':controls,'laws':laws,'anchor_uid':remap.get(raw[-1].uid,raw[-1].uid),'source_lut':{k:v for k,v in d.items() if 'lut' in k}}
    sensor_size=float(d.get('default sensor size',36))
    p.sensor_width=sensor_size if sensor_size>1 else sensor_size*1000;p.sensor_height=p.sensor_width*2/3
    applied={'lens name','unit scale','default sensor size','aperture idx','aperture d','aperture r','focus mode','sensor pos','f s pos end'}
    if controls:applied.update(k for k in d if k=='rack focus idx' or re.fullmatch(r'rack focus p lut\d+',k))
    for key in d:
        matched=re.fullmatch(r'(ior|V|t|rot)(\d+)',key)
        if matched and 1<=int(matched[2])<=len(raw)//2:applied.add(key)
        matched=re.fullmatch(r'(r|d|dia)(\d+)',key)
        if matched and 1<=int(matched[2])<=len(raw):applied.add(key)
        matched=re.fullmatch(r'(?:asphere surface idx|K|C(\d+)(?: exponent)?) (\d+)',key)
        if matched and 1<=int(matched[2])<=20 and (matched[1] is None or int(matched[1])<=12):applied.add(key)
        if re.fullmatch(r'zoom0[1-6] (?:idx|min|max)|rack focus0[1-5] (?:idx|min|max)|(?:zoom|rack focus) aperture d (?:min|max)',key):applied.add(key)
    unsupported={key:value for key,value in d.items() if key not in applied}
    if unsupported:warnings.append('Source records preserved but not applied: '+', '.join(sorted(unsupported)))
    if any(float(d.get(f'V{i}',0))>0 for i in range(1,len(raw)//2+1)):warnings.append('nd/Vd dispersion uses a two-term Cauchy approximation; no source Sellmeier data was provided')
    p.provenance={'source':str(path),'format':'Lens Sim','source_unit_scale':scale/1000,'source_records':d,'unapplied_records':unsupported,'warnings':warnings,'note':'nd/Vd is represented by two-term Cauchy; source focus factors are independent of subject distance.'}
    from .optics import autofocus
    if int(d.get('focus mode',1))==2 and 'sensor pos' in d:p.sensor_distance=float(d['sensor pos'])-merged[-1][0]
    else:
        p.sensor_distance=max(float(d.get('f s pos end',50)),1.)
        # The sensor is focused on the document's subject distance, so the first
        # preview and analyses are in focus; the infinity position is recorded.
        try:
            far=autofocus(p).sensor_distance;p=autofocus(p,p.preview['distance'])
            p.provenance['warnings'].append(f"Sensor focused on the {p.preview['distance']:g} mm subject distance (sensor gap {p.sensor_distance:.4f} mm; {far:.4f} mm at infinity). Use Focus on subject after changing the distance")
        except ValueError:p.provenance['warnings'].append('Paraxial autofocus failed; retained the source far-focus sensor estimate')
    p.validate()
    from .motion_validation import refresh_motion_findings
    refresh_motion_findings(p)
    return p

def surface_sag(s,x,y):
    q=(x*np.cos(np.deg2rad(s.angle))+y*np.sin(np.deg2rad(s.angle)))**2 if s.kind=='cylinder' else x*x+y*y
    if s.kind in ('plane','stop'):return np.zeros_like(q)
    c=1/s.radius if s.radius else 0;disc=1-(1+s.conic)*c*c*q
    if np.any(disc<0):raise ValueError('Surface outside real sag domain')
    result=c*q/(1+np.sqrt(disc))
    if s.kind=='asphere':
        for j,a in enumerate(s.coefficients):result=result+a*q**(j+2)
    return result

def write_svg(p,path):
    issues=compatibility(p,'svg')
    if issues:raise ValueError('\n'.join(issues))
    z=p.positions();scale=min(5.,1100/max(p.image_plane()+20,1));width=1200;height=430+22*len(p.surfaces)
    lines=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">','<rect width="100%" height="100%" fill="white"/>','<path d="M0 200 H%d" stroke="#aaaaaa" stroke-dasharray="5 5"/>'%width]
    for i,s in enumerate(p.surfaces):
        y=np.linspace(-s.aperture,s.aperture,151);x=z[i]+surface_sag(s,np.zeros_like(y),y)
        points=' '.join(f'{30+a*scale:.4f},{200+b*scale:.4f}' for a,b in zip(x,y))
        spacing=z[i+1]-z[i] if i<len(z)-1 else p.image_plane()-z[i]
        lines+=[f'<polyline points="{points}" fill="none" stroke="#155e75" stroke-width="2"/>',f'<text x="{30+z[i]*scale}" y="{270+(i%3)*18}" font-size="10">{i+1}</text>',f'<text x="30" y="{430+i*22}" font-size="13">Surface {i+1}: R={s.radius:g} mm; selected spacing={spacing:g} mm; clear diameter={2*s.aperture:g} mm</text>']
    sensor=30+p.image_plane()*scale;lines+=[f'<path d="M{sensor} 130 V270" stroke="#7b476c"/><text x="{sensor}" y="110" font-size="14">Sensor</text>']
    lines+=['</svg>'];Path(path).write_text('\n'.join(lines),encoding='utf8')

def write_csv(p,path):
    issues=compatibility(p,'csv')
    if issues:raise ValueError('\n'.join(issues))
    with Path(path).open('w',newline='',encoding='utf8') as f:
        # One heading per asphere coefficient (A4, A6, ...), so every value sits under its name.
        terms=max((len(s.coefficients) for s in p.surfaces),default=0)
        w=csv.writer(f);w.writerow(['Surface','Type','Radius mm','Nominal spacing mm','Selected spacing mm','Semi aperture mm','Material','Conic',*[f'A{4+2*k}' for k in range(terms)],'Axis deg','Group']);positions=p.positions()
        for i,s in enumerate(p.surfaces):w.writerow([i+1,s.kind,s.radius,s.thickness,(positions[i+1] if i+1<len(positions) else p.image_plane())-positions[i],s.aperture,s.material,s.conic,*list(s.coefficients)+[0.]*(terms-len(s.coefficients)),s.angle,s.group])
    from .optics import analyze
    rows=analyze(p,n=17)['rows']
    with Path(path).with_name(Path(path).stem+'-analysis.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    with Path(path).with_name(Path(path).stem+'-configurations.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.writer(f);w.writerow(['Configuration','Zoom position','Group offsets mm'])
        for c in p.configurations:w.writerow([c['name'],c['position'],json.dumps(c['groups'])])
        w.writerow(['Focus distance mm','Zoom position','Group offsets mm'])
        for c in p.focusing.get('samples',[]):w.writerow([c['distance_mm'],c.get('zoom',0.),json.dumps(c['offsets'])])

def write_dxf(p,path):
    issues=compatibility(p,'dxf')
    if issues:raise ValueError('\n'.join(issues))
    import ezdxf
    d=ezdxf.new();d.units=4;m=d.modelspace()
    for i,(z,s) in enumerate(zip(p.positions(),p.surfaces)):
        y=np.linspace(-s.aperture,s.aperture,201);x=z+surface_sag(s,np.zeros_like(y),y);m.add_lwpolyline(list(zip(x,y)))
        m.add_text(f'S{i+1} R={s.radius:g} mm',dxfattribs={'height':1}).dxf.insert=(z,-s.aperture-3,0)
        if i<len(p.surfaces)-1:m.add_linear_dim(base=(z,-s.aperture-6),p1=(z,0),p2=(p.positions()[i+1],0),angle=0).render()
        if s.material!='Air':m.add_linear_dim(base=(z-4,0),p1=(z,-s.aperture),p2=(z,s.aperture),angle=90).render()
    d.saveas(path)

def write_step(p,path,tolerance=.001):
    issues=compatibility(p,'step')
    if issues:raise ValueError('\n'.join(issues))
    import cadquery as cq
    parts=[];z=p.positions();deviations=[]
    for i,s in enumerate(p.surfaces[:-1]):
        if s.material=='Air' or s.kind=='stop':continue
        b=p.surfaces[i+1]
        if s.kind=='cylinder' or b.kind=='cylinder':
            # Piecewise-planar watertight BRep; explicit tessellation tolerance.
            a=min(s.aperture,b.aperture);rings=max(16,int(np.ceil(a/np.sqrt(max(tolerance,1e-6)*20))));segments=max(64,rings*4)
            if rings>160:raise ValueError('Requested cylindrical STEP tolerance exceeds current mesh budget')
            from scipy.spatial import Delaunay
            xy=[[0.,0.]]
            for rr in np.linspace(a/rings,a,rings):
                xy.extend((rr*np.column_stack([np.cos(np.linspace(0,2*np.pi,segments,endpoint=False)),np.sin(np.linspace(0,2*np.pi,segments,endpoint=False))])).tolist())
            xy=np.array(xy);tri=Delaunay(xy);fz=z[i]+surface_sag(s,xy[:,0],xy[:,1]);bz=z[i+1]+surface_sag(b,xy[:,0],xy[:,1])
            centers=xy[tri.simplices].mean(1)
            error=max(float(np.max(abs(fz[tri.simplices].mean(1)-(z[i]+surface_sag(s,centers[:,0],centers[:,1]))))),float(np.max(abs(bz[tri.simplices].mean(1)-(z[i+1]+surface_sag(b,centers[:,0],centers[:,1]))))),float(a*(1-np.cos(np.pi/segments))))
            if error>tolerance:raise ValueError('Cylindrical STEP sample deviation exceeds tolerance; increase tolerance or refine the CAD implementation')
            deviations.append(error)
            if np.any(bz<=fz):raise ValueError('Lens surfaces intersect within clear aperture')
            vertices=np.concatenate([np.column_stack([xy,fz]),np.column_stack([xy,bz])]);N=len(xy);faces=[]
            def face(indices):
                pts=[cq.Vector(*vertices[k]) for k in indices];return cq.Face.makeFromWires(cq.Wire.makePolygon(pts+[pts[0]]))
            for ids in tri.simplices:
                faces.append(face(ids[::-1]));faces.append(face(ids+N))
            boundary=np.arange(N-segments,N)
            for k,j in zip(boundary,np.roll(boundary,-1)):faces.extend([face([k,j,j+N]),face([k,j+N,k+N])])
            solid=cq.Solid.makeSolid(cq.Shell.makeShell(faces))
            if not solid.isValid():raise ValueError('Cylindrical STEP shell did not form a valid solid')
            parts.append(solid);continue
        a=min(s.aperture,b.aperture);segments=32
        while True:
            r=np.linspace(0,a,segments+1);front=z[i]+surface_sag(s,r,np.zeros_like(r));back=z[i+1]+surface_sag(b,r,np.zeros_like(r))
            dense=np.linspace(0,a,segments*8+1)
            err=max(np.max(abs(np.interp(dense,r,front)-(z[i]+surface_sag(s,dense,np.zeros_like(dense))))),np.max(abs(np.interp(dense,r,back)-(z[i+1]+surface_sag(b,dense,np.zeros_like(dense))))))
            if err<=tolerance:break
            segments*=2
            if segments>8192:raise ValueError('Cannot meet STEP meridian approximation tolerance')
        if np.any(back<=front):raise ValueError('Lens surfaces intersect within the clear aperture')
        deviations.append(float(err))
        points=list(zip(r,front))+list(zip(r[::-1],back[::-1]));solid=cq.Workplane('XZ').polyline(points).close().revolve(360,(0,0),(0,1)).val();parts.append(solid)
    if not parts:raise ValueError('No closed lens solids')
    assembly=cq.Assembly(name='LensStudio')
    for index,part in enumerate(parts):assembly.add(part,name=f'Element_{index+1:02}',color=cq.Color(.65,.85,.95,.65))
    assembly.export(str(path),exportType='STEP')
    Path(str(path)+'.json').write_text(json.dumps({'representation':'Revolved adaptive meridians; triangulated BRep for cylindrical elements','requested_tolerance_mm':tolerance,'sampled_max_deviations_mm':deviations,'verification':'Meridian sag at eight points per segment; cylindrical triangle centroids and boundary chord sag; not a rigorous global bound','zoom':p.zoom},indent=2))

def field_text(row):return f'{row["field_deg"]:g}°'+(f', {row["field_y_deg"]:g}°' if row.get('field_y_deg') else '')
def offset_text(offsets):return ' · '.join(f'{name}: {value:g} mm' for name,value in offsets.items()) or 'none'
def write_pdf(p,path):
    issues=compatibility(p,'pdf')
    if issues:raise ValueError('\n'.join(issues))
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4,landscape
    from .optics import analyze
    c=canvas.Canvas(str(path),pagesize=landscape(A4));c.setTitle(p.name);c.setFont('Helvetica-Bold',22);c.drawString(40,550,p.name);c.setFont('Helvetica',10);c.drawString(40,525,'Optical prescription · mm · standalone Lens Studio')
    import textwrap
    y=503
    for key in ('designer','patent','source'):
        if p.provenance.get(key):
            for line in textwrap.wrap(key.title()+': '+str(p.provenance[key]),120):c.drawString(40,y,line);y-=13
    c.setStrokeColorRGB(.65,.7,.75);c.line(40,350,800,350);positions=p.positions();scale=min(680/max(p.image_plane()+15,40),90/(2*max(p.sensor_height/2,max(s.aperture for s in p.surfaces))));cy=405
    c.setStrokeColorRGB(.1,.4,.43);c.setLineWidth(1)
    for z,s in zip(positions,p.surfaces):
        ys=np.linspace(-s.aperture,s.aperture,120);xs=z+surface_sag(s,np.zeros_like(ys),ys);curve=c.beginPath();curve.moveTo(65+xs[0]*scale,cy+ys[0]*scale)
        for x,y in zip(xs[1:],ys[1:]):curve.lineTo(65+x*scale,cy+y*scale)
        c.drawPath(curve)
    sensor=65+p.image_plane()*scale;c.line(sensor,cy-p.sensor_height/2*scale,sensor,cy+p.sensor_height/2*scale);c.drawString(sensor-15,cy-30,'Sensor')
    c.setFillColorRGB(.1,.15,.2);c.setFont('Helvetica-Bold',11);c.drawString(40,329,'Surface prescription');c.setFont('Helvetica',10);y=306
    c.drawString(40,y,f'Selected zoom {p.zoom:g}; subject distance {p.preview["distance"]:g} mm; t = selected vertex spacing');y-=20
    for i,s in enumerate(p.surfaces):
        if y<50:c.showPage();y=540;c.setFont('Helvetica',10)
        spacing=positions[i+1]-positions[i] if i+1<len(positions) else p.image_plane()-positions[i]
        c.drawString(40,y,f'{i+1:02}  {s.kind:10}  R {s.radius:.5g}   t {spacing:.5g}   semi-aperture {s.aperture:.5g}   {s.material}');y-=18
    c.showPage();c.setFont('Helvetica-Bold',18);c.drawString(40,550,'Ray analysis');c.setFont('Helvetica',10);a=analyze(p,17);y=520
    c.drawString(40,y,('Object at infinity' if np.isinf(a['distance_mm']) else f'Finite object at {a["distance_mm"]:g} mm')+f'; EFL X / Y: {a["efl_x_mm"]:.6g} / {a["efl_y_mm"]:.6g} mm');y-=25
    for row in a['rows']:
        if y<50:c.showPage();y=540;c.setFont('Helvetica',10)
        c.drawString(40,y,f'Field {field_text(row)} · wavelength {row["wavelength_um"]:.5f} µm · RMS {row["rms_mm"]:.5g} mm · transmission {row["throughput_fraction"]:.2%}');y-=18
    c.showPage();c.setFont('Helvetica-Bold',18);c.drawString(40,550,'Spot diagrams');c.setFont('Helvetica',9)
    extent=max([np.max(abs(s-s.mean(0))) for s in a['spots'] if len(s)]+[.001]);sc=70/max(extent,.001)
    for i,points in enumerate(a['spots']):
        if i and i%9==0:c.showPage();c.setFont('Helvetica',9)
        idx=i%9;cx=140+(idx%3)*270;cy=430-(idx//3)*160;row=a['rows'][i];c.setFillColorRGB(.1,.15,.2);c.drawString(cx-85,cy+70,f'{field_text(row)} · {row["wavelength_um"]:.4f} µm');c.setStrokeColorRGB(.7,.75,.8);c.line(cx-75,cy,cx+75,cy);c.line(cx,cy-60,cx,cy+60);c.setFillColorRGB(.1,.45,.55)
        if len(points):
            for x,y in points-points.mean(0):c.circle(cx+x*sc,cy+y*sc,.7,stroke=0,fill=1)
    c.showPage();c.setFont('Helvetica-Bold',18);c.drawString(40,550,'Configurations and focus motion');c.setFont('Helvetica',10);y=515
    for config in p.configurations:
        if y<60:c.showPage();c.setFont('Helvetica',10);y=530
        for line in textwrap.wrap(f'{config["name"]}: zoom {config["position"]:g}; offsets {offset_text(config["groups"])}',120):
            if y<60:c.showPage();c.setFont('Helvetica',10);y=530
            c.drawString(40,y,line);y-=14
        y-=6
    for sample in p.focusing.get('samples',[]):
        if y<60:c.showPage();c.setFont('Helvetica',10);y=530
        for line in textwrap.wrap(f'Zoom {sample.get("zoom",0):g}; subject distance {sample["distance_mm"]:g} mm: {offset_text(sample["offsets"])}',120):
            if y<60:c.showPage();c.setFont('Helvetica',10);y=530
            c.drawString(40,y,line);y-=14
        y-=6
    c.drawString(40,max(35,y-20),'Engineering model limits and manufacturing constraints require independent review.')
    c.save()

def write_report_set(p,path,cancel=None):
    from .storage import export_destination
    with export_destination(path,cancel) as staged:return _write_report_set(p,staged,cancel)

def _write_report_set(p,path,cancel=None):
    path=Path(path);manifest=[]
    distances=sorted({p.preview['distance'],*[s['distance_mm'] for s in p.focusing.get('samples',[])]})
    for i,config in enumerate(p.configurations):
        for j,distance in enumerate(distances):
            if cancel and cancel.is_set():raise InterruptedError('Report export cancelled; previous files are preserved')
            q=p.clone();q.zoom=config['position'];q.preview['distance']=distance;stem=path.with_name(f'{path.stem}-zoom-{i+1:02}-focus-{j+1:02}')
            write_pdf(q,stem.with_suffix('.pdf'));write_svg(q,stem.with_suffix('.svg'));write_csv(q,stem.with_suffix('.csv'))
            manifest.append({'configuration':config['name'],'zoom':q.zoom,'subject_distance_mm':distance,'file_stem':stem.name})
            path.with_suffix('.reports.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    return manifest
