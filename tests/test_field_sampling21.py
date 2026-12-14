"""Exact field-CDF lookup without per-field Python loops or shifted floats."""
import numpy as np
import pytest

from studio import pupil_sampling as sampling


@pytest.mark.parametrize('columns', [1,3,16,22,128,1024])
def test_field_cdf_search_matches_independent_searchsorted_at_every_boundary(columns):
    rng=np.random.default_rng(435)
    mass=rng.random((117,columns))+.01
    mass/=mass.sum(axis=1,keepdims=True)
    cdf=np.cumsum(mass,axis=1);cdf[:,-1]=1.
    fields=np.repeat(np.arange(117),columns*4)
    values=np.column_stack([np.zeros((117,columns)),np.nextafter(cdf,0.),cdf,
                            np.ones((117,columns))*np.nextafter(1.,0.)]).ravel()
    actual=sampling._field_cdf_search(cdf,fields,values)
    expected=np.array([min(np.searchsorted(cdf[f],v,side='right'),columns-1)
                       for f,v in zip(fields,values)])
    np.testing.assert_array_equal(actual,expected)


def test_field_cdf_search_keeps_fp64_distinctions_that_float_field_offsets_lose():
    cdf=np.tile([.25,.5,.75,1.],(117,1))
    fields=np.array([116,116,116,116])
    values=np.array([np.nextafter(.5,0.),.5,np.nextafter(.5,1.),np.nextafter(1.,0.)])
    assert values[0]+116 == values[1]+116
    np.testing.assert_array_equal(sampling._field_cdf_search(cdf,fields,values),[1,2,2,3])


@pytest.mark.parametrize('sample', [0,3,24,95,96,384,1025])
def test_field_sample_directions_and_pdf_match_scalar_field_inversion(sample):
    from studio.model import example
    from studio.optics import packed
    p=example(); surfaces=packed(p,p.wavelengths[0]);domain=sampling.domain(surfaces)
    origins=sampling.sensor_origins(p,47,31)
    probabilities=np.random.default_rng(127).random((117,48))
    distribution=sampling.ImportanceDistribution(probabilities,3,(p.sensor_width,p.sensor_height))
    u,v=sampling.random_coordinates(len(origins),sample)
    x=np.clip(np.floor((.5-origins[:,0]/p.sensor_width)*12+.5).astype(int),0,12)
    y=np.clip(np.floor((origins[:,1]/p.sensor_height+.5)*8+.5).astype(int),0,8)
    fields=y*13+x
    mass=.95*distribution.probabilities+.05/48
    cdf=mass.cumsum(axis=1);cdf[:,-1]=1.
    bins=np.array([min(np.searchsorted(cdf[f],value,side='right'),47)
                   for f,value in zip(fields,u)])
    low=np.array([cdf[f,b-1] if b else 0. for f,b in zip(fields,bins)])
    expected_u=(bins//16+(u-low)/mass[fields,bins])/3
    expected_v=(bins%16+v)/16
    directions,pdf=domain.sample(origins,expected_u,expected_v)
    expected_pdf=(mass[fields,bins]*48)/domain.geometry(origins)[-1]
    actual=sampling.ConeDomain.sample(domain,origins,u,v,distribution)
    np.testing.assert_array_equal(actual[0],directions)
    np.testing.assert_array_equal(actual[1],expected_pdf)
