"""Independent cell-mass and boundary probes of the experimental native warp."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.stats import chisquare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--require-unit-square', action='store_true')
    args = parser.parse_args()
    library = ctypes.CDLL(str(args.library.resolve()))
    function = library.warp_coordinates21
    ptr = ctypes.c_void_p
    function.argtypes = [ptr, ctypes.c_int, ctypes.c_int, ptr, ctypes.c_int, ptr]
    function.restype = None

    def transform(masses, coordinates):
        masses = np.asarray(masses, dtype=np.float64)
        coordinates = np.ascontiguousarray(coordinates, dtype=np.float64)
        probabilities = masses.ravel()
        cdf = np.cumsum(probabilities)
        cdf[-1] = 1.
        proposal = np.concatenate([cdf, probabilities])
        result = np.empty((len(coordinates), 3), dtype=np.float64)
        function(proposal.ctypes.data, probabilities.size, masses.shape[0],
                 coordinates.ctypes.data, len(coordinates), result.ctypes.data)
        return result

    # Exact binary row probabilities .25 and .75 avoid confusing decimal.3
    # with the different floating CDF endpoint. Expectations are hand-derived.
    actual = transform([[.125, .125], [.25, .5]], [[0., 0.], [.125, .25], [.625, 1/6], [.25, 0.]])
    expected = np.array([[0., 0., .5], [.25, .25, .5], [.75, .25, 1.], [.5, 0., 1.]])
    np.testing.assert_allclose(actual, expected, rtol=1e-14, atol=1e-14)
    rng = np.random.default_rng(314159)
    trials = 1_000_000
    rows = []
    for name, base in [
        ('uneven', np.array([[1., 2., 4., 8.], [0., 1., 1., 0.], [20., 0., 0., 0.]])),
        ('zero_row_and_column', np.array([[0., 0., 0., 0.], [0., 1., 0., 0.], [0., 0., 2., 0.]])),
        ('tiny_cells', np.array([[1e-300, 0., 1.], [0., 1e-200, 0.]])),
    ]:
        # Exactly the renderer's complete mixture; zeros in the learned input
        # cannot become zero-probability rows or columns in the sampling PDF.
        mass = .95*base/base.sum()+.05/base.size
        output = transform(mass, rng.random((trials, 2)))
        if not np.isfinite(output).all() or np.any(output[:, :2] < 0) or np.any(output[:, :2] >= 1):
            raise AssertionError('Ordinary samples left the unit square')
        cell = (output[:, 0]*mass.shape[0]).astype(int)*mass.shape[1] + (output[:, 1]*mass.shape[1]).astype(int)
        histogram = np.bincount(cell, minlength=mass.size)
        # An independent histogram tests the native transform's distribution.
        probability = mass.ravel()
        expected_counts = trials*probability
        expected_counts *= histogram.sum()/expected_counts.sum()
        test = chisquare(histogram, expected_counts)
        np.testing.assert_allclose(output[:, 2], probability[cell]*mass.size, rtol=0., atol=0.)
        if test.pvalue < .001:
            raise AssertionError(f'Cell frequencies reject the target PDF: {test.pvalue}')
        # Density integrates to one because each normalized cell has area1/N.
        normalization = float(np.sum(probability*mass.size/mass.size))
        edges = np.array([[u, v] for u in [0., *np.cumsum(mass.sum(axis=1))[:-1], np.nextafter(1., 0.)]
                          for v in [0., np.nextafter(1., 0.)]])
        boundary = transform(mass, edges)
        if args.require_unit_square and (not np.isfinite(boundary).all() or
                                        np.any(boundary[:, :2] < 0) or np.any(boundary[:, :2] >= 1)):
            raise AssertionError('A CDF endpoint escaped its half-open domain')
        rows.append({'case': name, 'chi_squared_p': float(test.pvalue), 'samples': trials,
                     'pdf_integral': normalization, 'min_mass': float(mass.min()),
                     'boundary_finite': bool(np.isfinite(boundary).all()),
                     'boundary_outside_closed_square': int(np.count_nonzero((boundary[:, :2] < 0) | (boundary[:, :2] > 1))),
                     'boundary_rounded_to_one': int(np.count_nonzero(boundary[:, :2] == 1))})
    general_grids = []
    for radial, angular in [(2,3),(3,4),(16,16),(22,3),(49,5),(128,8)]:
        weights = np.random.default_rng(214).random(radial*angular)
        weights = .95*weights/weights.sum()+.05/len(weights)
        cdf = weights.cumsum(); cdf[-1] = 1.
        points = []
        for row in range(radial):
            low = cdf[row*angular-1] if row else 0.
            high = cdf[(row+1)*angular-1]
            for u in [low, np.nextafter(high,low)]:
                for cell in range(row*angular,(row+1)*angular):
                    boundary = min((cdf[cell]-low)/(high-low),np.nextafter(1.,0.))
                    for v in [0., np.nextafter(1.,0.), max(0.,boundary)]: points.append((u,v))
        uv = np.array(points)
        output = transform(weights.reshape(radial,angular),uv)
        expected_row = np.minimum(np.searchsorted(cdf[angular-1::angular],uv[:,0],side='right'),radial-1)
        np.testing.assert_array_equal(np.floor(output[:,0]*radial).astype(int),expected_row)
        assert np.all((output[:,:2]>=0)&(output[:,:2]<1))
        cell = np.floor(output[:,0]*radial).astype(int)*angular+np.floor(output[:,1]*angular).astype(int)
        np.testing.assert_array_equal(output[:,2],weights[cell]*len(weights))
        general_grids.append({'radial':radial,'angular':angular,'endpoints':len(uv)})
    result = {'literal_cell_cases': 'pass', 'general_grid_endpoints': general_grids, 'empirical_and_pdf': rows,
              'library_sha256': hashlib.sha256(args.library.read_bytes()).hexdigest(),
              'source_sha256': hashlib.sha256(args.library.with_name('warp_cpu.cpp').read_bytes()).hexdigest(),
              'half_open_boundaries_required': args.require_unit_square,
              'scope': 'Host execution of exact candidate conditional block; full CPU renderer and GPU/OptiX integration remain separate gates'}
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
