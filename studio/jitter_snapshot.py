"""Private read-only catalog shared only within a captured optimization run."""
import copy

class CapturedCatalog(dict):
    def __deepcopy__(self,memo):return self
    def with_editable(self,name):
        # Cheap dictionary copy; only a modified glass needs its own payload.
        # Linked index/dispersion inputs use the same copy-on-write path.
        result=CapturedCatalog(self)
        dict.__setitem__(result,name,copy.deepcopy(self[name]))
        return result
    def __setitem__(self,*args):raise TypeError('Captured optimization catalog is immutable')
    def __delitem__(self,*args):raise TypeError('Captured optimization catalog is immutable')
    def update(self,*args,**kwargs):raise TypeError('Captured optimization catalog is immutable')
    def clear(self):raise TypeError('Captured optimization catalog is immutable')
    def pop(self,*args):raise TypeError('Captured optimization catalog is immutable')
    def popitem(self):raise TypeError('Captured optimization catalog is immutable')
    def setdefault(self,*args):raise TypeError('Captured optimization catalog is immutable')

def capture_catalog(project):
    # The request is already a private JSON snapshot. Catalog choices change
    # surface references; index/dispersion inputs copy their glass before edits.
    # No captured Material is exposed on application: results serialize to JSON.
    if not isinstance(project.materials,CapturedCatalog):project.materials=CapturedCatalog(copy.deepcopy(project.materials))
    return project
