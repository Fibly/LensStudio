#include <optix.h>
#include <cuda_runtime.h>
#include "optics.h"
#include "image_sampling.h"
#include "scene_params.h"
#include "flare_transport.h"
using Params=SceneParams;
extern "C" { __constant__ Params params; }
static __forceinline__ __device__ void shade_subject(V point,V d,double*rgb){
  const double*settings=params.settings;double ca=cos(settings[4]),sa=sin(settings[4]),scale=settings[3];
  V p=point-V{settings[0],settings[1],settings[2]};
  V origin={(p.x*ca-p.z*sa)/scale,p.y/scale,(p.x*sa+p.z*ca)/scale},direction={d.x*ca-d.z*sa,d.y,d.x*sa+d.z*ca};
  unsigned face=0xffffffff,tbits=0,ubits=0,vbits=0;
  optixTrace(params.handle,make_float3(origin.x,origin.y,origin.z),make_float3(direction.x,direction.y,direction.z),1e-4f,1e20f,0.f,255,OPTIX_RAY_FLAG_DISABLE_ANYHIT,0,1,0,face,tbits,ubits,vbits);
  double color[3]={.16*settings[5],.23*settings[5],.36*settings[5]};
  if(face!=0xffffffff){
   double u=__uint_as_float(ubits),v=__uint_as_float(vbits);const double*c=params.colors+face*3;
   for(int j=0;j<3;j++)color[j]=c[j];int texture=params.texture_ids[face];
   if(texture>=0){const int*meta=params.texture_meta+3*texture;const double*uv=params.uv+face*6;
    double x=uv[0]*(1-u-v)+uv[2]*u+uv[4]*v,y=uv[1]*(1-u-v)+uv[3]*u+uv[5]*v;
    x=x-floor(x);y=1-y;y=y-floor(y);int tx=(int)(x*(meta[1]-1)),ty=(int)(y*(meta[2]-1));
    for(int j=0;j<3;j++){double q=params.textures[meta[0]+(ty*meta[1]+tx)*3+j];color[j]*=q<=.04045?q/12.92:pow((q+.055)/1.055,2.4);}
   }
   const double*vertices=params.vertices+face*9;V e1={vertices[3]-vertices[0],vertices[4]-vertices[1],vertices[5]-vertices[2]},e2={vertices[6]-vertices[0],vertices[7]-vertices[1],vertices[8]-vertices[2]};
   V normal=unit({e1.y*e2.z-e1.z*e2.y,e1.z*e2.x-e1.x*e2.z,e1.x*e2.y-e1.y*e2.x});
   V light=unit({settings[7]*ca-settings[9]*sa,settings[8],settings[7]*sa+settings[9]*ca});V hit=origin+direction*(double)__uint_as_float(tbits)+light*.001;
   unsigned shadow=0xffffffff,a=0,b=0,c0=0;optixTrace(params.handle,make_float3(hit.x,hit.y,hit.z),make_float3(light.x,light.y,light.z),1e-4f,1e20f,0.f,255,OPTIX_RAY_FLAG_DISABLE_ANYHIT|OPTIX_RAY_FLAG_TERMINATE_ON_FIRST_HIT,0,1,0,shadow,a,b,c0);
   double illumination=settings[5]+settings[6]*fmax(0.,dot(normal,light))*(shadow==0xffffffff);
   for(int j=0;j<3;j++)color[j]*=illumination;
  }
  for(int j=0;j<3;j++)rgb[j]=color[j];
}
extern "C" __global__ void __raygen__query(){
 if(params.render==4){
  unsigned i=optixGetLaunchIndex().x;
  const double*o=params.origins+3*i,*d=params.directions+3*i;
  shade_subject({o[0],o[1],o[2]},{d[0],d[1],d[2]},params.results+4*i);
  return;
 }
 if(params.render==2||params.render==3){int index=optixGetLaunchIndex().x;int ray=index%params.flare_rays;
   flare_transport(params.surfaces,params.surface_count,{params.origins[3*ray],params.origins[3*ray+1],params.origins[3*ray+2]},
     {params.flare_direction[0],params.flare_direction[1],params.flare_direction[2]},params.flare_plane,
     params.flare_paths+9*(params.render==3?index:index/params.flare_rays),params.barrel,params.barrel_count,params.physical_models,
     params.physical_layers,params.physical_flags,params.physical_wavelength,params.flare_results+11*index,
     params.physical_flags&&params.flare_event_capacity?params.flare_events+(size_t)index*params.flare_event_capacity*14:nullptr,params.flare_event_capacity);return;}
 if(params.render){
  unsigned idx=params.begin+optixGetLaunchIndex().x;const double*s=params.surfaces;
  ImageSample sample=image_sample(idx,params.width,params.height,params.sw,params.sh,params.sensorz,vertex(s+(params.surface_count-1)*SURFACE_STRIDE),params.bound,params.sample,params.proposal,params.bins,params.radial,params.proposal_fields);
  double ray[9],diagnostic[2];raytrace_path(s,params.surface_count,sample.origin,unit(sample.direction),NAN,nullptr,0,true,ray,nullptr,diagnostic,true,params.barrel,params.barrel_count);
  float*out=params.image+3*idx;if(!ray[8]){out[0]=out[1]=out[2]=-(float)diagnostic[0];return;}
  double color[3];
  shade_subject({ray[0],ray[1],ray[2]},{ray[3],ray[4],ray[5]},color);
  double weight=ray[7]*sample.weight*pow(s[(params.surface_count-1)*SURFACE_STRIDE+11]/s[10],2);
  for(int j=0;j<3;j++)out[j]=(float)(color[j]*weight);return;
 }
 unsigned i=optixGetLaunchIndex().x;const double*o=params.origins+3*i,*d=params.directions+3*i;
 unsigned p0=0xffffffff,p1=0,p2=0,p3=0;
 optixTrace(params.handle,make_float3(o[0],o[1],o[2]),make_float3(d[0],d[1],d[2]),1e-4f,1e20f,0.f,255,OPTIX_RAY_FLAG_DISABLE_ANYHIT,0,1,0,p0,p1,p2,p3);
 double*r=params.results+4*i;r[0]=(p0==0xffffffff)?-1:(double)p0;r[1]=__uint_as_float(p1);r[2]=__uint_as_float(p2);r[3]=__uint_as_float(p3);
}
extern "C" __global__ void __miss__query(){}
extern "C" __global__ void __closesthit__query(){
 float2 b=optixGetTriangleBarycentrics();optixSetPayload_0(optixGetPrimitiveIndex());optixSetPayload_1(__float_as_uint(optixGetRayTmax()));optixSetPayload_2(__float_as_uint(b.x));optixSetPayload_3(__float_as_uint(b.y));
}
