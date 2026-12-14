#pragma once
// Included by scene.cu. A frame owns its GPU scratch until the last launch
// has completed, including cancellation and failed OptiX launches.
#include "flare_transport.h"
#include "footprint.h"
#include "source_scene.h"
#include "image_sampling.h"

namespace device_frame {
using Cancel = int(*)();
struct Input {
 int width,height,kind,bands,count,layers,flags,bcount;
 int samples,paths,cw,ch;
 double sw,sh,z,distance,chart_width,cx,cy,radius,bottom,top;
 double front_x,front_y,front_radius,front_bottom,front_top;
 int rings,emitters,reference_band,hemisphere;
 V light;
 LightGrid grid;
 double settings[10];
 const double *surfaces,*models,*spectrum,*barrel;
 const float*chart;
 const int*orders;
 const int*focused;
};
struct Frame: Input {
 bool aligned;
 const FlareGeometry*prefix=nullptr;
 int interval=1;
};

// Select a smaller kernel for the common geometry. Decentering is
// supported, but any tilt or non-spherical sag needs the general solver.
bool aligned_prescription(const Input&f){
 if(f.flags||f.bcount)return false;
 for(size_t i=0;i<(size_t)f.count*f.bands;i++){
  const double*s=f.surfaces+i*SURFACE_STRIDE;
  if(!(s[8]==1||s[8]==4||(s[8]==0&&s[3]==0)))return false;
  for(int j=0;j<9;j++)if(s[13+j]!=(j%4==0?1.:0.))return false;
 }
 return true;
}
template<class T> struct Buffer {
 T*data=nullptr;
 ~Buffer(){cudaFree(data);}
 void allocate(size_t n,const T*src=nullptr){
  if(!n)return;
  ck(cudaMalloc(&data,n*sizeof(T)));
  if(src)ck(cudaMemcpy(data,src,n*sizeof(T),cudaMemcpyHostToDevice));
 }
};
struct Band {
 const double*surfaces;
 const double*models;
 double wavelength;
 V weight;
};
__device__ Band band_data(const Frame&f,int b){
 const double*w=f.spectrum+4*b;
 return {f.surfaces+(size_t)b*f.count*SURFACE_STRIDE,
         f.models+(size_t)b*(6*f.count+3*f.layers+4),w[0],{w[1],w[2],w[3]}};
}
__device__ bool unknown(const double*q){
 for(int k=0;k<11;k++)if(!isfinite(q[k]))return true;
 if(q[8]>0)return q[9]!=0||q[7]<0;
 return q[9]!=1&&q[9]!=2&&q[9]!=7&&q[9]!=11;
}

// Four-dimensional Sobol points. Generate the two pixel coordinates and a
// uniform disk once on device, then reuse them for every pixel and band.
__global__ void make_samples(double4*out,int n){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=n)return;
 unsigned a=0,b=0,c=0,d=0;
 unsigned x=1u<<31,y=x,z=x,z1=3u<<30,t=x,t1=3u<<30,t2=1u<<29;
 for(unsigned k=i;k;k>>=1){
  if(k&1){a^=x;b^=y;c^=z;d^=t;}
  x>>=1;y^=y>>1;
  unsigned next=z^(z>>2)^z1;
  z=z1;z1=next;
  next=t^(t>>3)^t1;
  t=t1;t1=t2;t2=next;
 }
 const double unit=1./4294967296.;
 double angle=((d^0x415baec3u)+.5)*unit*6.283185307179586;
 double radius=sqrt(((c^0xe291ab73u)+.5)*unit);
 // Sobol direction numbers for the radius form a triangular binary
 // matrix with ones on its diagonal. These high bits permute a full
 // power-of-two net, keeping nearby pupil radii together within a warp.
 // Other sample counts (e.g. imported meshes) retain their input order.
 int slot=n>=32&&!(n&(n-1))?__umulhi(c^0xe291ab73u,(unsigned)n):i;
 out[slot]=make_double4(((a^0xc50f5421u)+.5)*unit,((b^0x75ca431bu)+.5)*unit,
                     radius*cos(angle),radius*sin(angle));
}

template<bool aligned> __global__ void camera_rays(Frame f,int band,const double4*samples,int first,int batch,
                           V*origins,V*directions,double*power,unsigned long long*stats){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=batch)return;
 int pixel=first+i/f.samples;
 double4 q=samples[i%f.samples];
 V o={(.5-(pixel%f.width+q.x)/f.width)*f.sw,((pixel/f.width+q.y)/f.height-.5)*f.sh,f.z};
 V d;
 double weight=0,radius=0,r2=0;
 if(f.hemisphere){
  auto sample=hemisphere_sample(o,{f.cx,f.cy,f.top},f.radius,q.z,q.w);
  d=sample.direction;
  weight=sample.weight;
 }else{
  double rise=f.z-f.top,shrink=rise/(f.z-f.bottom);
  double dx=f.cx-o.x,dy=f.cy-o.y;
  radius=(hypot(dx,dy)*(1-shrink)*.5+f.radius)*1.002;
  V delta={dx*(1+shrink)*.5+radius*q.z,dy*(1+shrink)*.5+radius*q.w,-rise};
  r2=dot(delta,delta);
  d=delta*(1/sqrt(r2));
 }
 Band b=band_data(f,band);
 double ray[11];
 if constexpr(aligned)flare_stream<false,true>(b.surfaces,f.count,o,d,NAN,nullptr,nullptr,0,nullptr,0,0,b.wavelength,ray,true);
 else if(f.flags)flare_stream<true>(b.surfaces,f.count,o,d,NAN,nullptr,f.barrel,f.bcount,b.models,f.layers,f.flags,b.wavelength,ray,true);
 else flare_stream<false>(b.surfaces,f.count,o,d,NAN,nullptr,f.barrel,f.bcount,nullptr,0,0,b.wavelength,ray,true);
 origins[i]={};directions[i]={0,0,1};power[i]=0;
 if(unknown(ray)){atomicAdd(stats,1ULL);return;}
 if(!ray[8])return;
 double index=b.surfaces[(f.count-1)*SURFACE_STRIDE+11]/b.surfaces[10];
 power[i]=f.hemisphere?ray[7]*weight*index*index:
          ray[7]*3.141592653589793*radius*radius*index*index*d.z*d.z/r2;
 V p={ray[0],ray[1],ray[2]},v={ray[3],ray[4],ray[5]};
 if(f.kind==2){
  // Bokeh geometry is built in the light grid's local frame.
  const double*g=f.grid.data;
  p=p-V{g[9],g[10],g[11]};
  V right={g[0],g[1],g[2]},up={g[3],g[4],g[5]},normal={g[6],g[7],g[8]};
  p={dot(p,right),dot(p,up),dot(p,normal)};
  v={dot(v,right),dot(v,up),dot(v,normal)};
 }
 origins[i]=p;directions[i]=v;
}

__device__ V radiance(const Frame&f,V o,V d,int face,int band){
 if(d.z==0)return {};
 if(f.kind==1){
  if(face<0)return (-f.distance-o.z)/d.z>0?V{.02,.03,.05}:V{};
  int card=face/2;
  return {.2+.15*card,.7-.09*card,.5};
 }
 double t=((f.kind==2?0.:-f.distance)-o.z)/d.z;
 if(!(t>0))return {};
 if(f.kind==2){
  if(face<0)return {.003,.004,.008};
  V color=disc_grid_color(o.x+t*d.x,o.y+t*d.y,f.grid.data[12],f.grid.data[13]);
  // Each disc belongs to exactly one estimator per wavelength. Preserve
  // last-match visibility for overlaps, which always use the camera.
  if(f.focused&&color.x==12.){
   int light=((int)color.y-8)*5+((int)color.z-5)/3;
   if(!f.focused[35*band+light])return {};
  }
  return color;
 }
 if(face<0)return {.025,.025,.025};
 double u=.5+(o.x+t*d.x)/f.chart_width;
 double v=.5-(o.y+t*d.y)/(f.chart_width*f.ch/f.cw);
 if(!(u>=0&&u<=1&&v>=0&&v<=1))return {.025,.025,.025};
 double x=u*(f.cw-1),y=v*(f.ch-1);
 int i=min((int)x,f.cw-2),j=min((int)y,f.ch-2);
 double fx=x-i,fy=y-j,rgb[3];
 const float*row=f.chart+3*(j*f.cw+i);
 for(int k=0;k<3;k++){
  double a=row[k]*(1-fx)+row[k+3]*fx;
  double b=row[3*f.cw+k]*(1-fx)+row[3*f.cw+k+3]*fx;
  rgb[k]=a*(1-fy)+b*fy;
 }
 return {rgb[0],rgb[1],rgb[2]};
}

__global__ void camera_reduce(Frame f,int band,const V*origins,const V*directions,const double*power,
                             const double*hits,V*image){
 int pixel=blockIdx.x;
 V sum={};
 for(int k=threadIdx.x;k<f.samples;k+=blockDim.x){
  int i=pixel*f.samples+k;
  if(power[i]<=0)continue;
  V rgb=f.kind==4?V{hits[4*i],hits[4*i+1],hits[4*i+2]}:
                    radiance(f,origins[i],directions[i],(int)hits[4*i],band);
  sum=sum+rgb*power[i];
 }
 __shared__ V partial[128];
 int lane=threadIdx.x;
 partial[lane]=sum;
 __syncthreads();
 for(int step=64;step;step/=2){
  if(lane<step)partial[lane]=partial[lane]+partial[lane+step];
  __syncthreads();
 }
 if(!lane){
  V w=band_data(f,band).weight,a=partial[0]*(1./f.samples);
  image[pixel]=image[pixel]+V{a.x*w.x,a.y*w.y,a.z*w.z};
 }
}

int camera(Frame f,Scene&scene,V*out,unsigned long long*stats,Cancel cancel){
 int pixels=f.width*f.height;
 int tile=std::min(pixels,524288/f.samples);
 int rays=tile*f.samples;
 CUcontext current;
 if(cuCtxGetCurrent(&current)!=CUDA_SUCCESS||scene.owner!=current)
  throw std::runtime_error("Scene belongs to a different CUDA context");
 if(f.kind==4&&(!scene.colors||!scene.texture_ids||!scene.optical_vertices))
  throw std::runtime_error("Scene materials unavailable");
 scene.reserve(rays);
 Buffer<double4> samples;
 Buffer<double> power;
 samples.allocate(f.samples);power.allocate(rays);
 auto stream=scene.stream;
 make_samples<<<(f.samples+127)/128,128,0,stream>>>(samples.data,f.samples);
 ck(cudaGetLastError());
 V*origins=(V*)scene.origins;
 V*directions=(V*)scene.directions;
 scene.host_params={scene.handle,(double*)origins,(double*)directions,(double*)scene.results};
 if(f.kind==4){
  auto&params=scene.host_params;
  params.render=4;
  params.vertices=(double*)scene.optical_vertices;
  params.colors=(double*)scene.colors;
  params.uv=(double*)scene.uv;
  params.texture_ids=(int*)scene.texture_ids;
  params.texture_meta=(int*)scene.texture_meta;
  params.textures=(float*)scene.textures;
  for(int j=0;j<10;j++)params.settings[j]=f.settings[j];
 }
 ck(cudaMemcpyAsync(scene.params,&scene.host_params,sizeof(Params),cudaMemcpyHostToDevice,stream));
 for(int first=0;first<pixels;first+=tile){
  int size=std::min(tile,pixels-first),batch=size*f.samples;

  for(int b=0;b<f.bands;b++){
   if(cancel&&cancel()){ck(cudaStreamSynchronize(stream));return 600;}
   if(f.aligned)camera_rays<true><<<(batch+127)/128,128,0,stream>>>(f,b,samples.data,first,batch,origins,directions,power.data,stats);
   else camera_rays<false><<<(batch+127)/128,128,0,stream>>>(f,b,samples.data,first,batch,origins,directions,power.data,stats);
   ck(cudaGetLastError());
   ok(optixLaunch(scene.pipeline,stream,(CUdeviceptr)scene.params,sizeof(Params),&scene.sbt,batch,1,1));
   camera_reduce<<<size,128,0,stream>>>(f,b,origins,directions,power.data,(double*)scene.results,out+first);
   ck(cudaGetLastError());
   // The launch, trace and reduction share a stream, including reuse of
   // the ray buffers. Bound queued work to one tile for cancellation.
   if(b==f.bands-1||b%3==2)ck(cudaStreamSynchronize(stream));
  }

 }
 return 0;
}

struct Source {
 V origin,center,color;
 double radius,area;
};

// Equal-area polar cells. Use their analytic centroids, including the
// angular sinc factor, so linear emitter fields are integrated exactly.
__global__ void light_cells(Frame f,Source*source){
 int index=blockIdx.x*blockDim.x+threadIdx.x;
 if(index>=f.paths)return;
 int cells=3*f.emitters*f.emitters,light=index/cells,cell=index%cells;
 int ring=(int)sqrt(cell/3.),sectors=3*(2*ring+1);
 const double pi=3.141592653589793;
 double half=pi/sectors,theta=(cell-3*ring*ring+.5)*2*half;
 const double*g=f.grid.data;
 double r=g[12]/f.emitters;
 double centroid=r*(2./3.)*(3*ring*ring+3*ring+1)/(2*ring+1)*sin(half)/half;
 int j=light/5-3,k=light%5-2;
 V right={g[0],g[1],g[2]},up={g[3],g[4],g[5]},center={g[9],g[10],g[11]};
 V origin=center+right*(j*g[13]+centroid*cos(theta))+up*(k*g[13]+centroid*sin(theta));
 double shrink=(f.front_bottom-origin.z)/(f.front_top-origin.z);
 double dx=f.front_x-origin.x,dy=f.front_y-origin.y;
 double radius=(hypot(dx,dy)*(1-shrink)*.5+f.front_radius)*1.002;
 source[index]={origin,{origin.x+dx*(1+shrink)*.5,origin.y+dy*(1+shrink)*.5,f.front_bottom},
                {12.,11.+j,11.+3*k},radius,pi*g[12]*g[12]/cells};
}

struct Vertex {
 double u,v,x,y,power;
 int status;
};

template<bool aligned=false>
__device__ Vertex trace_vertex(const Frame&f,const Band&band,int path,double u,double v,const Source*sources){
 double ray[11];
 V origin={u*f.radius,v*f.radius,f.bottom};
 V direction=f.light;
 double measure=1;
 if(sources){
  const Source&source=sources[path];
  origin=source.center+V{u*source.radius,v*source.radius,0};
  V delta=origin-source.origin;
  double r2=dot(delta,delta);
  direction=delta*(1/sqrt(r2));
  V normal={f.grid.data[6],f.grid.data[7],f.grid.data[8]};
  measure=source.area*3.141592653589793*source.radius*source.radius*fabs(dot(direction,normal)*direction.z)/r2;
 }
 if constexpr(aligned)flare_stream<false,true>(band.surfaces,f.count,origin,direction,f.z,sources?nullptr:f.orders+path*9,
                 nullptr,0,nullptr,0,0,band.wavelength,ray);
 else flare_transport(band.surfaces,f.count,origin,direction,f.z,sources?nullptr:f.orders+path*9,f.barrel,
                 f.bcount,band.models,f.layers,f.flags,band.wavelength,ray,nullptr,0);
 int status=unknown(ray)?2:ray[8]>0?0:1;
 return {u,v,(.5-ray[0]/f.sw)*f.width,(.5+ray[1]/f.sh)*f.height,ray[7]*measure,status};
}

// Sharp discs cannot be represented by a handful of point emitters.
// Compare the point spread and the projected motion from a central cell
// to a rim cell using identical pupil coordinates. This pilot affects
// estimator selection only. Neither set of pilot rays deposits flux.
__global__ void choose_lights(Frame f,const Source*sources,int*focused){
 int index=blockIdx.x,light=index%35,cells=f.paths/35;
 int i=threadIdx.x;
 Band band=band_data(f,index/35);
 double angle=2.399963229728653*i,r=sqrt((i+.5)/128.);
 double u=r*cos(angle),v=r*sin(angle);
 Vertex a=trace_vertex(f,band,light*cells,u,v,sources);
 Vertex b=trace_vertex(f,band,(light+1)*cells-1,u,v,sources);
 __shared__ double sample[4][128];
 bool valid=!a.status&&!b.status;
 sample[0][i]=valid?a.x:0;
 sample[1][i]=valid?a.y:0;
 sample[2][i]=valid?hypot(a.x-b.x,a.y-b.y):0;
 sample[3][i]=valid?1.:0.;
 __syncthreads();
 if(i)return;
 double x=0,y=0,motion=0,count=0;
 for(int k=0;k<128;k++){
  x+=sample[0][k];y+=sample[1][k];motion+=sample[2][k];count+=sample[3][k];
 }
 focused[index]=0;
 if(count<4)return;
 x/=count;y/=count;motion/=count;
 double spread=0;
 for(int k=0;k<128;k++)if(sample[3][k]){
  double dx=sample[0][k]-x,dy=sample[1][k]-y;
  spread+=dx*dx+dy*dy;
 }
 focused[index]=motion>.25&&spread<count*motion*motion;
 if(focused[index])atomicExch(focused+35*f.bands,1);
}

// This pass is used only when every emitter is integrated separately.
// Interpolate the smooth, low-energy surround before adding full-size
// light footprints. A single camera-resolved disc disables this path.
__global__ void expand_surround(const V*src,int w,int h,V*out,int width,int height){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=width*height)return;
 double x=fmax(0.,(i%width+.5)*w/width-.5),y=fmax(0.,(i/width+.5)*h/height-.5);
 int a=(int)x,b=(int)y,c=min(a+1,w-1),d=min(b+1,h-1);
 x-=a;y-=b;
 V top=src[b*w+a]*(1-x)+src[b*w+c]*x;
 V bottom=src[d*w+a]*(1-x)+src[d*w+c]*x;
 out[i]=top*(1-y)+bottom*y;
}

// The incoming ray is identical for every ghost up to its first
// reflection. Store the exact state before selected interfaces once
// per pupil vertex and wavelength. Clipped prefixes remain clipped.
template<bool aligned> __global__ void incident_rays(Frame f,int band,int nodes,int sectors,FlareGeometry*states){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=nodes)return;
 double radius=(i/sectors)/(double)f.samples;
 double theta=(i%sectors)*(6.283185307179586/sectors);
 FlareGeometry state;
 state.initialize({radius*cos(theta)*f.radius,radius*sin(theta)*f.radius,f.bottom},f.light);
 const double*s=band_data(f,band).surfaces;
 for(int j=0;j<f.count;j++){
  if(j%f.interval==0)states[(j/f.interval)*nodes+i]=state;
  if(j+1<f.count&&!state.status)state.step<aligned>(s,j,1,false,f.barrel,f.bcount,nullptr);
 }
}

template<bool aligned> __global__ void flare_vertices(Frame f,int band,int first,int sectors,int count,Vertex*vertices,const Source*sources,double*summary){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=count)return;
 int stride=(f.samples+1)*sectors;
 if(f.focused&&f.focused[35*band+(first+i/stride)/(f.paths/35)]){
  vertices[i]={0,0,0,0,0,1};
  if(i%stride==0)atomicAdd(summary+11*(first+i/stride)+5,1.);
  return;
 }
 int node=i%stride;
 double radius=(node/sectors)/(double)f.samples;
 double theta=(node%sectors)*(6.283185307179586/sectors);
 int path=first+i/stride;
 Band b=band_data(f,band);
 double u=radius*cos(theta),v=radius*sin(theta);
 if(f.prefix){
  const int*order=f.orders+9*path;
  int checkpoint=order[1]/f.interval;
  FlareGeometry state=f.prefix[checkpoint*stride+node];
  int dir=1,stage=0;
  for(int j=checkpoint*f.interval;j>=0&&j<f.count&&!state.status;j+=dir){
   bool reflection=stage<order[0]&&j==order[stage+1];
   state.step<aligned>(b.surfaces,j,dir,reflection,f.barrel,f.bcount,nullptr);
   if(reflection){dir=-dir;stage++;}
  }
  if(stage!=order[0]&&!state.status)state.status=9;
  double ray[11];
  state.finish(f.z,f.barrel,f.bcount,ray);
  vertices[i]={u,v,(.5-ray[0]/f.sw)*f.width,(.5+ray[1]/f.sh)*f.height,ray[7],unknown(ray)?2:ray[8]>0?0:1};
 }else vertices[i]=trace_vertex<aligned>(f,b,path,u,v,sources);
 if(!sources&&!vertices[i].status)atomicAdd(summary+11*(first+i/stride)+5,1.);

}

__device__ double determinant(Vertex a,Vertex b,Vertex c){
 return (b.u-a.u)*(c.v-a.v)-(b.v-a.v)*(c.u-a.u);
}
// A clipped input triangle produces at most two footprints. Store small
// footprints from the front and large ones from the back. This keeps a single
// allocation bounded even when every path crosses a caustic.
struct Footprint {
 V a,b,c,color;
 double area;
 int left,top,width,height,path;
};
struct Queue {
 Footprint*items;
 int capacity;
 int*counts;
 int*mixed;
 int*edges;
 Vertex*roots;
};
__device__ void enqueue(const Frame&f,Vertex a,Vertex b,Vertex c,double area,V color,int path,Queue q){
 int left=(int)fmax(0.,fmin(double(f.width),floor(fmin(a.x,fmin(b.x,c.x)))));
 int right=(int)fmin(f.width-1.,fmax(-1.,floor(fmax(a.x,fmax(b.x,c.x)))));
 int top=(int)fmax(0.,fmin(double(f.height),floor(fmin(a.y,fmin(b.y,c.y)))));
 int bottom=(int)fmin(f.height-1.,fmax(-1.,floor(fmax(a.y,fmax(b.y,c.y)))));
 if(left>right||top>bottom||!(area>0))return;
 int w=right-left+1,h=bottom-top+1;
 int i=w*h>16?q.capacity-1-atomicAdd(q.counts+1,1):atomicAdd(q.counts,1);
 q.items[i]={{a.x,a.y,a.power},{b.x,b.y,b.power},{c.x,c.y,c.power},color,area,left,top,w,h,path};
}

// Green's theorem on the pixel square. For a linear power field P, the
// integral along one oriented edge is integral(dy integral_0^clamp(x) P dx).
// Split at x=0 and x=1. Each piece is quadratic, integrated exactly here.
__device__ double edge_integral(V a,V b,double p,double dx,double dy){
 if(a.y==b.y)return 0;
 double lo=fmax(0.,fmin(a.y,b.y)),hi=fmin(1.,fmax(a.y,b.y));
 if(hi<=lo)return 0;
 double slope=(b.x-a.x)/(b.y-a.y);
 double l=a.x+(lo-a.y)*slope,h=a.x+(hi-a.y)*slope;
 if(fmax(l,h)<=0)return 0;
 if(fmin(l,h)>=1)return (b.y>a.y?1.:-1.)*(hi-lo)*(p+.5*(dx+dy*(lo+hi)));
 if(l>h){double t=l;l=h;h=t;t=lo;lo=hi;hi=t;}
 double start=l<0?(-l)/(h-l):0,end=h>1?(1-l)/(h-l):1;
 double u=fmax(0.,l),v=fmin(1.,h);
 double y0=lo+(hi-lo)*start,y1=lo+(hi-lo)*end;
 double mid=(u+v)*.5;
 double value=(end-start)*(mid*(p+.5*dy*(y0+y1))+
                (v-u)*dy*(y1-y0)/12.+dx*(u*u+u*v+v*v)/6.);
 value+=(1-end)*(p+.5*(dx+dy*(y1+hi)));
 return (b.y>a.y?1.:-1.)*fabs(hi-lo)*value;
}

// Exact integral of a linear field over a fully covered pixel. Near an edge
// or a degenerate projection use the original launch-space polygon clipper.
__device__ double pixel_power(V a,V b,V c,int x,int y){
 double det=(b.x-a.x)*(c.y-a.y)-(c.x-a.x)*(b.y-a.y);
 if(fabs(det)>1.e-12){
  V v[3]={b,c,a};
  double sign=det>0?1.:-1.,w[3];
  bool inside=true;
  #pragma unroll
  for(int i=0;i<3;i++){
   V start=v[i],d=v[(i+1)%3]-start;
   double mid=sign*(d.x*(y+.5-start.y)-d.y*(x+.5-start.x));
   double half=(fabs(d.x)+fabs(d.y))*.5;
   if(mid< -half)return 0;
   if(mid<=half)inside=false;
   w[i]=mid;
  }
  if(inside)return 2*(w[0]*a.z+w[1]*b.z+w[2]*c.z)/(det*det);
  V m=b-a,n=c-a;
  // Preserve the launch-space limit for small or ill-conditioned projections.
  if(fabs(det)>1.e-4*(1+m.x*m.x+m.y*m.y+n.x*n.x+n.y*n.y)){
   double dx=(m.z*n.y-n.z*m.y)/det,dy=(n.z*m.x-m.z*n.x)/det;
   V corner={double(x),double(y),0};
   a=a-corner;b=b-corner;c=c-corner;
   double p=a.z-a.x*dx-a.y*dy;
   return fmax(0.,2*(edge_integral(a,b,p,dx,dy)+edge_integral(b,c,p,dx,dy)+edge_integral(c,a,p,dx,dy))/det);
  }
 }
 return triangle_box_launch_power(a.x,a.y,b.x,b.y,c.x,c.y,x,x+1.,y,y+1.,a.z,b.z,c.z);
}

// During motion only, integrate the mean triangle power over its coverage.
// Keep the full launch integral for thin triangles and concentrated images.
__device__ double draft_power(V a,V b,V c,int x,int y){
 V m=b-a,n=c-a;
 double det=fabs(m.x*n.y-n.x*m.y);
 if(det<.001*(1+m.x*m.x+m.y*m.y+n.x*n.x+n.y*n.y))return pixel_power(a,b,c,x,y);
 float area=triangle_pixel_area_fast(a.x,a.y,b.x,b.y,c.x,c.y,x,y);
 return 2*area*(a.z+b.z+c.z)/(3*det);
}

template<bool wide> __global__ void raster_queue(Frame f,Queue q,V*image,double*rows){
 int n=q.counts[wide?1:0];
 int first=wide?blockIdx.x:blockIdx.x*blockDim.x+threadIdx.x;
 int stride=wide?gridDim.x:gridDim.x*blockDim.x;
 for(int index=first;index<n;index+=stride){
  Footprint cell=q.items[wide?q.capacity-1-index:index];
  V a=cell.a,b=cell.b,c=cell.c,color=cell.color;
  double*summary=rows+cell.path*11;
  double total=0,mx=0,my=0;
  double density=(double)f.width*f.height/(f.sw*f.sh);
  for(int k=wide?threadIdx.x:0;k<cell.width*cell.height;k+=wide?blockDim.x:1){
   int x=cell.left+k%cell.width,y=cell.top+k/cell.width;
   // On a complete simplex the linear integral is its vertex mean.
   // Check all vertices, since the bounding box is clipped to the sensor.
   bool whole=!wide&&cell.width==1&&cell.height==1&&
       a.x>=x&&a.x<x+1&&b.x>=x&&b.x<x+1&&c.x>=x&&c.x<x+1&&
       a.y>=y&&a.y<y+1&&b.y>=y&&b.y<y+1&&c.y>=y&&c.y<y+1;
   double value=cell.area*(whole?(a.z+b.z+c.z)/3.:
                         f.rings<=12?draft_power(a,b,c,x,y):pixel_power(a,b,c,x,y));
   if(value<=0)continue;
   V*pixel=image+y*f.width+x;
   total+=value;mx+=value*(x+.5);my+=value*(y+.5);
   if(color.x)atomicAdd(&pixel->x,value*density*color.x);
   if(color.y)atomicAdd(&pixel->y,value*density*color.y);
   if(color.z)atomicAdd(&pixel->z,value*density*color.z);
  }
  if(wide && f.kind==3){
   for(int offset=16;offset;offset/=2){
    total+=__shfl_down_sync(0xffffffff,total,offset);
    mx+=__shfl_down_sync(0xffffffff,mx,offset);
    my+=__shfl_down_sync(0xffffffff,my,offset);
   }
   if(threadIdx.x%32)total=0;
  }
  if(total>0 && f.kind==3){
   double xlo=fmin(a.x,fmin(b.x,c.x)),xhi=fmax(a.x,fmax(b.x,c.x));
   double ylo=fmin(a.y,fmin(b.y,c.y)),yhi=fmax(a.y,fmax(b.y,c.y));
   // All four extents are nonnegative distances from the sensor edges.
   double extents[4]={f.width-fmax(0.,xlo),fmin(double(f.width),xhi),f.height-fmax(0.,ylo),fmin(double(f.height),yhi)};
   for(int j=0;j<4;j++)atomicMax((unsigned long long*)(summary+6+j),__double_as_longlong(extents[j]));
   atomicAdd(summary,total*color.x);
   atomicAdd(summary+1,total*color.y);
   atomicAdd(summary+2,total*color.z);
   atomicAdd(summary+3,mx*(color.x+color.y+color.z));
   atomicAdd(summary+4,my*(color.x+color.y+color.z));
  }
 }
}

// Each even triangle owns its three edges. Its odd neighbors refer back
// to them, including the seam between the last and first azimuths.
// Root coordinates are shared only within one path and one wavelength.
template<bool aligned> __global__ void crossing_roots(Frame f,int band,int first,int sectors,const Vertex*vertices,
                            Queue q,unsigned long long*stats,const Source*sources){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=q.counts[3])return;
 int index=q.edges[i],cell=index/3,edge=index%3;
 int local=cell/(sectors*f.samples),path=first+local;
 int azimuth=cell%sectors,next=(azimuth+1)%sectors;
 const Vertex*row=vertices+cell-azimuth+local*sectors;
 Vertex a=edge==0?row[azimuth]:row[sectors+(edge==1?azimuth:next)];
 Vertex c=edge==2?row[azimuth]:row[sectors+(edge==0?azimuth:next)];
 Vertex good=a.status?c:a,bad=a.status?a:c;
 Band b=band_data(f,band);
 int depth=f.samples<=12?2:f.samples>=96?14:10;
 for(int k=0;k<depth;k++){
  Vertex mid=trace_vertex<aligned>(f,b,path,(good.u+bad.u)*.5,(good.v+bad.v)*.5,sources);
  if(mid.status==2){q.roots[index]=mid;atomicAdd(stats+1,(unsigned long long)(k+1));return;}
  if(!mid.status)good=mid;else bad=mid;
 }
 atomicAdd(stats+1,(unsigned long long)depth);
 good.u=(good.u+bad.u)*.5;good.v=(good.v+bad.v)*.5;
 q.roots[index]=good;
}

template<bool boundary> __global__ void flare_cells(Frame f,int band,int first,int sectors,int count,const Vertex*vertices,
                            Queue q,double*summary,unsigned long long*stats,const Source*sources){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=count)return;
 if(boundary){
  if(i>=q.counts[2])return;
  i=q.mixed[i];
 }
 int cell=i/2,radial=cell/sectors%f.samples,azimuth=cell%sectors;
 if(!radial&&(i&1))return;
 int local=cell/(sectors*f.samples),path=first+local;
 const Vertex*row=vertices+(local*(f.samples+1)+radial)*sectors;
 int next=(azimuth+1)%sectors;
 Vertex corners[3]={row[azimuth],(i&1)?row[sectors+next]:row[sectors+azimuth],
                     (i&1)?row[next]:row[sectors+next]};
 if(!boundary&&!(i&1)){
  // A third vertex can be unknown even though the neighboring triangle
  // needs the root on the opposite edge, so schedule before rejecting it.
  for(int j=0;j<3;j++)if(corners[j].status+corners[(j+1)%3].status==1)
   q.edges[atomicAdd(q.counts+3,1)]=3*cell+j;
 }
 int valid=0;
 for(int j=0;j<3;j++){
  if(corners[j].status==2){atomicAdd(stats,1ULL);atomicAdd(summary+path*11+10,1.);return;}
  valid+=corners[j].status==0;
 }
 if(!valid)return;
 Band b=band_data(f,band);
 if(sources){
  V color=sources[path].color;
  b.weight={color.x*b.weight.x,color.y*b.weight.y,color.z*b.weight.z};
 }
 double area=(radial+((i&1)?0.:1.))/(sectors*(double)f.samples*f.samples);
 double*report=summary+path*11;
 if(valid==3){
  enqueue(f,corners[0],corners[1],corners[2],area,b.weight,path,q);
  return;
 }
 if(!boundary){
  q.mixed[atomicAdd(q.counts+2,1)]=i;
  return;
 }
 // Clip the terminal launch triangle against each valid/lost crossing.
 // Keep the last transmitted optical state at the midpoint of the root bracket.
 Vertex polygon[4];
 int n=0;
 for(int j=0;j<3;j++){
  Vertex a=corners[j],c=corners[(j+1)%3];
  if(!a.status)polygon[n++]=a;
  if(a.status==c.status)continue;
  int index=3*cell+j;
  if(i&1)index=j==0?3*cell+2:j==1?3*(cell-azimuth+next):3*(cell-sectors)+1;
  Vertex good=q.roots[index];
  if(good.status==2){atomicAdd(stats,1ULL);atomicAdd(report+10,1.);return;}
  polygon[n++]=good;
 }
 double scale=area/fabs(determinant(corners[0],corners[1],corners[2]));
 for(int j=1;j+1<n;j++){
  double clipped=scale*fabs(determinant(polygon[0],polygon[j],polygon[j+1]));
  enqueue(f,polygon[0],polygon[j],polygon[j+1],clipped,b.weight,path,q);
 }
}

// Direct light marker for the flare inspector. Keep the direct path separate
// from the reflected energy and include off-sensor samples in its centroid.
__global__ void source_marker(Frame f,double*row){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 Band b=band_data(f,f.reference_band);
 double r=sqrt((i+.5)/1024.),angle=i*2.399963229728653;
 V origin={f.radius*r*cos(angle),f.radius*r*sin(angle),f.bottom};
 double ray[11];
 flare_transport(b.surfaces,f.count,origin,f.light,f.z,nullptr,f.barrel,f.bcount,
                 b.models,f.layers,f.flags,b.wavelength,ray,nullptr,0);
 if(unknown(ray)){atomicAdd(row+4,1.);return;}
 if(!ray[8])return;
 atomicAdd(row,ray[7]);
 atomicAdd(row+1,ray[7]*ray[0]);
 atomicAdd(row+2,ray[7]*ray[1]);
 atomicAdd(row+3,1.);
}

// Motion-only footprint. A warp or subwarp traces equal-area disk samples
// on every update. Fit the uniform ellipse with their transmitted power,
// centroid and covariance. No previous frame or light direction is reused.
struct MovingGhost {
 double x,y,xx,xy,yy,power;
 int left,top,width,height;
};

__device__ double warp_sum(double v,int width=32){
 unsigned mask=(0xffffffffu>>(32-width))<<((threadIdx.x%32)/width*width);
 for(int offset=width/2;offset;offset>>=1)v+=__shfl_down_sync(mask,v,offset,width);
 return __shfl_sync(mask,v,0,width);
}

__device__ V motion_pupil(const Frame&f,int lane){
 double angle=2.399963229728653*lane,r=sqrt((lane+.5)/32.);
 return {r*cos(angle)*f.radius,r*sin(angle)*f.radius,f.bottom};
}

// All two-bounce ghosts with the same first reflection share the entire
// reverse traversal until their second reflection. Save the state just
// before each candidate second interface, including any clipping result.
template<bool aligned> __global__ void returning_rays(Frame f,int band,FlareGeometry*states){
 int first=blockIdx.x+1,lane=threadIdx.x;
 const double*s=band_data(f,band).surfaces;
 FlareGeometry state;
 state.initialize(motion_pupil(f,lane),f.light);
 for(int i=0;i<=first&&!state.status;i++)
  state.step<aligned>(s,i,1,i==first,f.barrel,f.bcount,nullptr);
 for(int i=first-1;i>=0;i--){
  states[(first*f.count+i)*32+lane]=state;
  if(i&&!state.status)state.step<aligned>(s,i,-1,false,f.barrel,f.bcount,nullptr);
 }
}

template<bool aligned> __global__ void measure_ghosts(Frame f,int band,MovingGhost*ghosts,
                                                     double*rows,unsigned long long*stats){
 // Groups are independent, including the last partially occupied warp.
 int width=f.samples,lane=threadIdx.x%width;
 int path=(blockIdx.x*blockDim.x+threadIdx.x)/width;
 unsigned mask=(0xffffffffu>>(32-width))<<((threadIdx.x%32)-lane);
 if(path>=f.paths)return;
 const int*order=f.orders+9*path;
 Band data=band_data(f,band);
 Vertex v;
 if(f.prefix&&order[0]==2){
  int first=order[1],second=order[2];
  FlareGeometry state=f.prefix[(first*f.count+second)*32+lane];
  const double*s=data.surfaces;
  if(!state.status)state.step<aligned>(s,second,-1,true,f.barrel,f.bcount,nullptr);
  for(int i=second+1;i<f.count&&!state.status;i++)
   state.step<aligned>(s,i,1,false,f.barrel,f.bcount,nullptr);
  double ray[11];
  state.finish(f.z,f.barrel,f.bcount,ray);
  v={0,0,(.5-ray[0]/f.sw)*f.width,(.5+ray[1]/f.sh)*f.height,ray[7],unknown(ray)?2:ray[8]>0?0:1};
 }else{
  double angle=2.399963229728653*lane,r=sqrt((lane+.5)/width);
  // Decorrelate clipping across ghosts. Keep the pattern fixed across
  // motion and wavelengths so the estimate doesn't flicker or split RGB.
  if(width==8)angle+=2.399963229728653*((order[1]*73+order[2]*17)%97);
  v=trace_vertex<aligned>(f,data,path,r*cos(angle),r*sin(angle),nullptr);
 }
 double w=v.status?0.:v.power;
 double total=warp_sum(w,width);
 double*row=rows+11*path;
 unsigned valid=__ballot_sync(mask,v.status==0)&mask;
 unsigned unknowns=__ballot_sync(mask,v.status==2)&mask;
 if(!lane){
  ghosts[path]={};
  row[5]+=__popc(valid);
  if(unknowns){row[10]+=__popc(unknowns);atomicAdd(stats,(unsigned long long)__popc(unknowns));}
 }
 if(!(total>0))return;
 double x=warp_sum(w?v.x*w:0.,width)/total,y=warp_sum(w?v.y*w:0.,width)/total;
 double u=w?v.x-x:0.,t=w?v.y-y:0.;
 // A uniform unit disk has variance 1/4 per axis. Add a pixel filter
 // to regularize point and line images before inverting the covariance.
 double a=4*warp_sum(w*u*u,width)/total+1.44;
 double b=4*warp_sum(w*u*t,width)/total;
 double c=4*warp_sum(w*t*t,width)/total+1.44;
 if(lane)return;
 double det=a*c-b*b;
 if(!(det>0)||!isfinite(det)){row[10]++;atomicAdd(stats,1ULL);return;}
 double rx=sqrt(1.25*a),ry=sqrt(1.25*c);
 int x0=int(fmin(double(f.width),fmax(0.,floor(x-rx))));
 int y0=int(fmin(double(f.height),fmax(0.,floor(y-ry))));
 int x1=int(fmax(0.,fmin(double(f.width),ceil(x+rx))));
 int y1=int(fmax(0.,fmin(double(f.height),ceil(y+ry))));
 if(x1<=x0||y1<=y0)return;
 ghosts[path]={x,y,c/det,-2*b/det,a/det,total/(width*3.141592653589793*sqrt(det)),x0,y0,x1-x0,y1-y0};
 row[6]=fmax(row[6],double(f.width-x0));row[7]=fmax(row[7],double(x1));
 row[8]=fmax(row[8],double(f.height-y0));row[9]=fmax(row[9],double(y1));
}

__global__ void draw_ghosts(Frame f,int band,const MovingGhost*ghosts,V*image,double*rows){
 int path=blockIdx.x;
 MovingGhost g=ghosts[path];
 if(!g.width)return;
 V rgb=band_data(f,band).weight;
 double density=double(f.width)*f.height/(f.sw*f.sh);
 double sum=0,mx=0,my=0;
 for(int i=threadIdx.x;i<g.width*g.height;i+=blockDim.x){
  int x=g.left+i%g.width,y=g.top+i/g.width;
  double dx=x+.5-g.x,dy=y+.5-g.y;
  double d=dx*(dx*g.xx+dy*g.xy)+dy*dy*g.yy;
  // Symmetric ramp in squared radius preserves the integrated area.
  double power=g.power*fmin(1.,fmax(0.,2.5-2*d));
  if(!power)continue;
  sum+=power;mx+=power*(x+.5);my+=power*(y+.5);
  V*pixel=image+y*f.width+x;
  if(rgb.x)atomicAdd(&pixel->x,power*density*rgb.x);
  if(rgb.y)atomicAdd(&pixel->y,power*density*rgb.y);
  if(rgb.z)atomicAdd(&pixel->z,power*density*rgb.z);
 }
 sum=warp_sum(sum);mx=warp_sum(mx);my=warp_sum(my);
 if(!(threadIdx.x%32)&&sum>0){
  double*row=rows+11*path;
  atomicAdd(row,sum*rgb.x);atomicAdd(row+1,sum*rgb.y);atomicAdd(row+2,sum*rgb.z);
  atomicAdd(row+3,mx*(rgb.x+rgb.y+rgb.z));atomicAdd(row+4,my*(rgb.x+rgb.y+rgb.z));
 }
}

int moving_flares(Frame f,V*out,double*rows,unsigned long long*stats,Cancel cancel){
 if(f.samples!=32&&!(f.flags&&f.samples==8))return 1;
 Buffer<MovingGhost> ghosts;
 Buffer<FlareGeometry> states;
 if(!f.flags&&f.count>1&&f.count<=72&&f.paths>=2*f.count){
  states.allocate(32*f.count*f.count);
  f.prefix=states.data;
 }
 Buffer<double> report;
 ghosts.allocate(f.paths);report.allocate(11*(f.paths+1));
 ck(cudaMemset(report.data,0,11*(f.paths+1)*sizeof(double)));
 source_marker<<<8,128>>>(f,report.data+11*f.paths);
 ck(cudaGetLastError());
 for(int band=0;band<f.bands;band++){
  if(cancel&&cancel())return 600;
  if(f.prefix){
   if(f.aligned)returning_rays<true><<<f.count-1,32>>>(f,band,states.data);
   else returning_rays<false><<<f.count-1,32>>>(f,band,states.data);
   ck(cudaGetLastError());
  }
  int blocks=(f.paths*f.samples+127)/128;
  if(f.aligned)measure_ghosts<true><<<blocks,128>>>(f,band,ghosts.data,report.data,stats);
  else measure_ghosts<false><<<blocks,128>>>(f,band,ghosts.data,report.data,stats);
  ck(cudaGetLastError());
  draw_ghosts<<<f.paths,128>>>(f,band,ghosts.data,out,report.data);
  ck(cudaGetLastError());
 }
 ck(cudaMemcpy(rows,report.data,11*(f.paths+1)*sizeof(double),cudaMemcpyDeviceToHost));
 return 0;
}

int forward(Frame f,V*out,double*rows,unsigned long long*stats,Cancel cancel,const Source*sources){
 if(f.kind==3&&f.rings==1)return moving_flares(f,out,rows,stats,cancel);
 f.samples=f.rings;
 int sectors=6*f.samples;
 int nodes=(f.samples+1)*sectors,cells=2*f.samples*sectors;
 int batch=std::min(f.paths,std::max(1,262144/nodes));
 Buffer<Footprint> items;
 Buffer<int> counts,mixed,edges;
 Buffer<Vertex> roots;
 counts.allocate(4);mixed.allocate(batch*cells);
 edges.allocate(3*batch*cells/2);roots.allocate(3*batch*cells/2);
 items.allocate(2*batch*cells);
 Queue queue={items.data,2*batch*cells,counts.data,mixed.data,edges.data,roots.data};
 Buffer<Vertex> vertices;
 Buffer<FlareGeometry> prefix;
 if(f.kind==3&&!f.flags&&f.paths>=2*f.count){
  // Limit the extra device storage on long prescriptions and large grids.
  int slots=std::max(1,int((48ull<<20)/(nodes*sizeof(FlareGeometry))));
  f.interval=(f.count+slots-1)/slots;
  prefix.allocate(nodes*((f.count+f.interval-1)/f.interval));
  f.prefix=prefix.data;
 }
 Buffer<double> report;
 vertices.allocate(batch*nodes);report.allocate(11*(f.paths+1));

 ck(cudaMemset(report.data,0,11*(f.paths+1)*sizeof(double)));
 if(f.kind==3){
  source_marker<<<8,128>>>(f,report.data+11*f.paths);
  ck(cudaGetLastError());
 }
 for(int b=0;b<f.bands;b++)for(int first=0;first<f.paths;first+=batch){
  if(cancel&&cancel())return 600;
  int size=std::min(batch,f.paths-first);
  if(f.prefix&&first==0){
   if(f.aligned)incident_rays<true><<<(nodes+127)/128,128>>>(f,b,nodes,sectors,prefix.data);
   else incident_rays<false><<<(nodes+127)/128,128>>>(f,b,nodes,sectors,prefix.data);
   ck(cudaGetLastError());
  }
  if(f.aligned)flare_vertices<true><<<(size*nodes+127)/128,128>>>(f,b,first,sectors,size*nodes,vertices.data,sources,report.data);
  else flare_vertices<false><<<(size*nodes+127)/128,128>>>(f,b,first,sectors,size*nodes,vertices.data,sources,report.data);
  ck(cudaGetLastError());
  ck(cudaMemset(counts.data,0,4*sizeof(int)));
  flare_cells<false><<<(size*cells+127)/128,128>>>(f,b,first,sectors,size*cells,vertices.data,queue,report.data,stats,sources);
  ck(cudaGetLastError());
  int blocks=(3*size*cells/2+127)/128;
  if(f.aligned)crossing_roots<true><<<blocks,128>>>(f,b,first,sectors,vertices.data,queue,stats,sources);
  else crossing_roots<false><<<blocks,128>>>(f,b,first,sectors,vertices.data,queue,stats,sources);
  ck(cudaGetLastError());
  flare_cells<true><<<(size*cells+127)/128,128>>>(f,b,first,sectors,size*cells,vertices.data,queue,report.data,stats,sources);
  ck(cudaGetLastError());
  raster_queue<false><<<512,128>>>(f,queue,out,report.data);
  ck(cudaGetLastError());
  raster_queue<true><<<4096,64>>>(f,queue,out,report.data);
  ck(cudaGetLastError());
  ck(cudaStreamSynchronize(nullptr));
 }
 ck(cudaMemcpy(rows,report.data,11*(f.paths+1)*sizeof(double),cudaMemcpyDeviceToHost));

 return 0;
}

} // namespace device_frame

extern "C" __declspec(dllexport) int device_frame_size(){return sizeof(device_frame::Input);}
extern "C" __declspec(dllexport) int device_frame_hemisphere(){return 1;}
extern "C" __declspec(dllexport) int device_flare_motion_min_samples(){return 8;}

extern "C" __declspec(dllexport) int device_frame_gpu(void*ptr,const device_frame::Input*input,
 V*out,double*rows,unsigned long long*stats,device_frame::Cancel cancel){
 using namespace device_frame;
 if(!input||!out||!rows||!stats)return 1;
 Frame f{*input,false};
 if(f.width<1||f.height<1||(long long)f.width*f.height>32000000||f.kind<0||f.kind>4||
    (f.hemisphere&&(f.kind==3||!(f.radius>0)||!isfinite(f.radius)||!(f.z>f.top)))||
    (f.kind!=2&&f.kind!=3&&f.paths)||f.bands<1||f.count<1||f.layers<0||f.bcount<0||f.samples<1||f.samples>524288||
    !f.surfaces||!f.models||!f.spectrum||(f.bcount&&!f.barrel)||
    f.rings<1||f.rings>192||f.emitters<0||f.emitters>32||f.paths<0||
    (f.kind==2&&f.paths!=105*f.emitters*f.emitters)||
    (f.kind==3&&(f.reference_band<0||f.reference_band>=f.bands||!f.orders||f.paths<1||f.paths>2048))||
    (f.kind==0&&(!f.chart||f.cw<2||f.ch<2||(long long)f.cw*f.ch>INT_MAX/3))){
  error="Invalid device frame descriptor";return 1;
 }
 try{
  if(f.kind==3)for(int i=0;i<f.paths;i++){
   const int*order=f.orders+9*i;
   if(order[0]<2||order[0]>8||order[0]%2||order[1]<0||order[1]>=f.count||
      order[2]<0||order[2]>=order[1])
    throw std::runtime_error("Invalid flare path");
  }
  f.aligned=aligned_prescription(f);
  auto owned=scenes.get(ptr);
  if(f.kind!=3&&!owned)throw std::runtime_error("OptiX visibility scene unavailable");
  Buffer<double> surfaces,models,spectrum,barrel;
  Buffer<int> orders;

  Buffer<unsigned long long> counts;
  surfaces.allocate((size_t)f.bands*f.count*SURFACE_STRIDE,f.surfaces);f.surfaces=surfaces.data;
  models.allocate((size_t)f.bands*(6*f.count+3*f.layers+4),f.models);f.models=models.data;
  spectrum.allocate((size_t)f.bands*4,f.spectrum);f.spectrum=spectrum.data;
  barrel.allocate((size_t)f.bcount*4,f.barrel);f.barrel=barrel.data;
  if(f.kind==3)orders.allocate((size_t)f.paths*9,f.orders);
  f.orders=orders.data;
  if(f.kind==0){
   if(!owned->chart){
    Buffer<float> texture;
    texture.allocate((size_t)f.cw*f.ch*3,f.chart);
    owned->chart=texture.data;
    texture.data=nullptr;
    owned->cw=f.cw;owned->ch=f.ch;
   }
   if(owned->cw!=f.cw||owned->ch!=f.ch)throw std::runtime_error("Chart dimensions changed");
   f.chart=owned->chart;
  }
  counts.allocate(2);
  ck(cudaMemset(counts.data,0,2*sizeof(unsigned long long)));
  Buffer<V> image;
  size_t pixels=(size_t)f.width*f.height;
  size_t available,total;
  ck(cudaMemGetInfo(&available,&total));
  if(available<pixels*sizeof(V)+(256ull<<20))throw std::runtime_error("Insufficient GPU memory. Reduce output resolution.");
  image.allocate(pixels);
  ck(cudaMemset(image.data,0,pixels*sizeof(V)));
  Buffer<Source> sources;
  Buffer<int> focused;
  f.focused=nullptr;
  if(f.kind==2&&f.emitters){
   sources.allocate(f.paths);
   light_cells<<<(f.paths+127)/128,128>>>(f,sources.data);
   ck(cudaGetLastError());
   focused.allocate(35*f.bands+1);
   ck(cudaMemset(focused.data+35*f.bands,0,sizeof(int)));
   choose_lights<<<35*f.bands,128>>>(f,sources.data,focused.data);
   ck(cudaGetLastError());
   f.focused=focused.data;
  }
  ck(cudaStreamSynchronize(nullptr));
  int divisor=1;
  if(f.kind==2&&f.emitters==2&&std::min(f.width,f.height)>=64){
   int any;
   ck(cudaMemcpy(&any,focused.data+35*f.bands,sizeof(int),cudaMemcpyDeviceToHost));
   if(!any)divisor=std::min(4,std::max(2,std::max(f.width,f.height)/128));
  }
  if(divisor>1){
   Frame bg=f;
   bg.width=(f.width+divisor-1)/divisor;
   bg.height=(f.height+divisor-1)/divisor;
   bg.samples=std::min(f.samples,256);
   Buffer<V> surround;
   surround.allocate(bg.width*bg.height);
   ck(cudaMemset(surround.data,0,bg.width*bg.height*sizeof(V)));
   ck(cudaStreamSynchronize(nullptr));
   int result=camera(bg,*owned,surround.data,counts.data,cancel);
   if(result)return result;
   expand_surround<<<(pixels+127)/128,128>>>(surround.data,bg.width,bg.height,image.data,f.width,f.height);
   ck(cudaGetLastError());
  }else if(f.kind!=3){
   int result=camera(f,*owned,image.data,counts.data,cancel);
   if(result)return result;
  }
  if(f.paths){
   int result=forward(f,image.data,rows,counts.data,cancel,sources.data);
   if(result)return result;
   if(f.kind==2)rows[f.paths*11]=divisor;
  }
  ck(cudaMemcpy(out,image.data,pixels*sizeof(V),cudaMemcpyDeviceToHost));
  ck(cudaMemcpy(stats,counts.data,2*sizeof(unsigned long long),cudaMemcpyDeviceToHost));
  return 0;
 }catch(const std::exception&failure){error=failure.what();return 1;}
}
