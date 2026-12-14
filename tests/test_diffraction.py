import pytest
import numpy as np
from studio.optics import pupil,diffraction

def test_circular_pupil_mtf_matches_analytic_incoherent_otf():
    xy=pupil(61,1.);x=np.linspace(-16,16,129)
    psf=diffraction(xy,np.zeros(len(xy)),x,x,1.,2000.)
    mtf=abs(np.fft.fftshift(np.fft.fft2(np.fft.ifftshift(psf))));mtf/=mtf.max()
    freq=np.fft.fftshift(np.fft.fftfreq(len(x),x[1]-x[0]));cutoff=1.
    for target in [.2,.5,.8]:
        i=np.argmin(abs(freq-target));v=freq[i]/cutoff;expected=2/np.pi*(np.arccos(v)-v*np.sqrt(1-v*v))
        assert abs(mtf[64,i]-expected)<.02
def test_exact_distance_huygens_reproduces_airy_first_zero():
    import numpy as np
    from studio.optics import pupil,huygens_integrate
    xy=pupil(65,1.);positions=np.column_stack([xy,np.zeros(len(xy))]);center=np.array([0.,0.,100.]);directions=center-positions;directions/=np.linalg.norm(directions,axis=1)[:,None]
    first_zero=1.21966989*.00055*100/2
    coords=np.array([-first_zero,0.,first_zero]);psf=huygens_integrate(positions,directions,np.zeros(len(xy)),center,coords,.55,np.ones(len(xy)))
    assert psf[1,2]/psf[1,1]<.0001

@pytest.mark.gpu
def test_airy_encircled_energy_absolute_gate():
    from scipy.special import j0,j1
    from studio.optics import huygens_integrate
    from studio.render import GPU
    xy=pupil(81,1.);positions=np.column_stack([xy,np.zeros(len(xy))]);center=np.array([0.,0.,100.]);directions=center-positions;directions/=np.linalg.norm(directions,axis=1)[:,None]
    zero=1.21966989*.00055*100/2;coords=np.linspace(-8*zero,8*zero,257);gpu=GPU()
    psf=huygens_integrate(positions,directions,np.zeros(len(xy)),center,coords,.55,np.ones(len(xy)),gpu=gpu);gpu.close()
    x,y=np.meshgrid(coords,coords);fraction=psf[x*x+y*y<=zero*zero].sum()/psf.sum();u=3.83170597;expected=1-j0(u)**2-j1(u)**2
    assert abs(fraction-expected)<.02
