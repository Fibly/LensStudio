#pragma once
#include "flare_state.h"
// Preserve the CPU cone, pilots and quadrature. Only execution/transfer
// placement changes; proposal support and the 5% uniform mixture are unchanged.
// Unweighted bands may be calibrated together: blockIdx.y selects the band's
// surfaces, cone grid, buffers and statistics; per-thread work is unchanged.
#define CALIBRATION_BAND(stride) (size_t)blockIdx.y*(stride)
// Physical models of several bands are band-major, model_stride apart, with
// each band's wavelength in band_wavelengths.
#define CALIBRATION_MODELS if(band_wavelengths){wavelength=band_wavelengths[blockIdx.y];if(models)models+=CALIBRATION_BAND(model_stride);}
__device__ inline V calibration_direction(const double*g,double u,double v){
 double cosine=1-u*(1-g[12]),sine=sqrt(fmax(0.,1-cosine*cosine)),a=6.2831853071795864769*v;
 return V{g[3],g[4],g[5]}*cosine+(V{g[6],g[7],g[8]}*cos(a)+V{g[9],g[10],g[11]}*sin(a))*sine;
}
template<bool Weighted>__device__ inline void calibration_trace(const double*s,int count,const double*g,V d,const double*barrel,int bcount,const double*models,int layers,int flags,double wavelength,double*out,unsigned long long*statistics){
 flare_stream<Weighted>(s,count,{g[0],g[1],g[2]},d,NAN,nullptr,barrel,bcount,models,layers,flags,wavelength,out,true);
 int status=(int)out[9];if(status!=0&&status!=1&&status!=2&&status!=7&&status!=11)atomicAdd(statistics,1ull);if(status==11)atomicAdd(statistics+1,1ull);
}
__device__ inline double calibration_node(int n){const double nodes[10]={0.,.0001,.001,.01,.04,.10,.22,.40,.65,1.-1e-12};return nodes[n];}
template<bool Weighted>__global__ void calibration_pilots(const double*s,int count,const double*geometry,const double*barrel,int bcount,const double*models,int layers,int flags,double wavelength,int*valid,unsigned long long*statistics,const double*band_wavelengths=nullptr,size_t model_stride=0){
 s+=CALIBRATION_BAND(count*SURFACE_STRIDE);geometry+=CALIBRATION_BAND(117*14);valid+=CALIBRATION_BAND(117*120);statistics+=CALIBRATION_BAND(2);CALIBRATION_MODELS;
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=117*120)return;int field=i/120,node=i/12%10,angle=i%12;const double*g=geometry+14*field;V d=calibration_direction(g,calibration_node(node),angle/12.);double ray[11];
 calibration_trace<Weighted>(s,count,g,d,barrel,bcount,models,layers,flags,wavelength,ray,statistics);valid[i]=ray[8]>0&&d.z<0;
}
__global__ void calibration_intervals(const int*valid,double*state){
 valid+=CALIBRATION_BAND(117*120);state+=CALIBRATION_BAND(117*12*3);
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=117*12)return;int field=i/12,angle=i%12,last=-1;for(int n=0;n<10;n++)if(valid[field*120+n*12+angle])last=n;
 state[3*i]=calibration_node(max(last,0));state[3*i+1]=calibration_node(min(last+1,9));state[3*i+2]=last>=0?1:0;
}
template<bool Weighted>__global__ void calibration_refine(const double*s,int count,const double*geometry,const double*barrel,int bcount,const double*models,int layers,int flags,double wavelength,double*state,unsigned long long*statistics,const double*band_wavelengths=nullptr,size_t model_stride=0){
 s+=CALIBRATION_BAND(count*SURFACE_STRIDE);geometry+=CALIBRATION_BAND(117*14);state+=CALIBRATION_BAND(117*12*3);statistics+=CALIBRATION_BAND(2);CALIBRATION_MODELS;
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=117*12)return;double*interval=state+3*i,mid=(interval[0]+interval[1])*.5;const double*g=geometry+14*(i/12);V d=calibration_direction(g,mid,(i%12)/12.);double ray[11];
 calibration_trace<Weighted>(s,count,g,d,barrel,bcount,models,layers,flags,wavelength,ray,statistics);if(ray[8]>0&&d.z<0&&interval[2])interval[0]=mid;else interval[1]=mid;
}
__global__ void calibration_edges(const double*state,double*edges){state+=CALIBRATION_BAND(117*12*3);edges+=CALIBRATION_BAND(117*12);int i=blockIdx.x*blockDim.x+threadIdx.x;if(i<117*12)edges[i]=state[3*i+2]?(state[3*i]+state[3*i+1])*.5:0;}
template<bool Weighted>__global__ void calibration_quadrature(const double*s,int count,const double*geometry,const double*edges,const double*barrel,int bcount,const double*models,int layers,int flags,double wavelength,double*out,unsigned long long*statistics,const double*band_wavelengths=nullptr,size_t model_stride=0){
 s+=CALIBRATION_BAND(count*SURFACE_STRIDE);geometry+=CALIBRATION_BAND(117*14);edges+=CALIBRATION_BAND(117*12);out+=CALIBRATION_BAND(117*13*15);statistics+=CALIBRATION_BAND(2);CALIBRATION_MODELS;
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=117*13)return;int field=i/13,angle=i%13;const double*g=geometry+14*field;V d=calibration_direction(g,angle?edges[field*12+angle-1]*(2./3):0,angle?(angle-1)/12.:0);double*row=out+15*i;
 row[0]=d.x;row[1]=d.y;row[2]=d.z;row[3]=1/g[13];calibration_trace<Weighted>(s,count,g,d,barrel,bcount,models,layers,flags,wavelength,row+4,statistics);
}
// With band_rays, ray first+i belongs to band (first+i)/band_rays, whose
// surfaces follow the previous band's, and takes its origin from one band's
// origins, which every band shares; first is the batch's offset.
template<bool Weighted>__global__ void irradiance_trace_kernel(const double*s,int count,const double*o,const double*d,double plane,bool reverse,const double*barrel,int bcount,const double*models,int layers,int flags,double wavelength,double*out,int rays,int band_rays=0,int first=0,const double*band_wavelengths=nullptr,size_t model_stride=0){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays)return;int k=i;
 if(band_rays){int band=(first+i)/band_rays;s+=(size_t)band*count*SURFACE_STRIDE;k=(first+i)%band_rays;if(band_wavelengths){wavelength=band_wavelengths[band];if(models)models+=(size_t)band*model_stride;}}flare_stream<Weighted>(s,count,{o[3*k],o[3*k+1],o[3*k+2]},{d[3*i],d[3*i+1],d[3*i+2]},plane,nullptr,barrel,bcount,models,layers,flags,wavelength,out+11*i,reverse);
}
