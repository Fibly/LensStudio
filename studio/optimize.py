"""Weighted merit evaluation; target satisfaction is independent of solver termination."""
import numpy as np
import os
import time
from contextlib import nullcontext
from scipy.optimize import least_squares
from .optics import analyze, focal_lengths, wave_analysis

def operands_for(p,target=None):
    return p.optimization.get('operands') or [
        {'type':'focal_length','target':float(target or p.optimization.get('focal_target',50)),'weight':1.,'tolerance':.5},
        {'type':'squeeze','target':p.optimization.get('squeeze_target',1.),'weight':1.,'tolerance':.01},
        {'type':'rms_spot','target':0.,'weight':p.optimization.get('spot_weight',1.),'tolerance':.01,'relation':'max'},
        {'type':'transmission','target':1.,'weight':5.,'tolerance':.05,'relation':'min'}]

def get_parameter(p,v):
    if v.get('surface_uid') or v.get('assembly') or v['property'] in ('control','focus_factor','sensor_offset','sensor_width','sensor_height','zoom','index','dispersion'):
        from .parameters import get
        return get(p,v)
    prop=v['property']
    if prop=='group_position':return p.configurations[v.get('configuration',0)]['groups'].get(v['group'],0.)
    if v.get('surface',0)==-1 or prop=='sensor_distance':return p.sensor_distance
    s=next(s for s in p.surfaces if s.uid==v['surface_uid']) if v.get('surface_uid') else p.surfaces[v['surface']]
    return s.coefficients[int(prop[1:])] if prop.startswith('A') else getattr(s,prop)

def put_parameter(p,v,value):
    from .parameters import reference_key,put
    v=dict(v)
    if 'surface' in v and v['surface']>=0 and not v.get('surface_uid'):v['surface_uid']=p.surfaces[v['surface']].uid
    if any(reference_key(link['target'])==reference_key(v) for link in p.links):raise ValueError('Optimize an independent input, not a linked parameter')
    if any(rule.get('fixed') and reference_key(rule)==reference_key(v) for rule in p.parameter_rules):raise ValueError('Cannot optimize a fixed parameter')
    if v.get('surface_uid') or v.get('assembly') or v['property'] in ('control','focus_factor','sensor_offset','sensor_width','sensor_height','zoom','index','dispersion'):
        put(p,v,value);return
    prop=v['property'];value=float(value)
    if prop=='group_position':p.configurations[v.get('configuration',0)]['groups'][v['group']]=value;return
    if v.get('surface',0)==-1 or prop=='sensor_distance':p.sensor_distance=value;return
    s=next(s for s in p.surfaces if s.uid==v['surface_uid']) if v.get('surface_uid') else p.surfaces[v['surface']]
    if prop.startswith('A'):s.coefficients[int(prop[1:])]=value
    else:setattr(s,prop,value)

def operand_error(value,op):
    if op.get('limits'):
        lower,upper=op['limits']
        if not np.isfinite([lower,upper]).all() or lower>upper:raise ValueError('Merit limits must be finite and ordered')
        return value-lower if value<lower else value-upper if value>upper else 0.
    error=value-op.get('target',0);relation=op.get('relation','equal')
    if relation not in ('equal','min','max'):raise ValueError('Invalid merit relation')
    return max(0.,error) if relation=='max' else min(0.,error) if relation=='min' else error


def worst_value(values,op):
    if not np.isfinite(values).all():
        raise ValueError('Nonfinite merit; invalid or fully clipped design')
    return float(max(values,key=lambda value:abs(operand_error(value,op))))


def search_backend(project, grid):
    """On private optimizer copies, avoid device setup and synchronization
    for small pupil bundles. Explicit backend choices always win."""
    if grid <= 49 and project.analysis.get('backend', 'auto') == 'auto':
        project.analysis['backend'] = 'cpu'


def merit(p,operands=None,cancel=None,n=None):
    from .evaluation import EvaluationContext
    reuse=any(op['type'] in ('wavefront','mtf') for op in operands or operands_for(p))
    manager=EvaluationContext(cancel) if reuse or os.environ.get('LENSSTUDIO_EVALUATION_BATCH')=='1' else nullcontext(None)
    with manager as context:
        return _merit(p,operands,cancel,n,context)


def evaluate_many(projects,operands=None,cancel=None,n=None,*,max_evaluations=None):
    """Ordered independent classical measurements with bounded actual accounting."""
    from .evaluation import EvaluationContext
    rows=[]
    with EvaluationContext(cancel) as context:
        for index,p in enumerate(projects):
            if cancel is not None and cancel.is_set():raise InterruptedError('Optimization cancelled')
            if max_evaluations is not None and index>=max_evaluations:break
            try:
                reuse=not isinstance(projects,(list,tuple)) or len(projects)!=1 or any(op['type'] in ('wavefront','mtf') for op in operands or operands_for(p))
                active=context if reuse or context.batch_conditions else None
                residual,report=_merit(p,operands,cancel,n,active)
                rows.append({'status':'measured','residual':residual,'report':report,'error':None,'physical_evaluations':1})
            except ValueError as error:
                rows.append({'status':'failed','residual':None,'report':None,'error':str(error),'physical_evaluations':1})
            # A batch is bounded even if the caller supplies an unbounded stream.
            if len(context.optics)>=8:context.close()
    return rows


def _merit(p,operands,cancel,n,context):
    from .imaging import mtf_curves
    ops=operands or operands_for(p);n=int(n or p.optimization.get('sample_grid',13));reports=[];residual=[]
    for op in ops:
        if not np.isfinite([op.get('target',0),op.get('weight',1),op.get('tolerance',1)]).all() or op.get('weight',1)<0 or op.get('tolerance',1)<=0:raise ValueError('Merit weights must be nonnegative and tolerances positive')
    zooms=p.optimization.get('zooms') or [c['position'] for c in p.configurations] or [p.zoom]
    distances=[np.inf if d=='infinity' else float(d) for d in p.optimization.get('distances',[])] or [np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']]
    default_zooms=list(zooms);default_distances=list(distances)
    zooms=sorted(set(zooms+[float(z) for op in ops for z in op.get('selector',{}).get('zooms',[])]))
    distances=list(dict.fromkeys(distances+[np.inf if d=='infinity' else float(d) for op in ops for d in op.get('selector',{}).get('distances',[])]))
    if any(np.isnan(d) or d<=0 for d in distances) or any(not 0<=z<=1 for z in zooms):raise ValueError('Invalid optimization conjugate or zoom')
    p.validate()
    import itertools
    default_controls={name:[value['value']] for name,value in p.motion.get('controls',{}).items()};control_ranges={name:list(values) for name,values in default_controls.items()}
    for op in ops:
        for name,values in op.get('selector',{}).get('controls',{}).items():
            if name not in control_ranges:raise ValueError('Unknown merit motion control: '+name)
            if not values or any(not np.isfinite(v) or not 0<=v<=1 for v in values):raise ValueError('Control factors must be in [0,1]')
            control_ranges[name]=sorted(set(control_ranges[name]+values))
    # Static prescriptions often have both Wide and Tele entries. Share only
    # the trace, retaining each selector, constraint check and residual.
    static = not (p.links or p.parameter_rules or p.motion.get('enabled') or
                  p.focusing.get('enabled') or any(c['groups'] for c in p.configurations))
    last_key = last_analysis = None
    mappings = any(op['type'] in ('distortion', 'magnification') for op in ops)
    for zoom,distance,control_values in itertools.product(zooms,distances,itertools.product(*control_ranges.values())):
        if cancel is not None and cancel.is_set():raise InterruptedError('Optimization cancelled')
        matching=[]
        for oi,op in enumerate(ops):
            selector=op.get('selector',{})
            if any(factor not in selector.get('controls',{}).get(name,default_controls[name]) for name,factor in zip(control_ranges,control_values)):continue
            if not any(np.isclose(zoom,z) for z in selector.get('zooms') or default_zooms):continue
            selected_distances=[np.inf if d=='infinity' else float(d) for d in selector.get('distances',[])]
            if not any(distance==d or np.isclose(distance,d) for d in selected_distances or default_distances):continue
            matching.append((oi,op))
        if not matching:continue
        q=p.clone();q.zoom=float(zoom)
        for name,factor in zip(control_ranges,control_values):q.motion['controls'][name]['value']=factor
        if q.constraints.get('enabled'):
            from .engineering import require_constraints
            require_constraints(q,[zoom],[distance],cancel)
        if not any(op['type'] in ('wavefront', 'mtf') for _, op in matching):
            search_backend(q, n)
        key = (distance, control_values)
        if static and key == last_key:
            a = last_analysis
        else:
            a = analyze(q,n,cancel,distance=distance,context=context,mappings=mappings,refine=False)
            last_key, last_analysis = key, a
        waves={};curves={}

        for oi,op in matching:
            selector=op.get('selector',{})
            kind=op['type'];rows=a['rows']
            if selector.get('wavelengths'):rows=[r for r in rows if any(np.isclose(r['wavelength_um'],w) for w in selector['wavelengths'])]
            if selector.get('fields'):rows=[r for r in rows if any(np.allclose([r['field_deg'],r['field_y_deg']],f) for f in selector['fields'])]
            if not rows:raise ValueError('Merit selector matches no field/wavelength condition')
            weights=np.array([r['field_weight']*r['wavelength_weight'] for r in rows],dtype=float)
            if weights.sum()<=0:raise ValueError('Merit selector needs a positive field and wavelength weight')
            weights/=weights.sum()
            if kind=='focal_length':value=a['efl_x_mm']
            elif kind=='squeeze':value=a['efl_y_mm']/a['efl_x_mm']
            elif kind=='magnification':
                if not np.isfinite(distance):raise ValueError('Finite-conjugate magnification requires a finite subject distance')
                component=op.get('axis','xx');component='xx' if component in ('tangential','sagittal') else component
                if component not in ('xx','xy','yx','yy'):raise ValueError('Magnification axis must be xx, xy, yx or yy')
                values=[]
                for row in rows:
                    mapping=a['image_mapping_per_wavelength'][row['wavelength_um']]
                    if mapping is None:raise ValueError('Magnification chief-ray mapping is unavailable')
                    values.append(-mapping['angular_mapping_mm_per_tan_angle']['xy'.index(component[0]),'xy'.index(component[1])]/distance)
                value=float(worst_value(values,op) if op.get('reduction')=='worst' else weights@values)
            elif kind in ('rms_spot','distortion','transmission'):
                key={'rms_spot':'rms_mm','distortion':'distortion_percent','transmission':'throughput_fraction'}[kind];values=np.array([r[key] for r in rows]);values=abs(values) if kind=='distortion' else values
                value=float(worst_value(values,op) if op.get('reduction')=='worst' else weights@values)
            elif kind in ('wavefront','mtf'):
                vals=[]
                for row in rows:
                    key=(row['field_deg'],row['field_y_deg'],row['wavelength_um'])
                    if key not in waves:waves[key]=wave_analysis(q,key[:2],key[2],n,max(33,q.analysis.get('wave_pixels',65)),cancel,distance=distance,context=context)
                    wave=waves[key]
                    if kind=='wavefront':
                        if not wave['sampling_sufficient']:raise ValueError('Wavefront operand sampling is insufficient')
                        vals.append(wave['rms_waves'])
                    else:
                        if key not in curves:curves[key]=mtf_curves(wave['psf'],wave['coordinates_mm'],key[:2])
                        curve=curves[key];frequency=op.get('frequency',30.)
                        if frequency>curve['frequency_cycles_mm'][-1] or not wave['sampling_sufficient']:raise ValueError('MTF operand sampling is insufficient')
                        vals.append(float(np.interp(frequency,curve['frequency_cycles_mm'],curve.get(op.get('axis','tangential')))))
                value=float(worst_value(vals,op) if op.get('reduction')=='worst' else weights@vals)
            elif kind=='total_length':value=q.image_plane()-q.positions(distance=distance)[0]
            elif kind=='sensor_distance':value=q.sensor_distance
            else:raise ValueError('Unsupported merit operand: '+kind)
            if not np.isfinite(value):raise ValueError('Nonfinite merit; invalid or fully clipped design')
            error=operand_error(value,op)
            scaled=error/op.get('tolerance',1.);residual.append(np.sqrt(op.get('weight',1))*scaled)
            reports.append({'backend':a['backend'],'operand':oi,'type':kind,'zoom':zoom,'distance_mm':distance,'controls':dict(zip(control_ranges,control_values)),'value':float(value),'target':op.get('target',0),'limits':op.get('limits'),'error':float(error),'residual':float(residual[-1]),'met':bool(abs(scaled)<=1),'weight':op.get('weight',1),'conditions':[{'field_xy_deg':[r['field_deg'],r['field_y_deg']],'wavelength_um':r['wavelength_um']} for r in rows]})
    for oi,op in enumerate(ops):
        indices=[i for i,r in enumerate(reports) if r['operand']==oi]
        if not indices:raise ValueError('Merit selector matches no zoom/distance condition')
        if op.get('reduction') not in (None,'mean','worst'):raise ValueError('Merit reduction must be mean or worst')
        if op.get('reduction'):
            selected=[reports[i] for i in indices];errors=np.array([r['error'] for r in selected])
            value=float(np.mean([r['value'] for r in selected])) if op['reduction']=='mean' else selected[int(np.argmax(abs(errors)))]['value'];error=operand_error(value,op);scaled=error/op.get('tolerance',1.)
            aggregate={**selected[0],'zoom':None,'distance_mm':None,'reduction':op['reduction'],'condition_results':selected,'value':value,'error':error,'residual':float(np.sqrt(op.get('weight',1))*scaled),'met':bool(abs(scaled)<=1)}
            reports=[r for r in reports if r['operand']!=oi]+[aggregate]
    reports.sort(key=lambda r:r['operand']);residual=[r['residual'] for r in reports]
    values=np.asarray(residual)
    if not np.isfinite(values).all():raise ValueError('Nonfinite merit; invalid or fully clipped design')
    return values,reports

def _cost(residual):
    with np.errstate(over='ignore'):
        cost = float(residual @ residual) / 2
    if not np.isfinite(cost):
        raise ValueError('Merit is too large to compare. Increase the goal tolerances.')
    return cost


def solve(project, variables, target, cancel=None, progress=None):
    """Budget search calls separately from the matched final measurements."""
    from .jitter_snapshot import capture_catalog
    began = time.perf_counter()
    if not variables:
        raise ValueError('Select at least one variable')
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Optimization cancelled')
    base = capture_catalog(project.clone())
    ops = operands_for(base, target)
    settings = base.optimization
    budget = int(settings.get('evaluation_budget', 100))
    starts = int(settings.get('multistart', 1))
    grid = int(settings.get('sample_grid', 13))
    if budget < 1 or starts < 1:
        raise ValueError('Budget and multistart must be positive')
    x0 = np.array([get_parameter(base, v) for v in variables], dtype=float)
    lo = np.array([v['lower'] for v in variables], dtype=float)
    hi = np.array([v['upper'] for v in variables], dtype=float)
    scales = np.array([v.get('scale', max(abs(x), 1e-4)) for x, v in zip(x0, variables)])
    if (not np.isfinite([x0, lo, hi]).all() or np.any(lo >= hi)
            or np.any(x0 < lo) or np.any(x0 > hi)):
        raise ValueError('Initial values must lie within nonempty finite bounds')
    if not np.isfinite(scales).all() or np.any(scales <= 0):
        raise ValueError('Variable scales must be positive and finite')
    # Check fixed and linked references before any optical work.
    for v, value in zip(variables, x0):
        put_parameter(base, v, value)
    initial, initial_report = merit(base, ops, cancel)
    initial_cost = best_cost = _cost(initial)
    best = x0.copy()
    best_report = initial_report
    rng = np.random.default_rng(int(settings.get('seed', 42)))
    history = []
    message = 'Evaluation budget exhausted'
    terminated = False
    rejected = 0

    class BudgetReached(Exception):
        pass

    def residual(x):
        nonlocal best, best_cost, best_report, rejected
        if cancel is not None and cancel.is_set():
            raise InterruptedError('Optimization cancelled')
        if len(history) >= limit:
            raise BudgetReached()
        if np.array_equal(x, x0):
            r, rows = initial.copy(), initial_report
            cost = initial_cost
        else:
            q = base.clone()
            for v, value in zip(variables, x):
                put_parameter(q, v, value)
            try:
                r, rows = merit(q, ops, cancel)
                cost = _cost(r)
            except ValueError:
                # A penalty guides the next step but is never a candidate,
                # even when a valid design has very large scaled residuals.
                rejected += 1
                r = np.full(len(initial), max(1e6, np.sqrt(best_cost) * 2))
                cost = None
        if cost is not None and cost < best_cost:
            best, best_cost, best_report = x.copy(), cost, rows
        history.append({'evaluation': len(history) + 1, 'cost': cost,
                        'best_cost': best_cost, 'start': start + 1})
        if progress:
            progress(len(history), best_cost)
        return r

    # Charge numerical derivatives to the same budget. A long first solve
    # cannot consume the later starts, and unused calls roll forward.
    for start in range(min(starts, budget)):
        if len(history) == budget:
            break
        share = (budget - len(history)) // (min(starts, budget) - start)
        # The first proposed step follows one residual and a full Jacobian.
        limit = min(budget, len(history) + max(len(x0) + 2, share))
        try:
            result = least_squares(residual, x0 if start == 0 else rng.uniform(lo, hi),
                                   bounds=(lo, hi), x_scale=scales, max_nfev=budget, diff_step=1e-5)
            terminated, message = bool(result.success), str(result.message)
        except BudgetReached:
            terminated, message = False, 'Evaluation budget exhausted'

    candidate = base.clone()
    for v, value in zip(variables, best):
        put_parameter(candidate, v, value)
    candidate.validate()
    # Check the same goals and selectors on both prescriptions. A lower
    # coarse-grid score alone does not justify accepting a clipped pupil.
    sampled = any(op['type'] in ('rms_spot', 'transmission', 'wavefront', 'mtf') for op in ops)
    check_grid = min(513, max(31, 2 * grid - 1)) if sampled else grid
    before, after = initial_report, best_report
    before_cost, after_cost = initial_cost, best_cost
    checks = 0
    if check_grid > grid:
        if progress and hasattr(progress, 'checking'):
            progress.checking(len(history), check_grid)
        def check(design):
            q = design.clone()
            q.analysis['backend'] = 'cpu'
            values, rows = merit(q, ops, cancel, n=check_grid)
            return _cost(values), rows

        before_cost, before = check(base)
        checks = 1
        if best_cost < initial_cost:
            after_cost, after = check(candidate)
            checks += 1
        else:
            after_cost, after = before_cost, before
    improved = after_cost < before_cost
    if not improved:
        candidate = base
        after_cost, after = before_cost, before
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Optimization cancelled')
    achieved = focal_lengths(candidate)
    candidate = type(candidate).from_dict(candidate.to_dict())
    return candidate, {
        'success': terminated, 'message': message, 'cost': after_cost, 'initial_cost': before_cost,
        'search_cost': best_cost, 'initial_search_cost': initial_cost, 'search_grid': grid,
        'check_grid': check_grid, 'check_evaluations': checks, 'improved': improved,
        'evaluations': len(history), 'rejected': rejected, 'elapsed_seconds': time.perf_counter() - began,
        'achieved_focal_mm': achieved, 'achieved_squeeze': achieved[1] / achieved[0],
        'target_met': all(r['met'] for r in after), 'targets': after, 'initial_targets': before,
        'parameters': [{'variable': dict(v), 'start': float(x), 'result': float(get_parameter(candidate, v))}
                       for v, x in zip(variables, x0)],
        'history': history, 'candidate_review_required': True,
    }
