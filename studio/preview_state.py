"""Document-owned preview transitions; there is no second Fast-mode flag."""

FAST = 'Fast preview'
REFERENCE = 'Physical reference'
FLARE = 'Flare bench'


def transition(project, *, scene=None, fast=None, toggle_flare=False, flare=None):
    """Content (an image scene or flare) and quality (Fast or Reference) are
    independent: switching one never changes the other."""
    q = project.clone()
    p = q.preview
    if toggle_flare:
        flare = p['scene'] != FLARE
    if flare is True and p['scene'] != FLARE:
        p['image_scene'] = p['scene']
        p['scene'] = FLARE
    elif flare is False and p['scene'] == FLARE:
        p['scene'] = p.get('image_scene', 'Focus chart')
    if scene is not None:
        if scene == FLARE:
            if p['scene'] != FLARE:
                p['image_scene'] = p['scene']
                p['scene'] = FLARE
        elif p['scene'] == FLARE:
            # Choosing an image scene while in Flare sets the scene shown on return.
            p['image_scene'] = scene
        else:
            p['scene'] = scene
    if fast is not None:
        p['mode'] = FAST if fast else REFERENCE
    if p.get('scene_path') and p['scene'] != FLARE:
        p['mode'] = REFERENCE
    return q


def image_scene(project):
    """The image scene shown outside Flare."""
    p = project.preview
    return p.get('image_scene', 'Focus chart') if p['scene'] == FLARE else p['scene']


def is_fast(project):
    return project.preview['scene'] != FLARE and project.preview.get('mode', FAST) == FAST and not project.preview.get('scene_path')


def zoom_available(project):
    """Inspect active structural dependencies, rather than configuration names."""
    groups = {s.group for s in project.surfaces if s.group}
    if any(len({c.get('groups', {}).get(g, 0.) for c in project.configurations}) > 1 for g in groups):
        return True
    if project.focusing.get('enabled'):
        samples = project.focusing.get('samples', [])
        for group in project.focusing.get('groups', []):
            rows = [(s.get('zoom', 0.), s['distance_mm'], s['offsets'].get(group['name'], 0.)) for s in samples]
            if any(a[0] != b[0] and a[1] == b[1] and a[2] != b[2] for a in rows for b in rows):
                return True
    # Evaluate the dependency graph at several zoom positions. This excludes
    # unused controls and constant expressions while retaining indirect pickups.
    from .parameters import evaluate_links
    from .geometry import frames
    def signature(q):
        return tuple(tuple(o) + tuple(r.ravel()) for r,o in frames(q)),tuple(
            (s.radius,s.aperture,s.conic,tuple(s.coefficients),s.angle) for s in q.surfaces),q.image_plane()
    before=None
    for value in (0.,.25,.5,.75,1.):
        q=project.clone();q.zoom=value;evaluate_links(q);state=signature(q)
        if before is not None and state!=before:return True
        before=state
    return False
