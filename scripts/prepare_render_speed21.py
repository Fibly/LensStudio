"""Prepare an isolated, bit-preserving Reference accumulation fusion experiment.

This writes candidate C++ source, not production files. Build it with the existing
CUDA toolchain, native/ include directory, and native/scene.cu. The paired image
sampler and physical transport are unchanged.
"""
import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(output):
    output.mkdir(parents=True, exist_ok=True)
    source = (ROOT / 'native/gpu.cu').read_text(encoding='utf-8')
    start = source.index('__global__ void render_kernel(')
    stop = source.index('\n// Per-owner reusable buffers.', start)
    kernel = source[start:stop]
    signature, body = kernel.split('{\n', 1)
    parameters = signature.removeprefix('__global__ void render_kernel(').removesuffix(')')
    arguments = ('s,count,frame,width,height,sensorz,sw,sh,distance,scene,sample,chart,cw,ch,'
                 'chartwidth,stop,barrel,barrel_count,begin,end,direct,angular,generated,proposal,'
                 'bins,radial,bound,grid,fields,models,layers,flags,wavelength,events,capacity,cones')
    first = (' int idx=begin+blockIdx.x*blockDim.x+threadIdx.x;'
             'if(idx>=(end<0?width*height:end))return;int x=idx%width,y=idx/width;')
    if body.count(first) != 1:
        raise RuntimeError('The preserved render-kernel layout changed; inspect before preparing')
    body = body.replace(first, ' int x=idx%width,y=idx/width;', 1)
    body = body.replace('out[idx*3+2]', 'out[2]').replace('out[idx*3+1]', 'out[1]').replace('out[idx*3]', 'out[0]')
    helper = '__device__ __forceinline__ void reference_pixel(int idx,' + parameters + '){\n' + body
    wrapper = '''
template<bool Resident=false>
__global__ void render_kernel(PARAMETERS,float*accum=nullptr,unsigned long long*diagnostics=nullptr,double red=0,double green=0,double blue=0){
 // Every lane reaches the reduction, including clipped and partial-block rays.
 __shared__ unsigned long long counts[13];
 if constexpr(Resident){if(threadIdx.x<13)counts[threadIdx.x]=0;__syncthreads();}
 int idx=begin+blockIdx.x*blockDim.x+threadIdx.x;
 if(idx<(end<0?width*height:end)){
  float frame[3];reference_pixel(idx,ARGUMENTS);
  if constexpr(Resident){
   int status=frame[0]<0?(int)-frame[0]:0;if(status<0||status>12)status=3;
   atomicAdd(counts+status,1ull);
   if(!status){
    // Preserve the original stored float sample and its separate rounding before
    // the float accumulation; no multiply-add contraction across that boundary.
    accum[3*idx]=__fadd_rn(accum[3*idx],__double2float_rn((double)frame[0]*red));
    accum[3*idx+1]=__fadd_rn(accum[3*idx+1],__double2float_rn((double)frame[1]*green));
    accum[3*idx+2]=__fadd_rn(accum[3*idx+2],__double2float_rn((double)frame[2]*blue));
   }
  }else{out[3*idx]=frame[0];out[3*idx+1]=frame[1];out[3*idx+2]=frame[2];}
 }
 if constexpr(Resident){__syncthreads();if(threadIdx.x<13&&counts[threadIdx.x])atomicAdd(diagnostics+threadIdx.x,counts[threadIdx.x]);}
}
'''.replace('PARAMETERS', parameters).replace('ARGUMENTS', arguments)
    candidate = source[:start] + helper + wrapper + source[stop:]
    # Pass the resident output directly to the sampled helper. The public ABI is
    # unchanged; ordinary sampled-tile calls retain the separate frame result.
    old = 'extern "C" __declspec(dllexport) int render_sampled_tile_context_gpu('
    pos = candidate.index(old)
    end = candidate.index('\n__global__ void accumulate_image_kernel(', pos)
    sampled = candidate[pos:end].replace(old, 'static int render_sampled_tile(')
    tail = 'double chartwidth,int begin,int end){'
    sampled = sampled.replace(tail, 'double chartwidth,int begin,int end,const double*color=nullptr){', 1)
    launch_start = sampled.index(' render_kernel<<<')
    launch_end = sampled.index('\n REQUIRE(cudaGetLastError());', launch_start)
    ordinary = sampled[launch_start:launch_end]
    fused = ordinary.replace('render_kernel<<<', 'render_kernel<true><<<')
    fused = fused.removesuffix(');') + ',c->image_accum,c->image_status,color[0],color[1],color[2]);'
    sampled = sampled[:launch_start] + ' if(color){' + fused + '}else{' + ordinary + '}' + sampled[launch_end:]
    export = '''
extern "C" __declspec(dllexport) int render_sampled_tile_context_gpu(void*ptr,const double*s,int count,const double*proposal,int bins,int radial,int fields,double bound,float*out,int width,int height,double sensorz,double sw,double sh,double distance,int scene,unsigned sample,double chartwidth,int begin,int end){
 return render_sampled_tile(ptr,s,count,proposal,bins,radial,fields,bound,out,width,height,sensorz,sw,sh,distance,scene,sample,chartwidth,begin,end);
}
'''
    candidate = candidate[:pos] + sampled + export + candidate[end:]
    old_call = ('int code=render_sampled_tile_context_gpu(ptr,s,count,proposal,bins,radial,fields,bound,nullptr,width,height,sensorz,sw,sh,distance,scene,sample,chartwidth,begin,end);if(code)return code;\n'
                ' accumulate_image_kernel<<<(end-begin+127)/128,128,0,c->stream>>>(c->f,c->image_accum,c->image_status,begin,end,color[0],color[1],color[2]);REQUIRE(cudaGetLastError());REQUIRE(cudaStreamSynchronize(c->stream));return 0;')
    if candidate.count(old_call) != 1:
        raise RuntimeError('The resident entry point changed; inspect before preparing')
    new_call = ('int code=render_sampled_tile(ptr,s,count,proposal,bins,radial,fields,bound,nullptr,width,height,sensorz,sw,sh,distance,scene,sample,chartwidth,begin,end,color);if(code)return code;\n'
                ' REQUIRE(cudaStreamSynchronize(c->stream));return 0;')
    candidate = candidate.replace(old_call, new_call)
    target = output / 'gpu_fused.cu'
    target.write_text(candidate, encoding='utf-8', newline='\n')
    (output / 'gpu_baseline.cu').write_text(source, encoding='utf-8', newline='\n')
    manifest = {'production_unchanged': True, 'source_sha256': {}, 'candidate_sha256': digest(target)}
    for name in ['native/gpu.cu', 'native/scene.cu', 'native/image_sampling.h', 'native/optics.h',
                 'native/intersections.h', 'studio/render.py', 'studio/pupil_sampling.py',
                 'studio/lens_gpu.dll', 'studio/lens_scene.dll', 'studio/query.ptx']:
        manifest['source_sha256'][name] = digest(ROOT / name)
    (output / 'identities.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'source': str(target), 'identity': manifest['candidate_sha256']}))


def prepare_warp(output, clamp_endpoints=False):
    output.mkdir(parents=True, exist_ok=True)
    source = (ROOT / 'native/gpu.cu').read_text(encoding='utf-8')
    header = (ROOT / 'native/image_sampling.h').read_text(encoding='utf-8')
    header = header.replace('int fields=1){', 'int fields=1,int warp=0,unsigned seed=0){')
    header = header.replace('sample_hash((unsigned)index)', 'sample_hash((unsigned)index^seed)')
    start = header.index(' if(bins>0){')
    end = header.index('\n double cosine=', start)
    original = header[start:end]
    field_end = original.index('int lo=0,hi=bins;')
    fields = original[:field_end]
    flat = original[field_end:].removesuffix('\n }')
    conditional = '''
  int angular=bins/radial,lo=0,hi=radial;
  while(lo<hi){int mid=(lo+hi)/2;if(u<proposal[(mid+1)*angular-1])hi=mid;else lo=mid+1;}
  int row=min(lo,radial-1),first=row*angular;
  double lower=first?proposal[first-1]:0.,row_mass=proposal[first+angular-1]-lower;
  double target=lower+v*row_mass;lo=first;hi=first+angular;
  while(lo<hi){int mid=(lo+hi)/2;if(target<proposal[mid])hi=mid;else lo=mid+1;}
  int bin=min(lo,first+angular-1);double mass=proposal[bins+bin],low=bin?proposal[bin-1]:0.;
  u=(row+(u-lower)/row_mass)/radial;v=(bin-first+(target-low)/mass)/angular;density=mass*bins;
'''
    if clamp_endpoints:
        conditional += '''
  // Roundoff at a CDF boundary must remain in the selected half-open cell.
  u=fmax((double)row/radial,u);if(u>=(row+1.)/radial)u=nextafter((row+1.)/radial,0.);
  v=fmax((double)(bin-first)/angular,v);if(v>=(bin-first+1.)/angular)v=nextafter((bin-first+1.)/angular,0.);
  if(radial&(radial-1)){if(floor(u*radial)>row)u=nextafter(u,0.);if(floor(u*radial)<row)u=nextafter(u,1.);}
  if(angular&(angular-1)){if(floor(v*angular)>bin-first)v=nextafter(v,0.);if(floor(v*angular)<bin-first)v=nextafter(v,1.);}
'''
    header = header[:start] + fields + 'if(warp){' + conditional + '}else{' + flat + '}\n }' + header[end:]
    host = '''#include <algorithm>
#include <cmath>
using std::min;
extern "C" __declspec(dllexport) void warp_coordinates21(const double*proposal,int bins,int radial,const double*uv,int count,double*out){
 for(int i=0;i<count;i++){double u=uv[2*i],v=uv[2*i+1],density=1.;
TRANSFORM
 out[3*i]=u;out[3*i+1]=v;out[3*i+2]=density;
 }
}
'''.replace('TRANSFORM', conditional)
    (output / 'warp_cpu.cpp').write_text(host, encoding='utf-8', newline='\n')
    header = header.replace('index,sw,sh,sample,proposal,bins,radial,fields);',
                            'index,sw,sh,sample,proposal,bins,radial,fields,warp,seed);')
    source = source.replace('#include "image_sampling.h"', '#include "image_sampling_conditional.h"')
    source = source.replace('const double*cones=nullptr){', 'const double*cones=nullptr,int warp=0,unsigned seed=0){', 1)
    source = source.replace('sample,proposal,bins,radial,fields):image_sample',
                            'sample,proposal,bins,radial,fields,warp,seed):image_sample', 1)
    source = source.replace('bound,sample,proposal,bins,radial,fields);',
                            'bound,sample,proposal,bins,radial,fields,warp,seed);', 1)
    source = source.replace('double*cones=nullptr;size_t cones_capacity=0;',
                            'int reference_warp=0;unsigned reference_seed=0;double*cones=nullptr;size_t cones_capacity=0;', 1)
    source = source.replace('c->events,capacity,cones);', 'c->events,capacity,cones,c->reference_warp,c->reference_seed);', 1)
    # A research-only context setter. No global state or production ABI changes.
    source += '''
extern "C" __declspec(dllexport) int reference_warp_experiment_gpu(void*ptr,int warp,unsigned seed){
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c||warp<0||warp>1)return (int)cudaErrorInvalidValue;
 c->reference_warp=warp;c->reference_seed=seed;return 0;
}
'''
    target = output / 'gpu_conditional.cu'
    target.write_text(source, encoding='utf-8', newline='\n')
    header_target = output / 'image_sampling_conditional.h'
    header_target.write_text(header, encoding='utf-8', newline='\n')
    manifest = {'production_unchanged': True, 'technique': 'marginal/conditional inverse CDF',
                'clamp_endpoints': clamp_endpoints,
                'source_sha256': {name: digest(ROOT / name) for name in
                                  ['native/gpu.cu', 'native/image_sampling.h', 'studio/lens_gpu.dll', 'studio/render.py']},
                'candidate_sha256': digest(target), 'header_sha256': digest(header_target)}
    (output / 'identities.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'source': str(target), 'identity': manifest['candidate_sha256']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--technique', choices=['fusion', 'conditional'], default='fusion')
    parser.add_argument('--clamp-endpoints', action='store_true')
    args = parser.parse_args()
    if args.technique == 'fusion':
        prepare(args.output.resolve())
    else:
        prepare_warp(args.output.resolve(), args.clamp_endpoints)
