"""Safe, dimension-checked pickups with stable references and cycle detection."""
import ast,math
from dataclasses import dataclass


@dataclass(frozen=True)
class Quantity:
    value:float
    dimension:tuple=(0,0)  # powers of millimetres and degrees


def dimension(ref):
    prop=ref['property']
    if prop in ('radius','thickness','aperture','sensor_distance','sensor_offset','sensor_width','sensor_height','decenter','group_position'):return (1,0)
    if prop in ('angle','tilt'):return (0,1)
    if prop.startswith('A') and prop[1:].isdigit() and 0<=int(prop[1:])<12:return (-3-2*int(prop[1:]),0)
    if prop in ('conic','zoom','focus_factor','control','index','dispersion'):return (0,0)
    raise ValueError('Unsupported relationship parameter: '+prop)


def reference_key(ref):
    return (ref.get('surface_uid'),ref.get('assembly'),ref.get('material'),ref.get('group'),ref.get('control'),ref.get('configuration',0),ref['property'],ref.get('axis',0))


def get(p,ref):
    try:return _get(p,ref)
    except (KeyError,AttributeError,IndexError,StopIteration) as exc:raise ValueError('Parameter references a missing or incompatible entity') from exc


def _get(p,ref):
    dimension(ref)
    prop=ref['property']
    if prop=='control':return p.motion['controls'][ref['control']]['value']
    if prop=='focus_factor':return p.motion.get('focus_factor',0.)
    if prop=='group_position':return p.configurations[ref.get('configuration',0)]['groups'].get(ref['group'],0.)
    if ref.get('assembly'):
        entity=next((a for a in p.assemblies if a['name']==ref['assembly']),None)
        if entity is None:raise ValueError('Parameter references a missing assembly')
        value=entity.get(prop,[0.,0.,0.])
    elif ref.get('surface_uid'):
        entity=next((s for s in p.surfaces if s.uid==ref['surface_uid']),None)
        if entity is None:raise ValueError('Parameter references a missing surface')
        value=entity.coefficients[int(prop[1:])] if prop.startswith('A') else getattr(entity,prop)
    elif prop in ('index','dispersion'):value=getattr(p.materials[ref['material']],prop+'_offset')
    else:value=getattr(p,prop)
    return value[ref.get('axis',0)] if prop in ('decenter','tilt') else value


def put(p,ref,value):
    get(p,ref)
    value=float(value);prop=ref['property']
    if not math.isfinite(value):raise ValueError('Nonfinite linked parameter')
    if prop=='control':p.motion['controls'][ref['control']]['value']=value;return
    if prop=='focus_factor':p.motion['focus_factor']=value;return
    if prop=='group_position':p.configurations[ref.get('configuration',0)]['groups'][ref['group']]=value;return
    if ref.get('assembly'):entity=next(a for a in p.assemblies if a['name']==ref['assembly']);entity.setdefault(prop,[0.,0.,0.])[ref.get('axis',0)]=value;return
    if ref.get('surface_uid'):
        s=next((s for s in p.surfaces if s.uid==ref['surface_uid']),None)
        if s is None:raise ValueError('Parameter references a missing surface')
        if prop.startswith('A'):s.coefficients[int(prop[1:])]=value
        elif prop in ('decenter','tilt'):getattr(s,prop)[ref.get('axis',0)]=value
        else:setattr(s,prop,value)
    elif prop in ('index','dispersion'):
        if hasattr(p.materials,'with_editable'):p.materials=p.materials.with_editable(ref['material'])
        setattr(p.materials[ref['material']],prop+'_offset',value)
    else:setattr(p,prop,value)


def expression(text,variables):
    units={'mm':Quantity(1,(1,0)),'cm':Quantity(10,(1,0)),'m':Quantity(1000,(1,0)),'um':Quantity(.001,(1,0)),'nm':Quantity(1e-6,(1,0)),'deg':Quantity(1,(0,1)),'rad':Quantity(180/math.pi,(0,1)),'pi':Quantity(math.pi)}
    tree=ast.parse(text,mode='eval')
    if sum(1 for _ in ast.walk(tree))>128:raise ValueError('Expression is too complex')
    def evaluate(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):return Quantity(float(node.value))
        if isinstance(node,ast.Name):
            if node.id not in variables and node.id not in units:raise ValueError('Unknown parameter name: '+node.id)
            return variables.get(node.id,units.get(node.id))
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
            a=evaluate(node.operand);return Quantity(-a.value if isinstance(node.op,ast.USub) else a.value,a.dimension)
        if isinstance(node,ast.BinOp):
            a,b=evaluate(node.left),evaluate(node.right)
            if isinstance(node.op,(ast.Add,ast.Sub)):
                if a.dimension!=b.dimension:raise ValueError('Unit mismatch in addition')
                return Quantity(a.value+(b.value if isinstance(node.op,ast.Add) else -b.value),a.dimension)
            if isinstance(node.op,(ast.Mult,ast.Div)):
                sign=1 if isinstance(node.op,ast.Mult) else -1
                return Quantity(a.value*b.value if sign==1 else a.value/b.value,tuple(x+sign*y for x,y in zip(a.dimension,b.dimension)))
            if isinstance(node.op,ast.Pow):
                if b.dimension!=(0,0) or b.value!=int(b.value) or abs(b.value)>32:raise ValueError('Powers require a bounded integer')
                return Quantity(a.value**int(b.value),tuple(int(b.value)*d for d in a.dimension))
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and len(node.args)==1 and not node.keywords:
            a=evaluate(node.args[0]);name=node.func.id
            if name in ('sin','cos','tan'):
                if a.dimension not in ((0,0),(0,1)):raise ValueError('Trig functions require angles')
                angle=math.radians(a.value) if a.dimension==(0,1) else a.value;return Quantity(getattr(math,name)(angle))
            if name=='sqrt':
                if any(d%2 for d in a.dimension):raise ValueError('Square root requires even unit powers')
                return Quantity(math.sqrt(a.value),tuple(d//2 for d in a.dimension))
            if name=='abs':return Quantity(abs(a.value),a.dimension)
        raise ValueError('Unsupported expression syntax')
    try:result=evaluate(tree.body)
    except (OverflowError,ZeroDivisionError,TypeError) as exc:raise ValueError('Invalid parameter expression') from exc
    if not math.isfinite(result.value):raise ValueError('Nonfinite parameter expression')
    return result


def evaluate_links(p):
    links={};visited=set();active=set()
    for link in p.links:
        key=reference_key(link['target'])
        if key in links:raise ValueError('Duplicate linked target')
        dimension(link['target']);links[key]=link
    def visit(key):
        if key in active:raise ValueError('Parameter dependency cycle')
        if key in visited or key not in links:return
        active.add(key);link=links[key];variables={}
        for name,ref in link.get('inputs',{}).items():
            if not name.isidentifier() or name in ('mm','cm','m','um','nm','deg','rad','pi','sin','cos','tan','sqrt','abs'):raise ValueError('Invalid input name')
            visit(reference_key(ref));variables[name]=Quantity(get(p,ref),dimension(ref))
        result=expression(link['expression'],variables)
        if result.dimension!=dimension(link['target']):raise ValueError('Unit mismatch for linked target')
        put(p,link['target'],result.value);active.remove(key);visited.add(key)
    for key in links:visit(key)


def validate_rules(p):
    for rule in p.parameter_rules:
        value=get(p,rule);dimension(rule)
        if rule.get('fixed') and not math.isclose(value,rule['value'],rel_tol=1e-12,abs_tol=1e-14):raise ValueError('Fixed parameter cannot change')
        if 'lower' in rule and value<rule['lower'] or 'upper' in rule and value>rule['upper']:raise ValueError('Parameter is outside its bounds')
