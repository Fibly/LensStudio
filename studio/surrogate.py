"""Small local Gaussian-process proposal model; never an optical acceptance test."""
import numpy as np
from scipy.linalg import cho_factor,cho_solve,solve_triangular

class Surrogate:
    def __init__(self):self.x=[];self.y=[];self.factor=None;self.scale=1.;self.validation_error=None
    @staticmethod
    def kernel(a,b):
        distance=np.maximum(0,(a*a).sum(1)[:,None]+(b*b).sum(1)[None,:]-2*a@b.T)
        return np.exp(-distance/(2*max(1,a.shape[1])*.15**2))
    def add(self,x,y):
        if not np.isfinite(x).all() or not np.isfinite(y):return
        self.x.append(np.asarray(x));self.y.append(float(y));self.x=self.x[-192:];self.y=self.y[-192:]
    def fit(self):
        if len(self.x)<20:return False
        x=np.array(self.x);y=np.array(self.y);self.mean=float(y.mean());self.scale=max(float(y.std()),1e-6)
        # Hold out every fifth evaluation before allowing proposal ranking.
        mask=np.arange(len(x))%5!=0;train=x[mask];values=(y[mask]-self.mean)/self.scale
        try:
            f=cho_factor(self.kernel(train,train)+np.eye(len(train))*1e-5);pred=self.kernel(x[~mask],train)@cho_solve(f,values)
            self.validation_error=float(np.sqrt(np.mean((pred-(y[~mask]-self.mean)/self.scale)**2)))
            if self.validation_error>1.5:return False
            self.training=x;self.factor=cho_factor(self.kernel(x,x)+np.eye(len(x))*1e-5);self.alpha=cho_solve(self.factor,(y-self.mean)/self.scale);return True
        except np.linalg.LinAlgError:return False
    def predict(self,x):
        x=np.asarray(x);k=self.kernel(x,self.training);mean=k@self.alpha
        # k K^-1 k^T is ||L^-1 k^T||^2 (or ||U^-T k^T||^2).
        # One triangular solve gives the same posterior variance without the
        # second solve or a full candidate-by-training temporary product.
        factor,lower=self.factor;projected=solve_triangular(factor,k.T,lower=lower,trans=0 if lower else 1)
        variance=np.maximum(0,1-np.sum(projected*projected,axis=0))
        return mean*self.scale+self.mean,np.sqrt(variance)*self.scale
    def acquisition(self,x):
        mean,spread=self.predict(x);return mean-.4*spread
