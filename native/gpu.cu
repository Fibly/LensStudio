#include <cuda_runtime.h>
#include "optics.h"
#include "aiming.h"
#include "image_sampling.h"
#include "physical.h"
#include "flare_transport.h"
#include "footprint.h"
#include "tiled_footprint.h"
#include "compact_footprint.h"
#include <cub/device/device_scan.cuh>
#include "source_scene.h"
#include "fast_grid.h"
#include <cstdio>
#include <vector>
#include <cstring>
#include <climits>
#include <algorithm>
#include "owned_handles.h"
#include "flare_dag.h"
#include "pupil_calibration.h"
int scene_render_device(void*,cudaStream_t,const double*,int,const double*,int,const double*,int,int,int,double,float*,int,int,double,double,double,const double*,unsigned,int,int);
int scene_flare_device(void*,cudaStream_t,const double*,int,const double*,int,V,double,const int*,int,const double*,int,
                       const double*,int,int,double,double*,double*,int);
__global__ void flare_batch_kernel(const double*s,int count,const double*origins,int rays,V direction,double plane,
                                  const int*paths,int paths_count,const double*barrel,int bcount,
                                  const double*models,int layers,int flags,double wavelength,double*out,double*events,int capacity,bool variable=false){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays*paths_count)return;
 int ray=i%rays;flare_transport(s,count,{origins[3*ray],origins[3*ray+1],origins[3*ray+2]},direction,plane,
       paths+9*(variable?i:i/rays),barrel,bcount,models,layers,flags,wavelength,out+11*i,
       flags&&capacity?events+(size_t)i*capacity*14:nullptr,capacity);
}
template<class Accum>__global__ void footprint_kernel(const double*r,int rays,const int*triangles,const double*areas,int triangle_count,int paths,
                                 Accum*out,int width,int height,double sw,double sh,double red,double green,double blue,
                                 const double*colored_maps=nullptr,const int*owners=nullptr){
 int triangle=blockIdx.x%triangle_count,path=blockIdx.x/triangle_count;if(path>=paths)return;
 const int*indices=triangles+triangle*3;const double*a=r+11*(path*rays+indices[0]),*b=r+11*(path*rays+indices[1]),*c=r+11*(path*rays+indices[2]);
 if(colored_maps){
  const double*rgb=colored_maps+35*(size_t)(owners[indices[0]]-1)+32;
  red=rgb[0];green=rgb[1];blue=rgb[2];
 }
 if(!a[8]||!b[8]||!c[8])return;
 double ax=(.5-a[0]/sw)*width,ay=(.5+a[1]/sh)*height,bx=(.5-b[0]/sw)*width,by=(.5+b[1]/sh)*height,cx=(.5-c[0]/sw)*width,cy=(.5+c[1]/sh)*height;
 if(!isfinite(ax+ay+bx+by+cx+cy))return;
 double det=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax),energy=areas[triangle]*(a[7]+b[7]+c[7])/3.;
 if constexpr(sizeof(Accum)==sizeof(float)){
  if(fabs(det)<1e-10){if(threadIdx.x==0){double px=(ax+bx+cx)/3,py=(ay+by+cy)/3;if(px>=0&&px<width&&py>=0&&py<height){int x=(int)floor(px),y=(int)floor(py);double v=energy*width*height/(sw*sh);atomicAdd(out+3*(y*width+x),(Accum)(v*red));atomicAdd(out+3*(y*width+x)+1,(Accum)(v*green));atomicAdd(out+3*(y*width+x)+2,(Accum)(v*blue));}}return;}
 }
 double lowx=fmin(ax,fmin(bx,cx)),highx=fmax(ax,fmax(bx,cx)),lowy=fmin(ay,fmin(by,cy)),highy=fmax(ay,fmax(by,cy));if(highx<0||lowx>=width||highy<0||lowy>=height)return;
 int xmin=(int)floor(fmax(0.,lowx)),xmax=(int)floor(fmin((double)width-1,highx));
 int ymin=(int)floor(fmax(0.,lowy)),ymax=(int)floor(fmin((double)height-1,highy));
 int extent=xmax-xmin+1;if(extent<=0||ymax<ymin)return;double density=fabs(det)<1e-10?0.:energy*2/fabs(det)*width*height/(sw*sh);
 if(xmin==xmax&&ymin==ymax&&ax>=xmin&&bx>=xmin&&cx>=xmin&&ax<=xmin+1&&bx<=xmin+1&&cx<=xmin+1&&ay>=ymin&&by>=ymin&&cy>=ymin&&ay<=ymin+1&&by<=ymin+1&&cy<=ymin+1){
  if(threadIdx.x==0){double v=energy*width*height/(sw*sh);atomicAdd(out+3*(ymin*width+xmin),(Accum)(v*red));atomicAdd(out+3*(ymin*width+xmin)+1,(Accum)(v*green));atomicAdd(out+3*(ymin*width+xmin)+2,(Accum)(v*blue));}return;
 }
 for(int pixel=threadIdx.x;pixel<extent*(ymax-ymin+1);pixel+=blockDim.x){int x=xmin+pixel%extent,y=ymin+pixel/extent;
   Accum v;
   if constexpr(sizeof(Accum)==sizeof(double)){
    v=fabs(det)<1e-10||a[7]!=b[7]||a[7]!=c[7]?
       areas[triangle]*width*height/(sw*sh)*triangle_box_launch_power(ax,ay,bx,by,cx,cy,x,x+1.,y,y+1.,a[7],b[7],c[7]):
       density*triangle_pixel_area(ax-xmin,ay-ymin,bx-xmin,by-ymin,cx-xmin,cy-ymin,x-xmin,y-ymin);
   }else{
    v=(float)density*triangle_pixel_area_fast((float)(ax-xmin),(float)(ay-ymin),(float)(bx-xmin),(float)(by-ymin),(float)(cx-xmin),(float)(cy-ymin),x-xmin,y-ymin);
   }
   if(v){if(red)atomicAdd(out+3*(y*width+x),(Accum)(v*red));if(green)atomicAdd(out+3*(y*width+x)+1,(Accum)(v*green));if(blue)atomicAdd(out+3*(y*width+x)+2,(Accum)(v*blue));}
 }
}
// Textured production raster: per (triangle, pixel) the exact RGB launch integral of the
// texture radiance times linear power (triangle_box_launch_texture), times the band colour.
// Textured footprints. Most triangles cover a few pixels: one thread per triangle loops its
// pixels (per_thread=true, boxes of at most TEXTURE_SMALL_PIXELS); larger boxes take a block of
// threads (per_thread=false). Each triangle is integrated by exactly one of the two launches.
#define TEXTURE_SMALL_PIXELS 16
template<bool per_thread>__global__ void footprint_texture_kernel(const double*r,const double*launch,const int*triangles,const double*areas,int triangle_count,
                                         double*out,int width,int height,double sw,double sh,double red,double green,double blue,LaunchTexture tex){
 int triangle=per_thread?blockIdx.x*blockDim.x+threadIdx.x:blockIdx.x;if(triangle>=triangle_count)return;
 const int*indices=triangles+triangle*3;const double*a=r+11*indices[0],*b=r+11*indices[1],*c=r+11*indices[2];
 if(!a[8]||!b[8]||!c[8])return;
 double ax=(.5-a[0]/sw)*width,ay=(.5+a[1]/sh)*height,bx=(.5-b[0]/sw)*width,by=(.5+b[1]/sh)*height,cx=(.5-c[0]/sw)*width,cy=(.5+c[1]/sh)*height;
 if(!isfinite(ax+ay+bx+by+cx+cy))return;
 double lowx=fmin(ax,fmin(bx,cx)),highx=fmax(ax,fmax(bx,cx)),lowy=fmin(ay,fmin(by,cy)),highy=fmax(ay,fmax(by,cy));if(highx<0||lowx>=width||highy<0||lowy>=height)return;
 int xmin=(int)floor(fmax(0.,lowx)),xmax=(int)floor(fmin((double)width-1,highx)),ymin=(int)floor(fmax(0.,lowy)),ymax=(int)floor(fmin((double)height-1,highy));
 int extent=xmax-xmin+1;if(extent<=0||ymax<ymin)return;
 long long box=(long long)extent*(ymax-ymin+1);if(per_thread!=(box<=TEXTURE_SMALL_PIXELS))return;
 const double*la=launch+3*indices[0],*lb=launch+3*indices[1],*lc=launch+3*indices[2];double scale=areas[triangle]*width*height/(sw*sh),rgb[3];
 for(int pixel=per_thread?0:threadIdx.x;pixel<box;pixel+=per_thread?1:blockDim.x){int x=xmin+pixel%extent,y=ymin+pixel/extent;
  triangle_box_launch_texture(ax,ay,bx,by,cx,cy,x,x+1.,y,y+1.,a[7],b[7],c[7],la,lb,lc,tex,rgb);
  if(rgb[0]||rgb[1]||rgb[2]){atomicAdd(out+3*(y*width+x),scale*rgb[0]*red);atomicAdd(out+3*(y*width+x)+1,scale*rgb[1]*green);atomicAdd(out+3*(y*width+x)+2,scale*rgb[2]*blue);}
 }
}
__global__ void precise_frame_read_kernel(const double*source,float*target,int n){int i=blockIdx.x*blockDim.x+threadIdx.x;if(i<n)target[i]=(float)source[i];}
__global__ void trace_kernel(const double*s,int count,const double*o,const double*d,double image,int gi,int gj,bool reverse,double*r,int rays,const double*barrel=nullptr,int barrel_count=0){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays)return;
 int path[2]={gj,gi};raytrace_path(s,count,{o[3*i],o[3*i+1],o[3*i+2]},unit({d[3*i],d[3*i+1],d[3*i+2]}),image,path,(!reverse&&gi>=0&&gj>=0)?2:0,reverse,r+9*i,nullptr,nullptr,true,barrel,barrel_count);
}
__global__ void path_kernel(const double*s,int count,const double*o,const double*d,double image,const int*path,int order,double*r,int rays,const double*barrel=nullptr,int barrel_count=0){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays)return;
 raytrace_path(s,count,{o[3*i],o[3*i+1],o[3*i+2]},unit({d[3*i],d[3*i+1],d[3*i+2]}),image,path,order,false,r+9*i,nullptr,nullptr,true,barrel,barrel_count);
}
HD inline unsigned hash32(unsigned x){x^=x>>16;x*=0x7feb352d;x^=x>>15;x*=0x846ca68b;x^=x>>16;return x;}
__global__ void render_kernel(const double*s,int count,float*out,int width,int height,double sensorz,double sw,double sh,double distance,int scene,unsigned sample,const float*chart=nullptr,int cw=0,int ch=0,double chartwidth=1200,int stop=-1,const double*barrel=nullptr,int barrel_count=0,int begin=0,int end=-1,const double*direct=nullptr,const double*angular=nullptr,bool generated=false,const double*proposal=nullptr,int bins=0,int radial=1,double bound=0,LightGrid grid={},int fields=1,const double*models=nullptr,int layers=0,int flags=0,double wavelength=0,double*events=nullptr,int capacity=0,const double*cones=nullptr){
 int idx=begin+blockIdx.x*blockDim.x+threadIdx.x;if(idx>=(end<0?width*height:end))return;int x=idx%width,y=idx/width;
 V o={(.5-(x+.5)/width)*sw,((y+.5)/height-.5)*sh,sensorz};double r[11];
 ImageSample sampled;V direction;int status=0;
 if(generated){
  sampled=cones?cone_sample(load_cone(cones,(size_t)width*height,idx,sensorz),idx,sw,sh,sample,proposal,bins,radial,fields):image_sample(idx,width,height,sw,sh,sensorz,vertex(s+(count-1)*SURFACE_STRIDE),bound,sample,proposal,bins,radial,fields);
  direction=sampled.direction;o=sampled.origin;
 }
 else if(direct)direction={direct[3*(idx-begin)],direct[3*(idx-begin)+1],direct[3*(idx-begin)+2]};
 else{
  // Legacy stop sampling only: aim at a point on the stop or rear surface.
  unsigned h=hash32(idx+sample*1234567);double u=(h&65535)/65536.,v=(h>>16)/65536.;double rad=s[(stop>=0?stop:count-1)*SURFACE_STRIDE+2]*sqrt(u),a=v*6.28318530718,sa,ca;sincos(a,&sa,&ca);
  V target=vertex(s+(count-1)*SURFACE_STRIDE)+rotate(s+(count-1)*SURFACE_STRIDE,{rad*ca,rad*sa,0});direction=unit(target-o);
  if(stop>=0)status=reverse_aim_status(s,count,stop,o,rad*ca,rad*sa,direction);
 }
 if(status){out[idx*3]=out[idx*3+1]=out[idx*3+2]=-status;return;}
 if(flags)flare_stream<true>(s,count,o,direction,NAN,nullptr,barrel,barrel_count,models,layers,flags,wavelength,r,true);
 else raytrace_path(s,count,o,direction,NAN,nullptr,0,true,r,nullptr,r+9,true,barrel,barrel_count);
 if(!r[8]){out[idx*3]=out[idx*3+1]=out[idx*3+2]=-r[9];return;}float red=0,green=0,blue=0;
 if(r[8]){
  V pos={r[0],r[1],r[2]},d={r[3],r[4],r[5]}; double t=(-distance-pos.z)/d.z;
  if(t>0||scene==2){double px=pos.x+t*d.x,py=pos.y+t*d.y;
   if(scene==0){
    red=green=blue=.025f;
    double u=px/chartwidth+.5,v=chart ? .5-py/(chartwidth*ch/cw) : 0;
    if(chart&&u>=0&&u<=1&&v>=0&&v<=1){
     // FP64 chart position; the float32 texels are blended in float32.
     double x=u*(cw-1),y=v*(ch-1);int x0=(int)x,y0=(int)y,x1=min(x0+1,cw-1),y1=min(y0+1,ch-1);float tx=(float)(x-x0),ty=(float)(y-y0);float c[3];
     for(int k=0;k<3;k++)c[k]=(chart[(y0*cw+x0)*3+k]*(1-tx)+chart[(y0*cw+x1)*3+k]*tx)*(1-ty)+(chart[(y1*cw+x0)*3+k]*(1-tx)+chart[(y1*cw+x1)*3+k]*tx)*ty;
     red=c[0];green=c[1];blue=c[2];
    }
    if(!chart){int grid=((int)floor(px/40)+(int)floor(py/40))&1;red=green=blue=grid?.75f:.04f;if(fabs(px)<3||fabs(py)<3){red=.1f;green=.7f;blue=.55f;}}
   }
   else if(scene==1){red=.02f;green=.03f;blue=.05f;for(int j=0;j<5;j++){double z=-distance*(.55+.25*j),tt=(z-pos.z)/d.z,xx=pos.x+tt*d.x-(j-2)*65,yy=pos.y+tt*d.y;if(fabs(xx)<22&&fabs(yy)<100){red=.2f+.15f*j;green=.7f-.09f*j;blue=.5f;}}}
   else {if(grid.data[12]<=0){grid.data[0]=grid.data[4]=grid.data[8]=1;grid.data[11]=-distance;grid.data[12]=4;grid.data[13]=80;}V color=grid_radiance(pos,d,grid);red=color.x;green=color.y;blue=color.z;}
   double index_ratio=s[(count-1)*SURFACE_STRIDE+11]/s[10],cz2=direction.z*direction.z;double w=r[7]*(generated?sampled.weight*(index_ratio*index_ratio):angular?angular[idx-begin]:cz2*cz2);red*=w;green*=w;blue*=w;
  }
 }
 out[idx*3]=red;out[idx*3+1]=green;out[idx*3+2]=blue;
}

// Per-owner reusable buffers. The Python owner serializes operations and close.
struct GPUContext {
 cudaStream_t stream=nullptr;
 GPUContext(bool interactive){int low=0,high=0;cudaDeviceGetStreamPriorityRange(&low,&high);if(cudaStreamCreateWithPriority(&stream,cudaStreamNonBlocking,interactive?high:low)!=cudaSuccess)stream=nullptr;}

 double*barrel=nullptr;size_t barrel_capacity=0;int barrel_count=0;std::vector<double>barrel_data;
 double *s=nullptr,*o=nullptr,*d=nullptr,*r=nullptr;float*f=nullptr;float*chart=nullptr;size_t chart_capacity=0;int cw=0,ch=0;int*path=nullptr;
 size_t sc=0,oc=0,dc=0,rc=0,fc=0,pc=0;std::vector<double> prescription;
 double*proposal=nullptr;size_t proposal_capacity=0;std::vector<double> proposal_data;
 double*models=nullptr,*events=nullptr,*transport=nullptr;size_t model_capacity=0,event_capacity=0,transport_capacity=0;std::vector<double>model_data;int model_flags=0,model_surfaces=0,model_layers=0,model_bands=1;double wavelength=0;
 // Wavelengths of the bands whose models gpu_context_band_physics uploaded.
 double*band_wl=nullptr;size_t band_wlc=0;int band_wl_count=0;
 size_t model_stride()const{return (size_t)model_surfaces*6+(size_t)model_layers*3+4;}
 bool banded_models(int bands,int count)const{return model_bands==bands&&band_wl_count==bands&&model_surfaces==count;}
 unsigned long long allocations=0,uploads=0;
 int*triangles=nullptr;size_t triangle_capacity=0;std::vector<int>triangle_data,flare_triangle_data,flare_paths;
 struct WitnessLayout {
  std::vector<double> origins;
  std::vector<int> triangles, leaves;
  double chord=0.;
 } witness_layout;
 std::vector<double>flare_origins,flare_areas;double*quad_o=nullptr;size_t quad_oc=0;std::vector<double>quad_origins;
 // Resident launch texture (textured object maps) and its row prefix moments; reused while
 // the uploaded texels are byte-identical.
 double*texture_rgb=nullptr,*texture_prefix=nullptr;size_t texture_rgb_capacity=0,texture_prefix_capacity=0;std::vector<double>texture_data;int texture_w=0,texture_h=0;
 double*flare_o=nullptr,*flare_a=nullptr;int*flare_nodes=nullptr,*flare_tri=nullptr;
 size_t flare_oc=0,flare_ac=0,flare_nc=0,flare_tc=0;int frame_width=0,frame_height=0;
 struct PreciseFrame{double*data=nullptr;size_t capacity=0;bool active=false;~PreciseFrame(){cudaFree(data);}}precise;
 float*image_accum=nullptr;unsigned long long*image_status=nullptr;size_t image_ac=0,image_dc=0;int image_width=0,image_height=0;
 double*fast_models=nullptr;size_t fast_capacity=0;std::vector<double>fast_data;
 double*bokeh_exit=nullptr,*bokeh_params=nullptr;size_t bokeh_capacity=0,bokeh_pc=0;std::vector<double>bokeh_data,bokeh_parameter_data;
 double*cal_edges=nullptr;int*cal_valid=nullptr;unsigned long long*cal_counts=nullptr;size_t cal_ec=0,cal_vc=0,cal_cc=0;
 // Per-condition indices and parameters of multi-condition aiming launches.
 int*aim_index=nullptr;double*aim_params=nullptr;size_t aim_ic=0,aim_pc=0;
 FlareDagPlan dag_plan;unsigned char*dag_states=nullptr;size_t dag_capacity=0;
 int*dag_nodes=nullptr,*dag_leaves=nullptr;size_t dag_nc=0,dag_lc=0;std::vector<int>dag_node_data,dag_leaf_data;
 double*dag_args=nullptr;std::vector<double>dag_parameters;size_t dag_ac=0;cudaGraph_t dag_graph=nullptr;cudaGraphExec_t dag_exec=nullptr;
 std::vector<uintptr_t>dag_signature;int transport_mode=2;bool dag_used=false,dag_fallback=false;
 std::map<std::vector<int>,FlareDagPlan>dag_plans;
 std::map<std::vector<uintptr_t>,std::pair<cudaGraph_t,cudaGraphExec_t>>dag_graphs;
 LightGrid grid={};
 FootprintRecord*footprints=nullptr;size_t footprints_capacity=0;int*tile_counts=nullptr,*tile_members=nullptr;size_t tile_counts_capacity=0,tile_members_capacity=0;double*tile_constants=nullptr;size_t tile_constants_capacity=0;
 int multiprocessors=0;
 int dag_threads(long long work){
  // Small DAG levels spread over at least twice the SM count: FP64 units per
  // SM are few on consumer parts, so packing a level into a few 128-thread
  // blocks leaves most SMs idle. Per-thread work is unchanged.
  if(!multiprocessors){int device=0;if(cudaGetDevice(&device)!=cudaSuccess||cudaDeviceGetAttribute(&multiprocessors,cudaDevAttrMultiProcessorCount,device)!=cudaSuccess||multiprocessors<1)multiprocessors=1;}
  int threads=128;while(threads>32&&work<(long long)threads*2*multiprocessors)threads/=2;return threads;
 }
 unsigned long long*tile_counters=nullptr;size_t tile_counters_capacity=0;int*scatter_list=nullptr;size_t scatter_capacity=0;int raster_mode=2,last_tiles=0,last_footprints=0;bool tile_allocation_fallback=false;
 unsigned long long*csr_counts=nullptr,*csr_offsets=nullptr,*csr_cursors=nullptr;size_t csr_cc=0,csr_oc=0,csr_uc=0;
 unsigned*csr_active=nullptr;int*csr_occupied=nullptr;size_t csr_ac=0,csr_qc=0;unsigned char*csr_temp=nullptr;size_t csr_tc=0;
 // Deferred flare summaries: one row of 26 values per path and wavelength,
 // read once per frame. Each deferred call records three timing events.
 // Per-pixel pupil cones of the current sampled Reference render, and their key.
 double*cones=nullptr;size_t cones_capacity=0;std::vector<double>cone_key;
 double*flare_rows=nullptr;size_t flare_rows_capacity=0;int flare_rows_count=0,flare_rows_limit=0;std::vector<cudaEvent_t>deferred_events;int deferred_calls=0;
 size_t peak_bytes=0;void*pinned=nullptr;size_t pinned_capacity=0;cudaEvent_t begin_event=nullptr,end_event=nullptr,trace_event=nullptr,raster_event=nullptr;float last_elapsed_ms=0,last_trace_ms=0,last_raster_ms=0,last_download_ms=0;
 size_t bytes()const{return precise.capacity*sizeof(double)+8*(cal_ec+cal_cc+aim_pc)+4*(cal_vc+aim_ic)+csr_tc+4*(csr_ac+csr_qc)+8*(csr_cc+csr_oc+csr_uc)+dag_capacity+sizeof(double)*(sc+oc+dc+rc+barrel_capacity+proposal_capacity+model_capacity+event_capacity+transport_capacity+flare_rows_capacity+cones_capacity+quad_oc+band_wlc+fast_capacity+flare_oc+flare_ac+bokeh_capacity+bokeh_pc+dag_ac)+sizeof(float)*(fc+chart_capacity+image_ac)+sizeof(unsigned long long)*(image_dc+tile_counters_capacity)+sizeof(int)*(pc+triangle_capacity+flare_nc+flare_tc+tile_counts_capacity+tile_members_capacity+dag_nc+dag_lc)+sizeof(FootprintRecord)*footprints_capacity+sizeof(double)*tile_constants_capacity+sizeof(int)*scatter_capacity;}
 ~GPUContext(){if(stream)cudaStreamSynchronize(stream);cudaFree(texture_rgb);cudaFree(texture_prefix);cudaFree(cones);cudaFree(quad_o);cudaFree(band_wl);cudaFree(flare_rows);for(auto event:deferred_events)cudaEventDestroy(event);cudaFree(cal_edges);cudaFree(cal_valid);cudaFree(cal_counts);cudaFree(aim_index);cudaFree(aim_params);cudaFree(csr_counts);cudaFree(csr_offsets);cudaFree(csr_cursors);cudaFree(csr_active);cudaFree(csr_occupied);cudaFree(csr_temp);for(auto&entry:dag_graphs){cudaGraphExecDestroy(entry.second.second);cudaGraphDestroy(entry.second.first);}if(dag_exec)cudaGraphExecDestroy(dag_exec);if(dag_graph)cudaGraphDestroy(dag_graph);cudaFree(dag_states);cudaFree(dag_nodes);cudaFree(dag_leaves);cudaFree(dag_args);cudaFree(bokeh_exit);cudaFree(bokeh_params);cudaFree(footprints);cudaFree(tile_counts);cudaFree(tile_members);cudaFree(tile_constants);cudaFree(tile_counters);cudaFree(scatter_list);cudaFree(image_accum);cudaFree(image_status);cudaFree(flare_o);cudaFree(flare_a);cudaFree(flare_nodes);cudaFree(flare_tri);cudaFree(fast_models);cudaFree(triangles);cudaFree(barrel);cudaFree(s);cudaFree(o);cudaFree(d);cudaFree(r);cudaFree(f);cudaFree(path);cudaFree(chart);cudaFree(proposal);cudaFree(models);cudaFree(events);cudaFree(transport);cudaFreeHost(pinned);if(begin_event)cudaEventDestroy(begin_event);if(end_event)cudaEventDestroy(end_event);if(trace_event)cudaEventDestroy(trace_event);if(raster_event)cudaEventDestroy(raster_event);if(stream)cudaStreamDestroy(stream);}
 // Frees a buffer that grew past `before` in a call that then steps aside, so
 // the per-band path it leaves the work to has the memory back.
 template<class T>void release_growth(T*&pointer,size_t&capacity,size_t before){if(capacity>before){cudaFree(pointer);pointer=nullptr;capacity=0;}}
 void release_cones(){if(cones){cudaFree(cones);cones=nullptr;cones_capacity=0;}cone_key.clear();}
 // The Reference cone cache is optional: a required buffer that does not fit
 // releases it and tries again. exact allocates no growth margin.
 template<class T>cudaError_t reserve(T*&pointer,size_t&capacity,size_t size,bool exact=false){
  if(size<=capacity)return cudaSuccess;
  auto e=allocate(pointer,capacity,size,exact);
  if(e!=cudaErrorMemoryAllocation||!cones||(const void*)&pointer==(const void*)&cones)return e;
  cudaGetLastError();release_cones();return allocate(pointer,capacity,size,exact);
 }
 template<class T>cudaError_t allocate(T*&pointer,size_t&capacity,size_t size,bool exact){
  // 512 MiB per session, leaving 64 MiB free for the driver and interactive jobs.
  size_t remaining=512ull*1024*1024-bytes();if(size>(remaining/sizeof(T)))return cudaErrorMemoryAllocation;
  size_t free=0,total=0;auto e=cudaMemGetInfo(&free,&total);if(e!=cudaSuccess)return e;if(size>free/sizeof(T)||free-size*sizeof(T)<64ull*1024*1024)return cudaErrorMemoryAllocation;
  size_t grown=exact?size:std::max(size,capacity+capacity/2);
  if(grown>size&&(grown>remaining/sizeof(T)||grown>free/sizeof(T)||free-grown*sizeof(T)<64ull*1024*1024))grown=size;
  T*next=nullptr;e=cudaMalloc(&next,grown*sizeof(T));if(e!=cudaSuccess)return e;cudaFree(pointer);pointer=next;capacity=grown;allocations++;peak_bytes=std::max(peak_bytes,bytes());return cudaSuccess;
 }
 template<bool Weighted>cudaError_t trace_dag(int count,int rays,const double*direction,double plane,const int*paths,int paths_count,int bands=1,const double*wavelengths=nullptr,double*output=nullptr){
  // bands>1 traces every band in the same level launches (gridDim.y=bands) from
  // band-major surfaces at s, writing band-major results at r.
  std::vector<int>key(paths,paths+9*paths_count);key.push_back(count);auto found=dag_plans.find(key);
  if(found==dag_plans.end()){FlareDagPlan plan;if(!plan.build(paths,paths_count,count))return cudaErrorInvalidValue;if(dag_plans.size()>=8)dag_plans.clear();found=dag_plans.emplace(key,std::move(plan)).first;}
  const FlareDagPlan&plan=found->second;dag_plan=plan;
  size_t stride=(size_t)plan.maximum*rays*sizeof(FlareState<Weighted>)*bands;cudaError_t e=reserve(dag_states,dag_capacity,stride*2);
  if(e==cudaSuccess)e=cached(dag_nodes,dag_nc,dag_node_data,plan.nodes.data(),plan.nodes.size());
  if(e==cudaSuccess)e=cached(dag_leaves,dag_lc,dag_leaf_data,plan.leaves.data(),plan.leaves.size());
  if(e==cudaSuccess)e=reserve(dag_args,dag_ac,(size_t)5*bands);if(e!=cudaSuccess)return e;
  dag_parameters.assign((size_t)5*bands,0.);
  for(int band=0;band<bands;band++){double*a=dag_parameters.data()+5*band;for(int k=0;k<3;k++)a[k]=direction[k];a[3]=plane;a[4]=wavelengths?wavelengths[band]:wavelength;}
  e=cudaMemcpyAsync(dag_args,dag_parameters.data(),dag_parameters.size()*sizeof(double),cudaMemcpyHostToDevice,stream);if(e!=cudaSuccess)return e;
  double*target=output?output:r;
  std::vector<uintptr_t>signature={(uintptr_t)s,(uintptr_t)flare_o,(uintptr_t)target,(uintptr_t)dag_states,(uintptr_t)dag_nodes,(uintptr_t)dag_leaves,(uintptr_t)dag_args,(uintptr_t)barrel,(uintptr_t)models,(uintptr_t)count,(uintptr_t)rays,(uintptr_t)barrel_count,(uintptr_t)model_layers,(uintptr_t)model_flags,(uintptr_t)bands,(uintptr_t)paths_count,(uintptr_t)model_bands};
  for(int width:plan.widths)signature.push_back(width);
  auto graph=dag_graphs.find(signature);
  if(graph==dag_graphs.end()){
   if(dag_graphs.size()>=8){for(auto&entry:dag_graphs){cudaGraphExecDestroy(entry.second.second);cudaGraphDestroy(entry.second.first);}dag_graphs.clear();}
   cudaGraph_t captured=nullptr;cudaGraphExec_t executable=nullptr;e=cudaStreamBeginCapture(stream,cudaStreamCaptureModeThreadLocal);if(e!=cudaSuccess)return e;
   for(size_t level=0;level<plan.widths.size();level++){
    auto*after=reinterpret_cast<FlareState<Weighted>*>(dag_states+(level%2)*stride);auto*before=reinterpret_cast<FlareState<Weighted>*>(dag_states+((level+1)%2)*stride);
    long long work=(long long)rays*plan.widths[level];int threads=dag_threads(work*bands);dim3 grid((unsigned)((work+threads-1)/threads),(unsigned)bands);
    flare_dag_kernel<Weighted><<<grid,threads,0,stream>>>(s,count,flare_o,rays,dag_args,dag_nodes+8*plan.offsets[level],plan.widths[level],dag_leaves,before,after,barrel,barrel_count,models,model_layers,model_flags,target,(size_t)plan.maximum*rays,(size_t)paths_count*rays*11,bands>1&&model_bands==bands?(size_t)model_surfaces*6+(size_t)model_layers*3+4:0);
   }
   e=cudaStreamEndCapture(stream,&captured);if(e!=cudaSuccess)return e;e=cudaGraphInstantiate(&executable,captured,nullptr,nullptr,0);
   if(e!=cudaSuccess){cudaGraphDestroy(captured);return e;}graph=dag_graphs.emplace(signature,std::make_pair(captured,executable)).first;
  }
  dag_used=true;return cudaGraphLaunch(graph->second.second,stream);
 }
 cudaError_t raster_precise(const double*results,int rays,const int*indices,const double*areas,int triangles,
                           int width,int height,double sw,double sh,const double*color,const double*colored_maps=nullptr){
  last_tiles=0;last_footprints=triangles;tile_allocation_fallback=false;
  if(!triangles)return cudaSuccess;
  footprint_kernel<double><<<triangles,64,0,stream>>>(results,rays,indices,areas,triangles,1,precise.data,width,height,sw,sh,color[0],color[1],color[2],colored_maps,cal_valid);return cudaGetLastError();
 }
 template<class T>cudaError_t cached(T*&pointer,size_t&capacity,std::vector<T>&saved,const T*source,size_t size){
  auto e=reserve(pointer,capacity,size);if(e!=cudaSuccess)return e;
  if(saved.size()!=size||memcmp(saved.data(),source,size*sizeof(T))){
   saved.assign(source,source+size);return cudaMemcpyAsync(pointer,saved.data(),size*sizeof(T),cudaMemcpyHostToDevice,stream);
  }return cudaSuccess;
 }
 cudaError_t raster(const double*results,int rays,const int*indices,const double*areas,int triangle_count,int paths,float*out,int width,int height,double sw,double sh,const double*color){
  if((long long)triangle_count*paths>INT_MAX)return cudaErrorInvalidValue;
  int total=triangle_count*paths,columns=(width+FOOTPRINT_TILE-1)/FOOTPRINT_TILE;size_t tiles=(size_t)columns*((height+FOOTPRINT_TILE-1)/FOOTPRINT_TILE);last_tiles=0;last_footprints=total;tile_allocation_fallback=false;
  // Fully rejected or unknown area maps can have no retained footprints. The
  // caller still clears/keeps its frame and reports the optical outcomes; CUDA
  // must not launch a zero-block raster kernel for this valid empty geometry.
  if(!total)return cudaSuccess;
  if(raster_mode==2&&tiles<=INT_MAX){
   size_t capacity=std::min((size_t)8*1024*1024,std::max((size_t)65536,(size_t)total*8)),temporary=0;
   auto e=reserve(footprints,footprints_capacity,total);
   if(e==cudaSuccess)e=reserve(csr_counts,csr_cc,tiles);if(e==cudaSuccess)e=reserve(csr_offsets,csr_oc,tiles);
   if(e==cudaSuccess)e=reserve(csr_cursors,csr_uc,tiles);if(e==cudaSuccess)e=reserve(csr_active,csr_ac,1);
   if(e==cudaSuccess)e=reserve(csr_occupied,csr_qc,tiles);if(e==cudaSuccess)e=reserve(tile_members,tile_members_capacity,capacity);
   if(e==cudaSuccess)e=reserve(tile_counters,tile_counters_capacity,5);
   if(e==cudaSuccess)e=reserve(scatter_list,scatter_capacity,(size_t)total+1);
   if(e==cudaSuccess)e=cub::DeviceScan::ExclusiveSum(nullptr,temporary,csr_counts,csr_offsets,(int)tiles,stream);
   if(e==cudaSuccess)e=reserve(csr_temp,csr_tc,temporary);
   if(e==cudaSuccess){
    e=cudaMemsetAsync(csr_counts,0,tiles*8,stream);if(e!=cudaSuccess)return e;e=cudaMemsetAsync(csr_cursors,0,tiles*8,stream);if(e!=cudaSuccess)return e;
    e=cudaMemsetAsync(csr_active,0,sizeof(unsigned),stream);if(e!=cudaSuccess)return e;e=cudaMemsetAsync(tile_counters,0,5*8,stream);if(e!=cudaSuccess)return e;
    e=cudaMemsetAsync(scatter_list,0,sizeof(int),stream);if(e!=cudaSuccess)return e;
    footprint_prepare<<<(total+127)/128,128,0,stream>>>(results,rays,indices,areas,triangle_count,total,footprints,width,height,sw,sh,tile_counters,scatter_list);
    footprint_count<<<(total+127)/128,128,0,stream>>>(footprints,total,csr_counts,columns,width,height);
    e=cub::DeviceScan::ExclusiveSum(csr_temp,temporary,csr_counts,csr_offsets,(int)tiles,stream);if(e!=cudaSuccess)return e;
    footprint_compact<<<((int)tiles+255)/256,256,0,stream>>>(csr_counts,csr_offsets,(int)tiles,csr_active,csr_occupied,tile_members,capacity);
    footprint_fill<<<(total+127)/128,128,0,stream>>>(footprints,total,csr_counts,csr_offsets,csr_cursors,tile_members,capacity,columns,width,height,tile_counters,scatter_list);
    footprint_scatter<<<std::min(total,FOOTPRINT_SCATTER_BLOCKS),64,0,stream>>>(footprints,scatter_list,out,width,color[0],color[1],color[2]);
    footprint_active_tiles<<<std::min((int)tiles,512),64,0,stream>>>(footprints,csr_counts,csr_offsets,tile_members,csr_active,csr_occupied,out,columns,width,height,color[0],color[1],color[2]);
    last_tiles=(int)tiles;return cudaGetLastError();
   }tile_allocation_fallback=true;
  }
  if(raster_mode&&tiles<=INT_MAX){
   auto e=reserve(footprints,footprints_capacity,total);
   if(e==cudaSuccess)e=reserve(tile_counts,tile_counts_capacity,tiles);
   if(e==cudaSuccess)e=reserve(tile_constants,tile_constants_capacity,tiles);
   if(e==cudaSuccess)e=reserve(tile_members,tile_members_capacity,tiles*FOOTPRINT_LIST);
   if(e==cudaSuccess)e=reserve(tile_counters,tile_counters_capacity,5);
   if(e==cudaSuccess)e=reserve(scatter_list,scatter_capacity,(size_t)total+1);
   if(e==cudaSuccess){
    e=cudaMemsetAsync(tile_counts,0,tiles*sizeof(int),stream);if(e!=cudaSuccess)return e;
    e=cudaMemsetAsync(tile_constants,0,tiles*sizeof(double),stream);if(e!=cudaSuccess)return e;
    e=cudaMemsetAsync(tile_counters,0,5*sizeof(unsigned long long),stream);if(e!=cudaSuccess)return e;
    e=cudaMemsetAsync(scatter_list,0,sizeof(int),stream);if(e!=cudaSuccess)return e;
    footprint_prepare<<<(total+127)/128,128,0,stream>>>(results,rays,indices,areas,triangle_count,total,footprints,width,height,sw,sh,tile_counters,scatter_list);
    footprint_bin<<<(total+127)/128,128,0,stream>>>(footprints,total,tile_counts,tile_members,tile_constants,columns,width,height,tile_counters,scatter_list);
    footprint_scatter<<<std::min(total,FOOTPRINT_SCATTER_BLOCKS),64,0,stream>>>(footprints,scatter_list,out,width,color[0],color[1],color[2]);
    footprint_tiles<<<(int)tiles,FOOTPRINT_TILE*FOOTPRINT_TILE,0,stream>>>(footprints,tile_counts,tile_members,tile_constants,out,columns,width,height,color[0],color[1],color[2]);
    last_tiles=(int)tiles;return cudaGetLastError();
   }
   // Allocation fails before emitting any pixels. Retain every footprint with
   // the existing bounded scatter kernel, without partial/double accumulation.
   tile_allocation_fallback=true;
  }
  footprint_kernel<float><<<total,64,0,stream>>>(results,rays,indices,areas,triangle_count,paths,out,width,height,sw,sh,color[0],color[1],color[2]);return cudaGetLastError();
 }
 cudaError_t start_timing(){
  if(!begin_event){auto e=cudaEventCreate(&begin_event);if(e!=cudaSuccess)return e;}
  if(!end_event){auto e=cudaEventCreate(&end_event);if(e!=cudaSuccess)return e;}
  return cudaEventRecord(begin_event,stream);
 }
 cudaError_t surfaces(const double*source,int count){
  if(!source||count<1||count>INT_MAX/SURFACE_STRIDE)return cudaErrorInvalidValue;
  auto timing=start_timing();if(timing!=cudaSuccess)return timing;
  size_t size=(size_t)count*SURFACE_STRIDE;auto e=reserve(s,sc,size);if(e!=cudaSuccess)return e;
  if(prescription.size()!=size||std::memcmp(prescription.data(),source,size*sizeof(double))){
   e=cudaMemcpyAsync(s,source,size*sizeof(double),cudaMemcpyHostToDevice,stream);if(e!=cudaSuccess)return e;
   prescription.assign(source,source+size);uploads++;
  }return cudaSuccess;
 }
 cudaError_t download(void*target,const void*source,size_t size){
  const size_t chunk=64ull*1024*1024;
  if(size>chunk){
   // Large frames (beyond about 5.6 MP RGB) stream through the staging buffer.
   for(size_t offset=0;offset<size;offset+=chunk){auto e=download((char*)target+offset,(const char*)source+offset,std::min(chunk,size-offset));if(e!=cudaSuccess)return e;}
   return cudaSuccess;
  }
  if(size>pinned_capacity){void*next=nullptr;auto e=cudaHostAlloc(&next,size,cudaHostAllocDefault);if(e!=cudaSuccess)return e;cudaFreeHost(pinned);pinned=next;pinned_capacity=size;}
  auto e=cudaMemcpyAsync(pinned,source,size,cudaMemcpyDeviceToHost,stream);if(e!=cudaSuccess)return e;if(end_event)cudaEventRecord(end_event,stream);e=cudaStreamSynchronize(stream);if(e!=cudaSuccess)return e;
  if(begin_event&&end_event)cudaEventElapsedTime(&last_elapsed_ms,begin_event,end_event);memcpy(target,pinned,size);return cudaSuccess;
 }
};
static OwnedHandles<GPUContext>gpu_sessions;
extern "C" __declspec(dllexport) void* gpu_context_create(int interactive){try{if(cudaFree(0)!=cudaSuccess)return nullptr;auto c=std::make_shared<GPUContext>(interactive!=0);if(!c->stream)return nullptr;return gpu_sessions.add(std::move(c));}catch(...){return nullptr;}}
extern "C" __declspec(dllexport) void gpu_context_destroy(void*ptr){gpu_sessions.close(ptr);}
extern "C" __declspec(dllexport) void gpu_context_stats(void*ptr,unsigned long long*out){auto c=gpu_sessions.get(ptr);if(out){out[0]=c?c->allocations:0;out[1]=c?c->uploads:0;}}
extern "C" __declspec(dllexport) int gpu_context_telemetry(void*ptr,double*out){auto c=gpu_sessions.get(ptr);if(!c||!out)return (int)cudaErrorInvalidResourceHandle;out[0]=(double)c->bytes();out[1]=(double)c->peak_bytes;out[2]=(double)c->pinned_capacity;out[3]=c->last_elapsed_ms;out[4]=c->last_trace_ms;out[5]=c->last_raster_ms;out[6]=c->last_download_ms;return 0;}
extern "C" __declspec(dllexport) int gpu_context_raster_mode(void*ptr,int mode){auto c=gpu_sessions.get(ptr);if(!c||mode<0||mode>2)return (int)cudaErrorInvalidValue;c->raster_mode=mode;return 0;}
extern "C" __declspec(dllexport) int gpu_context_transport_mode(void*ptr,int mode){auto c=gpu_sessions.get(ptr);if(!c||mode<0||mode>2)return (int)cudaErrorInvalidValue;c->transport_mode=mode;return 0;}
extern "C" __declspec(dllexport) int gpu_context_transport_stats(void*ptr,double*out){auto c=gpu_sessions.get(ptr);if(!c||!out)return (int)cudaErrorInvalidValue;out[0]=c->dag_used;out[1]=c->dag_fallback;out[2]=c->dag_plan.nodes.size()/8;out[3]=c->dag_plan.unshared;out[4]=c->dag_graphs.size();out[5]=c->event_capacity*sizeof(double);return 0;}
extern "C" __declspec(dllexport) int gpu_context_tile_stats(void*ptr,double*out){
 auto c=gpu_sessions.get(ptr);if(!c||!out)return (int)cudaErrorInvalidValue;unsigned long long counts[5]={};
 if(c->last_tiles){auto e=cudaMemcpyAsync(counts,c->tile_counters,5*sizeof(unsigned long long),cudaMemcpyDeviceToHost,c->stream);if(e!=cudaSuccess)return (int)e;e=cudaStreamSynchronize(c->stream);if(e!=cudaSuccess)return (int)e;}
 for(int i=0;i<5;i++)out[i]=(double)counts[i];out[5]=c->last_tiles;out[6]=c->raster_mode==2&&!c->tile_allocation_fallback?c->tile_members_capacity:FOOTPRINT_LIST;out[7]=c->tile_allocation_fallback?1.:0.;return 0;
}
extern "C" __declspec(dllexport) int gpu_context_grid(void*ptr,const double*data){auto c=gpu_sessions.get(ptr);if(!c||!data)return (int)cudaErrorInvalidResourceHandle;for(int i=0;i<14;i++)if(!isfinite(data[i]))return (int)cudaErrorInvalidValue;std::copy(data,data+14,c->grid.data);return 0;}
extern "C" __declspec(dllexport) int trace_context_gpu(void*ptr,const double*s,int count,const double*o,const double*d,double image,int gi,int gj,int reverse,const int*path,int order,double*out,int rays){
 if(!ptr||count<1||count>INT_MAX/SURFACE_STRIDE||rays<0||rays>INT_MAX/9||order<0||order>8||order%2)return (int)cudaErrorInvalidValue;
 if(!rays)return 0;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 #define REQUIRE(call) if((e=(call))!=cudaSuccess){cudaStreamSynchronize(c->stream);return (int)e;}
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*3));REQUIRE(c->reserve(c->d,c->dc,(size_t)rays*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*9));
 REQUIRE(cudaMemcpyAsync(c->o,o,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,d,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 if(order){REQUIRE(c->reserve(c->path,c->pc,8));REQUIRE(cudaMemcpyAsync(c->path,path,order*sizeof(int),cudaMemcpyHostToDevice,c->stream));path_kernel<<<(rays+255)/256,256,0,c->stream>>>(c->s,count,c->o,c->d,image,c->path,order,c->r,rays,c->barrel,c->barrel_count);}
 else trace_kernel<<<(rays+255)/256,256,0,c->stream>>>(c->s,count,c->o,c->d,image,gi,gj,reverse!=0,c->r,rays,c->barrel,c->barrel_count);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*9*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int render_context_gpu(void*ptr,const double*s,int count,float*out,int width,int height,double sensorz,double sw,double sh,double distance,int scene,unsigned sample,int stop){
 if(!ptr||count<1||count>INT_MAX/SURFACE_STRIDE||width<1||height<1||(long long)width*height>INT_MAX/3)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;int pixels=width*height;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->f,c->fc,(size_t)pixels*3));
 render_kernel<<<(pixels+255)/256,256,0,c->stream>>>(c->s,count,c->f,width,height,sensorz,sw,sh,distance,scene,sample,nullptr,0,0,1200,stop);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->f,(size_t)pixels*3*sizeof(float)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}

extern "C" __declspec(dllexport) int gpu_context_chart(void*ptr,const float*data,int width,int height){
 if(!ptr||!data||width<1||height<1||(long long)width*height>INT_MAX/3)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->reserve(c->chart,c->chart_capacity,(size_t)width*height*3));
 REQUIRE(cudaMemcpyAsync(c->chart,data,(size_t)width*height*3*sizeof(float),cudaMemcpyHostToDevice,c->stream));c->cw=width;c->ch=height;REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int render_chart_context_gpu(void*ptr,const double*s,int count,float*out,int width,int height,double sensorz,double sw,double sh,double distance,unsigned sample,double chartwidth,int stop){
 if(!ptr||!s||!out||count<1||count>INT_MAX/SURFACE_STRIDE||width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(chartwidth)||chartwidth<=0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;if(!c->chart)return (int)cudaErrorInvalidValue;cudaError_t e;int n=width*height;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->f,c->fc,(size_t)n*3));
 render_kernel<<<(n+255)/256,256,0,c->stream>>>(c->s,count,c->f,width,height,sensorz,sw,sh,distance,0,sample,c->chart,c->cw,c->ch,chartwidth,stop);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->f,(size_t)n*3*sizeof(float)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}

extern "C" __declspec(dllexport) int optical_abi_version(){return OPTICAL_ABI_VERSION;}
extern "C" __declspec(dllexport) int production_frame_precision_gpu(){return 64;}
extern "C" __declspec(dllexport) int production_raster_version_gpu(){return 2;}
// Scene descriptors accepted by the area-map exports: 1 camera nodes (role 2, masks 0..2),
// 2 adds mask kind 3 (plane reach only) and textured object maps (area_maps_textured_context_gpu),
// whose maps may have stride 64 with opaque occluder rectangles (m[32], m[33..62]).
extern "C" __declspec(dllexport) int scene_descriptor_version_gpu(){return 2;}
// Layout signature checked against the CPU engine: ABI, surface stride and
// the sizes of structures shared between Python, CPU and CUDA code.
extern "C" __declspec(dllexport) int optical_layout_signature(int*out,int count){
 if(!out||count<4)return (int)cudaErrorInvalidValue;out[0]=OPTICAL_ABI_VERSION;out[1]=SURFACE_STRIDE;out[2]=(int)sizeof(FootprintRecord);out[3]=(int)sizeof(V);return 0;}
// Reports cudaErrorNoKernelImageForDevice before any work when this GPU's
// architecture was not compiled in (for example a newer GPU without PTX JIT).
extern "C" __declspec(dllexport) int gpu_kernel_image_status(){cudaFuncAttributes attributes;auto e=cudaFuncGetAttributes(&attributes,footprint_tiles);cudaGetLastError();return (int)e;}
extern "C" __declspec(dllexport) int render_direct_tile_context_gpu(void*ptr,const double*s,int count,const double*d,const double*weights,float*out,int width,int height,double sensorz,double sw,double sh,double distance,int scene,double chartwidth,int begin,int end){
 if(!ptr||count<1||count>INT_MAX/SURFACE_STRIDE||width<1||height<1||(long long)width*height>INT_MAX/3||begin<0||end<=begin||end>width*height)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;int rays=end-begin;REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));REQUIRE(c->reserve(c->d,c->dc,(size_t)rays*3));REQUIRE(c->reserve(c->r,c->rc,rays));
 REQUIRE(cudaMemcpyAsync(c->d,d,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->r,weights,(size_t)rays*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 if(scene==0&&!c->chart)return (int)cudaErrorInvalidValue;
 render_kernel<<<(rays+127)/128,128,0,c->stream>>>(c->s,count,c->f,width,height,sensorz,sw,sh,distance,scene,0,scene==0?c->chart:nullptr,c->cw,c->ch,chartwidth,-1,c->barrel,c->barrel_count,begin,end,c->d,c->r,false,nullptr,0,1,0,c->grid);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out+begin*3,c->f+begin*3,(size_t)rays*3*sizeof(float)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int gpu_context_barrel(void*ptr,const double*data,int count){
 if(!ptr||count<0||count>INT_MAX/4)return (int)cudaErrorInvalidValue;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 if(!count){c->barrel_count=0;return 0;}
 REQUIRE(c->reserve(c->barrel,c->barrel_capacity,(size_t)count*4));
 if(c->barrel_data.size()!=(size_t)count*4||std::memcmp(c->barrel_data.data(),data,(size_t)count*4*sizeof(double))){
  REQUIRE(cudaMemcpyAsync(c->barrel,data,(size_t)count*4*sizeof(double),cudaMemcpyHostToDevice,c->stream));c->barrel_data.assign(data,data+count*4);
  REQUIRE(cudaStreamSynchronize(c->stream));
 }c->barrel_count=count;return 0;
}
__global__ void pixel_cone_kernel(int width,int height,double sw,double sh,double plane,V center,double radius,double*cones){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=width*height)return;store_cone(pixel_cone(i,width,height,sw,sh,plane,center,radius),cones,(size_t)width*height,i);
}
extern "C" __declspec(dllexport) int render_sampled_tile_context_gpu(void*ptr,const double*s,int count,const double*proposal,int bins,int radial,int fields,double bound,float*out,int width,int height,double sensorz,double sw,double sh,double distance,int scene,unsigned sample,double chartwidth,int begin,int end){
 if(!ptr||count<1||width<1||height<1||(long long)width*height>INT_MAX/3||begin<0||end<=begin||end>width*height||bins<0||bins>65536||(fields!=1&&fields!=117)||radial<1||(bins&&bins%radial))return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));
 // A null proposal reuses the one the previous tile of the same sample passed,
 // while the caller holds the context; it must have the same size.
 if(bins&&!proposal){if(c->proposal_data.size()!=(size_t)bins*2*fields)return (int)cudaErrorInvalidValue;}
 else if(bins){REQUIRE(c->reserve(c->proposal,c->proposal_capacity,(size_t)bins*2*fields));
  if(c->proposal_data.size()!=(size_t)bins*2*fields||std::memcmp(c->proposal_data.data(),proposal,(size_t)bins*2*fields*sizeof(double))){REQUIRE(cudaMemcpyAsync(c->proposal,proposal,(size_t)bins*2*fields*sizeof(double),cudaMemcpyHostToDevice,c->stream));c->proposal_data.assign(proposal,proposal+(size_t)bins*2*fields);}
 }
 int capacity=0;if(c->model_flags&&c->model_surfaces!=count)return (int)cudaErrorInvalidValue;
 if(scene==0&&!c->chart)return (int)cudaErrorInvalidValue;
 // Pixel cones depend only on the image grid, the sensor and the pupil bound, so
 // they are computed once per render (up to 128 MiB) and reused by every sample
 // and band; larger images compute them per sample as before.
 const double*cones=nullptr;size_t pixels=(size_t)width*height;
 if(pixels*PIXEL_CONE_VALUES*sizeof(double)<=(128ull<<20)){
  V center=vertex(s+(count-1)*SURFACE_STRIDE);std::vector<double>key={(double)width,(double)height,sw,sh,sensorz,center.x,center.y,center.z,bound};
  if(key!=c->cone_key){
   // Exact size, so the cache never exceeds its bound; a smaller buffer is
   // released first rather than held beside the new one.
   if(pixels*PIXEL_CONE_VALUES>c->cones_capacity)c->release_cones();
   c->cone_key.clear();e=c->reserve(c->cones,c->cones_capacity,pixels*PIXEL_CONE_VALUES,true);
   if(e==cudaSuccess){pixel_cone_kernel<<<(unsigned)((pixels+255)/256),256,0,c->stream>>>(width,height,sw,sh,sensorz,center,bound,c->cones);REQUIRE(cudaGetLastError());c->cone_key=key;}
   else if(e==cudaErrorMemoryAllocation)cudaGetLastError();else REQUIRE(e);
  }
  if(c->cone_key==key)cones=c->cones;
 }
 render_kernel<<<(end-begin+127)/128,128,0,c->stream>>>(c->s,count,c->f,width,height,sensorz,sw,sh,distance,scene,sample,scene==0?c->chart:nullptr,c->cw,c->ch,chartwidth,-1,c->barrel,c->barrel_count,begin,end,nullptr,nullptr,true,c->proposal,bins,radial,bound,c->grid,fields,c->models,c->model_layers,c->model_flags,c->wavelength,c->events,capacity,cones);
 REQUIRE(cudaGetLastError());
 // Resident samples (no out) accumulate next on the same stream and synchronize there.
 if(out){REQUIRE(c->download(out+begin*3,c->f+begin*3,(size_t)(end-begin)*3*sizeof(float)));REQUIRE(cudaStreamSynchronize(c->stream));}return 0;
}
__global__ void accumulate_image_kernel(const float*frame,float*accum,unsigned long long*diagnostics,int begin,int end,double red,double green,double blue){
 // Status counts are gathered per block in shared memory, then added once per
 // block and status: every pixel adding to 13 global counters serialized them.
 __shared__ unsigned long long counts[13];if(threadIdx.x<13)counts[threadIdx.x]=0;__syncthreads();
 int pixel=begin+blockIdx.x*blockDim.x+threadIdx.x;
 if(pixel<end){
  int status=frame[3*pixel]<0?(int)-frame[3*pixel]:0;if(status<0||status>12)status=3;atomicAdd(counts+status,1ull);
  if(!status){accum[3*pixel]+=(float)(frame[3*pixel]*red);accum[3*pixel+1]+=(float)(frame[3*pixel+1]*green);accum[3*pixel+2]+=(float)(frame[3*pixel+2]*blue);}
 }
 __syncthreads();if(threadIdx.x<13&&counts[threadIdx.x])atomicAdd(diagnostics+threadIdx.x,counts[threadIdx.x]);
}
__global__ void normalize_image_kernel(const float*accum,float*frame,int pixels,double denominator){
 int pixel=blockIdx.x*blockDim.x+threadIdx.x;if(pixel>=pixels)return;for(int k=0;k<3;k++)frame[3*pixel+k]=(float)(accum[3*pixel+k]/denominator);
}
// Present when sampled tiles accept a null proposal (reuse the last one).
extern "C" __declspec(dllexport) int sampled_tile_proposal_reuse_gpu(){return 1;}
extern "C" __declspec(dllexport) int render_samples_context_gpu(void*ptr,const double*s,int count,const double*proposal,int bins,int radial,int fields,double bound,int width,int height,double sensorz,double sw,double sh,double distance,int scene,unsigned sample,double chartwidth,int begin,int end,const double*color,int reset){
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c||!color||width<1||height<1||(long long)width*height>INT_MAX/3||begin<0||end<=begin||end>width*height)return (int)cudaErrorInvalidValue;cudaError_t e;
 if(!reset&&(c->image_width!=width||c->image_height!=height))return (int)cudaErrorInvalidValue;
 for(int k=0;k<3;k++)if(!isfinite(color[k])||color[k]<0)return (int)cudaErrorInvalidValue;
 REQUIRE(c->reserve(c->image_accum,c->image_ac,(size_t)width*height*3));REQUIRE(c->reserve(c->image_status,c->image_dc,13));
 if(reset){REQUIRE(cudaMemsetAsync(c->image_accum,0,(size_t)width*height*3*sizeof(float),c->stream));REQUIRE(cudaMemsetAsync(c->image_status,0,13*sizeof(unsigned long long),c->stream));c->image_width=width;c->image_height=height;}
 int code=render_sampled_tile_context_gpu(ptr,s,count,proposal,bins,radial,fields,bound,nullptr,width,height,sensorz,sw,sh,distance,scene,sample,chartwidth,begin,end);if(code)return code;
 accumulate_image_kernel<<<(end-begin+127)/128,128,0,c->stream>>>(c->f,c->image_accum,c->image_status,begin,end,color[0],color[1],color[2]);REQUIRE(cudaGetLastError());REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int render_samples_read_gpu(void*ptr,float*out,unsigned long long*diagnostics,int width,int height,int samples){
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c||!out||!diagnostics||samples<1||width!=c->image_width||height!=c->image_height)return (int)cudaErrorInvalidValue;cudaError_t e;
 REQUIRE(c->start_timing());normalize_image_kernel<<<(width*height+127)/128,128,0,c->stream>>>(c->image_accum,c->f,width*height,samples);REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->f,(size_t)width*height*3*sizeof(float)));REQUIRE(c->download(diagnostics,c->image_status,13*sizeof(unsigned long long)));return 0;
}
extern "C" __declspec(dllexport) int render_scene_tile_context_gpu(void*ptr,void*scene,const double*s,int count,const double*proposal,int bins,int radial,int fields,double bound,float*out,int width,int height,double sensorz,double sw,double sh,const double*settings,unsigned sample,int begin,int end){
 if(!ptr||!scene||count<1||width<1||height<1||(long long)width*height>INT_MAX/3||begin<0||end<=begin||end>width*height||bins<0||bins>65536||(fields!=1&&fields!=117)||radial<1||(bins&&bins%radial))return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));
 if(bins){REQUIRE(c->reserve(c->proposal,c->proposal_capacity,(size_t)bins*2*fields));if(c->proposal_data.size()!=(size_t)bins*2*fields||std::memcmp(c->proposal_data.data(),proposal,(size_t)bins*2*fields*sizeof(double))){REQUIRE(cudaMemcpyAsync(c->proposal,proposal,(size_t)bins*2*fields*sizeof(double),cudaMemcpyHostToDevice,c->stream));c->proposal_data.assign(proposal,proposal+(size_t)bins*2*fields);}}
 int code=scene_render_device(scene,c->stream,c->s,count,c->barrel,c->barrel_count,c->proposal,bins,radial,fields,bound,c->f,width,height,sensorz,sw,sh,settings,sample,begin,end);if(code){cudaStreamSynchronize(c->stream);return code;}
 REQUIRE(c->download(out+begin*3,c->f+begin*3,(size_t)(end-begin)*3*sizeof(float)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
__global__ void sample_debug_kernel(double*out,int n,int width,int height,double sw,double sh,double plane,V center,double radius,unsigned sample,const double*proposal,int bins,int radial){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n)return;ImageSample v=image_sample(i,width,height,sw,sh,plane,center,radius,sample,proposal,bins,radial);double*r=out+7*i;r[0]=v.origin.x;r[1]=v.origin.y;r[2]=v.origin.z;r[3]=v.direction.x;r[4]=v.direction.y;r[5]=v.direction.z;r[6]=v.weight;
}
extern "C" __declspec(dllexport) int image_samples_context_gpu(void*ptr,const double*proposal,int bins,int radial,double radius,const double*center,int width,int height,double sw,double sh,double plane,unsigned sample,double*out){
 if(!ptr||width<1||height<1||(long long)width*height>INT_MAX/7||bins<0||radial<1||(bins&&bins%radial))return (int)cudaErrorInvalidValue;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;int n=width*height;
 REQUIRE(c->reserve(c->r,c->rc,(size_t)n*7));if(bins){REQUIRE(c->reserve(c->proposal,c->proposal_capacity,(size_t)bins*2));REQUIRE(cudaMemcpyAsync(c->proposal,proposal,(size_t)bins*2*sizeof(double),cudaMemcpyHostToDevice,c->stream));c->proposal_data.assign(proposal,proposal+bins*2);}
 sample_debug_kernel<<<(n+127)/128,128,0,c->stream>>>(c->r,n,width,height,sw,sh,plane,{center[0],center[1],center[2]},radius,sample,c->proposal,bins,radial);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)n*7*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
__global__ void trace_diagnostic_kernel(const double*s,int count,const double*o,const double*d,double image,bool reverse,const double*barrel,int bcount,double*out,int n){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n)return;raytrace_path(s,count,{o[i*3],o[i*3+1],o[i*3+2]},unit({d[i*3],d[i*3+1],d[i*3+2]}),image,nullptr,0,reverse,out+i*11,nullptr,out+i*11+9,true,barrel,bcount);
}
extern "C" __declspec(dllexport) int trace_diagnostic_context_gpu(void*ptr,const double*s,int count,const double*o,const double*d,double image,int reverse,double*out,int n){
 if(!ptr||count<1||n<0||n>INT_MAX/11)return (int)cudaErrorInvalidValue;if(!n)return 0;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)n*3));REQUIRE(c->reserve(c->d,c->dc,(size_t)n*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)n*11));
 REQUIRE(cudaMemcpyAsync(c->o,o,(size_t)n*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,d,(size_t)n*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 trace_diagnostic_kernel<<<(n+127)/128,128,0,c->stream>>>(c->s,count,c->o,c->d,image,reverse!=0,c->barrel,c->barrel_count,c->r,n);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)n*11*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int render_tile_context_gpu(void*ptr,const double*s,int count,float*out,int width,int height,double sensorz,double sw,double sh,double distance,int scene,unsigned sample,double chartwidth,int stop,int begin,int end){
 if(!ptr||count<1||count>INT_MAX/SURFACE_STRIDE||width<1||height<1||(long long)width*height>INT_MAX/3||begin<0||end<=begin||end>width*height)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));
 if(scene==0&&!c->chart)return (int)cudaErrorInvalidValue;
 render_kernel<<<(end-begin+255)/256,256,0,c->stream>>>(c->s,count,c->f,width,height,sensorz,sw,sh,distance,scene,sample,scene==0?c->chart:nullptr,c->cw,c->ch,chartwidth,stop,c->barrel,c->barrel_count,begin,end,nullptr,nullptr,false,nullptr,0,1,0,c->grid);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out+begin*3,c->f+begin*3,(size_t)(end-begin)*3*sizeof(float)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}

__global__ void aim_kernel(const double*s,int stop,const double*xy,V source,bool infinite,double launch,double*out,int rays){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i<rays)aim_ray(s,stop,xy[2*i],xy[2*i+1],source,infinite,launch,out+9*i);
}
__global__ void seedmap_kernel(const double*s,int stop,const double*origins,V source,bool infinite,bool physical,double*out,int rays){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays)return;
 V origin={origins[3*i],origins[3*i+1],origins[3*i+2]},res;double*r=out+5*i;
 for(int j=0;j<5;j++)r[j]=NAN;
 if(aim_residual(s,stop,origin,source,infinite,{0,0,0},res,physical)){r[0]=origin.x;r[1]=origin.y;r[2]=origin.z;r[3]=res.x;r[4]=res.y;}
}
extern "C" __declspec(dllexport) int forward_seedmap_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,int stop,const double*source,int infinite,int physical,double*out){
 if(!ptr||count<1||stop<0||stop>=count||rays<0||rays>INT_MAX/5)return (int)cudaErrorInvalidValue;if(!rays)return 0;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*5));
 REQUIRE(cudaMemcpyAsync(c->o,origins,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 seedmap_kernel<<<(rays+127)/128,128,0,c->stream>>>(c->s,stop,c->o,{source[0],source[1],source[2]},infinite!=0,physical!=0,c->r,rays);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*5*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
__global__ void aim_candidates_kernel(const double*s,int count,int stop,const double*xy,V source,bool infinite,double launch,const double*seeds,int k,double*out,int rays){
 // A block owns one stop target; independent candidate solves share its lanes.
 // Canonical seed order and the shared FP64 branch acceptance remain unchanged.
 int i=blockIdx.x,j=threadIdx.x;if(i>=rays)return;
 __shared__ V choices[33];__shared__ int success[33];__shared__ double initial[9];
 V target={xy[2*i],xy[2*i+1],0};
 if(j==0){aim_ray(s,stop,target.x,target.y,source,infinite,launch,initial);success[0]=!initial[7];choices[0]={initial[0],initial[1],initial[2]};}
 else if(j<=k){const double*seed=seeds+((size_t)i*k+j-1)*4;success[j]=0;
  if(isfinite(seed[0])&&isfinite(seed[1])&&isfinite(seed[2]))success[j]=!forward_trust_seed(s,stop,source,infinite,target,{seed[0],seed[1],seed[2]},choices[j],seed[3]!=0);
 }
 __syncthreads();
 if(j==0){V candidates[33];int n=0;for(int a=0;a<=k;a++)if(success[a])candidates[n++]=choices[a];aim_finish_candidates(s,count,stop,source,infinite,target,initial,candidates,n,out+i*9);}
}
extern "C" __declspec(dllexport) int aim_candidates_context_gpu(void*ptr,const double*s,int count,const double*xy,int stop,const double*source,int infinite,double launch,const double*seeds,int k,double*out,int rays){
 if(!ptr||count<1||stop<0||stop>=count||rays<0||rays>INT_MAX/128||k<0||k>32)return (int)cudaErrorInvalidValue;if(!rays)return 0;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*2));REQUIRE(c->reserve(c->d,c->dc,(size_t)rays*k*4));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*9));
 REQUIRE(cudaMemcpyAsync(c->o,xy,(size_t)rays*2*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,seeds,(size_t)rays*k*4*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 aim_candidates_kernel<<<rays,64,0,c->stream>>>(c->s,count,stop,c->o,{source[0],source[1],source[2]},infinite!=0,launch,c->d,k,c->r,rays);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*9*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
// Several aiming conditions per launch. Condition c traces surface set
// sets[c] (count surfaces per set, stored back to back) from source c and, for
// aiming, its own launch plane; seed maps also take its physical flag. Each
// ray or target does exactly the single-condition kernels' work.
__global__ void seedmap_multi_kernel(const double*s,int count,int stop,const double*origins,const int*index,int conditions,const double*sources,bool infinite,double*out,int rays){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays)return;
 const int*sets=index+rays,*physical=sets+conditions;int c=index[i];const double*a=s+(size_t)sets[c]*count*SURFACE_STRIDE;
 V origin={origins[3*i],origins[3*i+1],origins[3*i+2]},source={sources[3*c],sources[3*c+1],sources[3*c+2]},res;double*r=out+5*i;
 for(int j=0;j<5;j++)r[j]=NAN;
 if(aim_residual(a,stop,origin,source,infinite,{0,0,0},res,physical[c]!=0)){r[0]=origin.x;r[1]=origin.y;r[2]=origin.z;r[3]=res.x;r[4]=res.y;}
}
__global__ void aim_candidates_multi_kernel(const double*s,int count,int stop,const double*xy,const int*index,int conditions,const double*params,bool infinite,const double*seeds,int k,double*out,int rays){
 int i=blockIdx.x,j=threadIdx.x;if(i>=rays)return;
 const int*sets=index+rays;int c=index[i];s+=(size_t)sets[c]*count*SURFACE_STRIDE;V source={params[4*c],params[4*c+1],params[4*c+2]};double launch=params[4*c+3];
 __shared__ V choices[33];__shared__ int success[33];__shared__ double initial[9];
 V target={xy[2*i],xy[2*i+1],0};
 if(j==0){aim_ray(s,stop,target.x,target.y,source,infinite,launch,initial);success[0]=!initial[7];choices[0]={initial[0],initial[1],initial[2]};}
 else if(j<=k){const double*seed=seeds+((size_t)i*k+j-1)*4;success[j]=0;
  if(isfinite(seed[0])&&isfinite(seed[1])&&isfinite(seed[2]))success[j]=!forward_trust_seed(s,stop,source,infinite,target,{seed[0],seed[1],seed[2]},choices[j],seed[3]!=0);
 }
 __syncthreads();
 if(j==0){V candidates[33];int n=0;for(int a=0;a<=k;a++)if(success[a])candidates[n++]=choices[a];aim_finish_candidates(s,count,stop,source,infinite,target,initial,candidates,n,out+i*9);}
}
static int aim_multi_arguments(int count,int sets,int rays,int conditions,const int*condition,const int*surface_set,const double*sources){
 if(count<1||sets<1||rays<0||conditions<1||(long long)count*sets>INT_MAX/SURFACE_STRIDE||rays>INT_MAX/128||conditions>INT_MAX/8)return 1;
 for(int i=0;i<rays;i++)if(condition[i]<0||condition[i]>=conditions)return 1;
 for(int c=0;c<conditions;c++){if(surface_set[c]<0||surface_set[c]>=sets)return 1;for(int j=0;j<3;j++)if(!isfinite(sources[3*c+j]))return 1;}
 return 0;
}
extern "C" __declspec(dllexport) int forward_seedmap_multi_context_gpu(void*ptr,const double*s,int count,int sets,const double*origins,const int*condition,int rays,int conditions,const int*surface_set,const double*sources,const int*physical,int stop,int infinite,double*out){
 if(!ptr||!s||!origins||!condition||!surface_set||!sources||!physical||!out||stop<0||stop>=count||aim_multi_arguments(count,sets,rays,conditions,condition,surface_set,sources)||rays>INT_MAX/5)return (int)cudaErrorInvalidValue;if(!rays)return 0;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 std::vector<int>index((size_t)rays+2*(size_t)conditions);std::copy(condition,condition+rays,index.begin());std::copy(surface_set,surface_set+conditions,index.begin()+rays);std::copy(physical,physical+conditions,index.begin()+rays+conditions);
 REQUIRE(c->surfaces(s,count*sets));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*5));REQUIRE(c->reserve(c->aim_index,c->aim_ic,index.size()));REQUIRE(c->reserve(c->aim_params,c->aim_pc,(size_t)conditions*3));
 REQUIRE(cudaMemcpyAsync(c->o,origins,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->aim_index,index.data(),index.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
 REQUIRE(cudaMemcpyAsync(c->aim_params,sources,(size_t)conditions*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 seedmap_multi_kernel<<<(rays+127)/128,128,0,c->stream>>>(c->s,count,stop,c->o,c->aim_index,conditions,c->aim_params,infinite!=0,c->r,rays);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*5*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int aim_candidates_multi_context_gpu(void*ptr,const double*s,int count,int sets,const double*xy,const int*condition,int rays,int conditions,const int*surface_set,const double*sources,const double*launches,int stop,int infinite,const double*seeds,int k,double*out){
 if(!ptr||!s||!xy||!condition||!surface_set||!sources||!launches||!seeds||!out||stop<0||stop>=count||k<0||k>32||aim_multi_arguments(count,sets,rays,conditions,condition,surface_set,sources))return (int)cudaErrorInvalidValue;if(!rays)return 0;
 for(int i=0;i<conditions;i++)if(!isfinite(launches[i]))return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 std::vector<int>index((size_t)rays+conditions);std::copy(condition,condition+rays,index.begin());std::copy(surface_set,surface_set+conditions,index.begin()+rays);
 std::vector<double>params((size_t)conditions*4);for(int i=0;i<conditions;i++){for(int j=0;j<3;j++)params[4*i+j]=sources[3*i+j];params[4*i+3]=launches[i];}
 REQUIRE(c->surfaces(s,count*sets));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*2));REQUIRE(c->reserve(c->d,c->dc,(size_t)rays*k*4));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*9));
 REQUIRE(c->reserve(c->aim_index,c->aim_ic,index.size()));REQUIRE(c->reserve(c->aim_params,c->aim_pc,params.size()));
 REQUIRE(cudaMemcpyAsync(c->o,xy,(size_t)rays*2*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,seeds,(size_t)rays*k*4*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 REQUIRE(cudaMemcpyAsync(c->aim_index,index.data(),index.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->aim_params,params.data(),params.size()*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 aim_candidates_multi_kernel<<<rays,64,0,c->stream>>>(c->s,count,stop,c->o,c->aim_index,conditions,c->aim_params,infinite!=0,c->d,k,c->r,rays);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*9*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int aim_context_gpu(void*ptr,const double*s,int count,const double*xy,int stop,const double*source,int infinite,double launch,double*out,int rays){
 if(!ptr||stop<0||stop>=count||rays<0||rays>INT_MAX/9)return (int)cudaErrorInvalidValue;if(!rays)return 0;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*2));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*9));
 REQUIRE(cudaMemcpyAsync(c->o,xy,(size_t)rays*2*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 aim_kernel<<<(rays+255)/256,256,0,c->stream>>>(c->s,stop,c->o,{source[0],source[1],source[2]},infinite!=0,launch,c->r,rays);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*9*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}

__global__ void huygens_kernel(const double*rays,int count,const double*targets,int pixels,double k,double*out,int stride=9){
 // One block per image point shares the pupil sum. FP64 contributions and the
 // quadrature are unchanged; a fixed tree avoids an atomic/reordering race.
 int i=blockIdx.x;if(i>=pixels)return;int lane=threadIdx.x;double re=0,im=0;
 V target={targets[3*i],targets[3*i+1],targets[3*i+2]};
 for(int j=lane;j<count;j+=128){const double*r=rays+stride*j;V delta=target-V{r[0],r[1],r[2]};double length=sqrt(dot(delta,delta));double phase=k*(r[6]+length-r[stride-1]),weight=.5*(r[5]+delta.z/length)/length;double sn,cs;sincos(phase,&sn,&cs);double ar=r[7],ai=stride==10?r[8]:0;re+=weight*(ar*cs-ai*sn);im+=weight*(ar*sn+ai*cs);}
 __shared__ double real[128],imag[128];real[lane]=re;imag[lane]=im;__syncthreads();
 for(int step=64;step;step/=2){if(lane<step){real[lane]+=real[lane+step];imag[lane]+=imag[lane+step];}__syncthreads();}
 if(lane==0)out[i]=real[0]*real[0]+imag[0]*imag[0];
}
extern "C" __declspec(dllexport) int huygens_complex_context_gpu(void*ptr,const double*rays,int count,const double*targets,int pixels,double k,double*out){
 if(!ptr||count<1||count>INT_MAX/10||pixels<1||pixels>INT_MAX/3||!isfinite(k))return (int)cudaErrorInvalidValue;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->start_timing());REQUIRE(c->reserve(c->o,c->oc,(size_t)count*10));REQUIRE(c->reserve(c->d,c->dc,(size_t)pixels*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)pixels));
 REQUIRE(cudaMemcpyAsync(c->o,rays,(size_t)count*10*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,targets,(size_t)pixels*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 huygens_kernel<<<pixels,128,0,c->stream>>>(c->o,count,c->d,pixels,k,c->r,10);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)pixels*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
static bool valid_models(const double*data,int size,int surfaces,int layers){
 if(surfaces<1||layers<0||(long long)surfaces*6+(long long)layers*3+4!=size||!data)return false;
 for(int i=0;i<size;i++)if(!isfinite(data[i]))return false;
 for(int i=0;i<surfaces;i++){const double*m=data+6*i;if(m[0]<0||m[1]<0||floor(m[0])!=m[0]||floor(m[1])!=m[1]||m[0]+m[1]>layers||m[2]<0||m[3]<0||m[4]<-1||m[4]>1)return false;}
 const double*source=data+surfaces*6+layers*3;double intensity=source[0];return !(intensity<0||(intensity==0&&(source[1]!=0||source[2]!=0||source[3]!=0))||(intensity>0&&hypot(hypot(source[1]/intensity,source[2]/intensity),source[3]/intensity)>1+1e-12));
}
static cudaError_t upload_models(GPUContext*c,const double*data,size_t size){
 cudaError_t e=c->reserve(c->models,c->model_capacity,size);if(e!=cudaSuccess)return e;
 if(c->model_data.size()!=size||memcmp(c->model_data.data(),data,size*sizeof(double))){e=cudaMemcpyAsync(c->models,data,size*sizeof(double),cudaMemcpyHostToDevice,c->stream);if(e!=cudaSuccess)return e;c->model_data.assign(data,data+size);e=cudaStreamSynchronize(c->stream);}
 return e;
}
extern "C" __declspec(dllexport) int gpu_context_physics(void*ptr,const double*data,int size,int surfaces,int layers,int flags,double wavelength){
 if(!ptr||flags<0||flags>15||((flags&8)&&!(flags&2)))return (int)cudaErrorInvalidValue;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 if(!flags){c->model_flags=0;c->model_bands=1;c->band_wl_count=0;return 0;}
 if(!isfinite(wavelength)||wavelength<=0||!valid_models(data,size,surfaces,layers))return (int)cudaErrorInvalidValue;
 // One band's models replace a banded upload; its larger buffer is released
 // rather than kept, so a per-band path after a batch has the memory back.
 if(c->model_bands>1){c->release_growth(c->models,c->model_capacity,0);c->model_data.clear();c->model_bands=1;c->band_wl_count=0;}
 REQUIRE(upload_models(c,data,(size_t)size));
 c->model_flags=flags;c->model_surfaces=surfaces;c->model_layers=layers;c->model_bands=1;c->band_wl_count=0;c->wavelength=wavelength;return 0;
}
// Physical models for several bands, band-major, each laid out as for
// gpu_context_physics with the same surface and layer counts. Only a banded
// flare trace reads them; any single-band upload replaces them.
extern "C" __declspec(dllexport) int gpu_context_band_physics(void*ptr,const double*data,int size,int bands,int surfaces,int layers,int flags,const double*wavelengths){
 if(!ptr||!wavelengths||flags<1||flags>15||((flags&8)&&!(flags&2))||bands<1||bands>64)return (int)cudaErrorInvalidValue;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 for(int band=0;band<bands;band++)if(!valid_models(data+(size_t)band*size,size,surfaces,layers)||!isfinite(wavelengths[band])||wavelengths[band]<=0)return (int)cudaErrorInvalidValue;
 // Models that do not fit for every band leave the work to the per-band path:
 // what grew is released and the upload reports not supported.
 size_t before[2]={c->model_capacity,c->band_wlc};e=upload_models(c,data,(size_t)size*bands);if(e==cudaSuccess)e=c->reserve(c->band_wl,c->band_wlc,(size_t)bands);
 if(e==cudaErrorMemoryAllocation){cudaGetLastError();if(c->model_capacity>before[0])c->model_data.clear();c->release_growth(c->models,c->model_capacity,before[0]);c->release_growth(c->band_wl,c->band_wlc,before[1]);c->model_flags=0;c->model_bands=1;c->band_wl_count=0;return (int)cudaErrorNotSupported;}
 REQUIRE(e);REQUIRE(cudaMemcpyAsync(c->band_wl,wavelengths,(size_t)bands*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 c->model_flags=flags;c->model_surfaces=surfaces;c->model_layers=layers;c->model_bands=bands;c->band_wl_count=bands;c->wavelength=NAN;return 0;
}
__global__ void weighted_trace_kernel(const double*s,int count,const double*o,const double*d,double image,const int*path,int order,bool reverse,const double*barrel,int bcount,const double*models,int layers,int flags,double wavelength,double*out,double*events,int capacity,double*transport,int rays){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays)return;double*r=out+11*i,*e=events+(size_t)i*capacity*14,*j=transport+12*i;int used=0;
 raytrace_path(s,count,{o[3*i],o[3*i+1],o[3*i+2]},unit({d[3*i],d[3*i+1],d[3*i+2]}),image,path,order,reverse,r,nullptr,r+9,true,barrel,bcount,e,&used);
 int error=physical_transport(r,e,used,models,models+count*6,flags,models+count*6+layers*3,wavelength,reverse,j,j+8);if(error){r[8]=0;r[9]=3;r[10]=-1000-error;}
}
extern "C" __declspec(dllexport) int trace_weighted_context_gpu(void*ptr,const double*s,int count,const double*o,const double*d,double image,const int*path,int order,int reverse,double*out,double*transport,int rays){
 if(!ptr||count<1||rays<0||rays>INT_MAX/12||order<0||order>8||order%2)return (int)cudaErrorInvalidValue;if(!rays)return 0;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;if(!c->model_flags||c->model_surfaces!=count)return (int)cudaErrorInvalidValue;int capacity=count*(order+2)+4;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*3));REQUIRE(c->reserve(c->d,c->dc,(size_t)rays*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*11));REQUIRE(c->reserve(c->events,c->event_capacity,(size_t)rays*capacity*14));REQUIRE(c->reserve(c->transport,c->transport_capacity,(size_t)rays*12));
 REQUIRE(cudaMemcpyAsync(c->o,o,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,d,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 if(order){REQUIRE(c->reserve(c->path,c->pc,8));REQUIRE(cudaMemcpyAsync(c->path,path,order*sizeof(int),cudaMemcpyHostToDevice,c->stream));}
 weighted_trace_kernel<<<(rays+127)/128,128,0,c->stream>>>(c->s,count,c->o,c->d,image,c->path,order,reverse!=0,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,c->events,capacity,c->transport,rays);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*11*sizeof(double)));REQUIRE(c->download(transport,c->transport,(size_t)rays*12*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
extern "C" __declspec(dllexport) int trace_irradiance_context_gpu(void*ptr,const double*s,int count,const double*o,const double*d,double plane,int reverse,double*out,int rays){
 if(!ptr||count<1||rays<0||rays>INT_MAX/11)return (int)cudaErrorInvalidValue;if(!rays)return 0;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;if(c->model_flags&&c->model_surfaces!=count)return (int)cudaErrorInvalidValue;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*3));REQUIRE(c->reserve(c->d,c->dc,(size_t)rays*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*11));
 REQUIRE(cudaMemcpyAsync(c->o,o,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,d,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 if(c->model_flags)irradiance_trace_kernel<true><<<(rays+127)/128,128,0,c->stream>>>(c->s,count,c->o,c->d,plane,reverse!=0,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,rays);
 else irradiance_trace_kernel<false><<<(rays+127)/128,128,0,c->stream>>>(c->s,count,c->o,c->d,plane,reverse!=0,c->barrel,c->barrel_count,nullptr,0,0,0,c->r,rays);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*11*sizeof(double)));return 0;
}
// A batch of rays from several bands of equal ray count (band-major), traced in
// the same launch for unweighted transport. Every band uses the same origins,
// passed once (band_rays rows) and kept on the device while unchanged. Returns cudaErrorNotSupported for
// more than 64 bands or when physical models are active, so the caller traces
// band by band.
extern "C" __declspec(dllexport) int trace_irradiance_bands_context_gpu(void*ptr,const double*s,int count,int bands,const double*o,const double*d,double plane,int reverse,double*out,int rays,int band_rays,int first){
 if(bands>64||(long long)count*bands>INT_MAX/SURFACE_STRIDE)return (int)cudaErrorNotSupported;
 if(!ptr||!s||!o||!d||!out||count<1||bands<1||rays<0||rays>INT_MAX/11||band_rays<1||first<0||(long long)first+rays>(long long)band_rays*bands)return (int)cudaErrorInvalidValue;
 if(!rays)return 0;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;if(c->model_flags&&!c->banded_models(bands,count))return (int)cudaErrorNotSupported;
 // Buffers that do not fit leave the batch to the per-band path, which needs less.
 size_t before[3]={c->quad_oc,c->dc,c->rc};
 e=c->surfaces(s,count*bands);if(e==cudaSuccess)e=c->cached(c->quad_o,c->quad_oc,c->quad_origins,o,(size_t)band_rays*3);
 if(e==cudaSuccess)e=c->reserve(c->d,c->dc,(size_t)rays*3);if(e==cudaSuccess)e=c->reserve(c->r,c->rc,(size_t)rays*11);
 if(e==cudaErrorMemoryAllocation){cudaGetLastError();c->quad_origins.clear();c->release_growth(c->quad_o,c->quad_oc,0);c->release_growth(c->d,c->dc,before[1]);c->release_growth(c->r,c->rc,before[2]);return (int)cudaErrorNotSupported;}
 REQUIRE(e);
 REQUIRE(cudaMemcpyAsync(c->d,d,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 if(c->model_flags)irradiance_trace_kernel<true><<<(rays+127)/128,128,0,c->stream>>>(c->s,count,c->quad_o,c->d,plane,reverse!=0,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,rays,band_rays,first,c->band_wl,c->model_stride());
 else irradiance_trace_kernel<false><<<(rays+127)/128,128,0,c->stream>>>(c->s,count,c->quad_o,c->d,plane,reverse!=0,c->barrel,c->barrel_count,nullptr,0,0,0,c->r,rays,band_rays,first);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)rays*11*sizeof(double)));return 0;
}
template<bool Weighted>void launch_calibration(GPUContext*c,int count,int bands=1){
 // Several weighted bands read their own models and wavelengths.
 // Banded models carry each band's wavelength, also for a single band.
 bool banded=Weighted&&c->model_bands==bands&&c->band_wl_count==bands;const double*band_wavelengths=banded?c->band_wl:nullptr;size_t stride=banded?c->model_stride():0;
 calibration_pilots<Weighted><<<dim3((117*120+127)/128,bands),128,0,c->stream>>>(c->s,count,c->o,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->cal_valid,c->cal_counts,band_wavelengths,stride);
 calibration_intervals<<<dim3((117*12+127)/128,bands),128,0,c->stream>>>(c->cal_valid,c->d);
 for(int step=0;step<6;step++)calibration_refine<Weighted><<<dim3((117*12+127)/128,bands),128,0,c->stream>>>(c->s,count,c->o,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->d,c->cal_counts,band_wavelengths,stride);
 calibration_edges<<<dim3((117*12+127)/128,bands),128,0,c->stream>>>(c->d,c->cal_edges);
 calibration_quadrature<Weighted><<<dim3((117*13+127)/128,bands),128,0,c->stream>>>(c->s,count,c->o,c->cal_edges,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,c->cal_counts,band_wavelengths,stride);
}
extern "C" __declspec(dllexport) int pupil_calibration_context_gpu(void*ptr,const double*s,int count,const double*geometry,double*out,double*edges,unsigned long long*statistics){
 if(!ptr||count<1||!geometry||!out||!edges||!statistics)return (int)cudaErrorInvalidValue;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;if(c->model_flags&&c->model_surfaces!=count)return (int)cudaErrorInvalidValue;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,117*14));REQUIRE(c->reserve(c->d,c->dc,117*12*3));REQUIRE(c->reserve(c->r,c->rc,117*13*15));REQUIRE(c->reserve(c->cal_edges,c->cal_ec,117*12));REQUIRE(c->reserve(c->cal_valid,c->cal_vc,117*120));REQUIRE(c->reserve(c->cal_counts,c->cal_cc,2));
 REQUIRE(cudaMemcpyAsync(c->o,geometry,117*14*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemsetAsync(c->cal_counts,0,2*sizeof(unsigned long long),c->stream));
 if(c->model_flags)launch_calibration<true>(c,count);else launch_calibration<false>(c,count);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,117*13*15*sizeof(double)));REQUIRE(c->download(edges,c->cal_edges,117*12*sizeof(double)));REQUIRE(c->download(statistics,c->cal_counts,2*sizeof(unsigned long long)));return 0;
}
// Every band's pupil calibration in the same launches, for unweighted
// transport (the wavelength only enters through physical models). Surfaces,
// cone grids and outputs are band-major. Returns cudaErrorNotSupported for
// more than 64 bands or when physical models are active, so the caller
// calibrates band by band.
extern "C" __declspec(dllexport) int pupil_calibration_bands_context_gpu(void*ptr,const double*s,int count,int bands,const double*geometry,double*out,double*edges,unsigned long long*statistics){
 if(!ptr||!s||count<1||bands<1||!geometry||!out||!edges||!statistics)return (int)cudaErrorInvalidValue;
 if(bands>64||(long long)count*bands>INT_MAX/SURFACE_STRIDE)return (int)cudaErrorNotSupported;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;if(c->model_flags&&!c->banded_models(bands,count))return (int)cudaErrorNotSupported;
 // Buffers that do not fit leave the batch to the per-band path, which needs less.
 size_t before[6]={c->oc,c->dc,c->rc,c->cal_ec,c->cal_vc,c->cal_cc};
 e=c->surfaces(s,count*bands);if(e==cudaSuccess)e=c->reserve(c->o,c->oc,(size_t)117*14*bands);if(e==cudaSuccess)e=c->reserve(c->d,c->dc,(size_t)117*12*3*bands);if(e==cudaSuccess)e=c->reserve(c->r,c->rc,(size_t)117*13*15*bands);
 if(e==cudaSuccess)e=c->reserve(c->cal_edges,c->cal_ec,(size_t)117*12*bands);if(e==cudaSuccess)e=c->reserve(c->cal_valid,c->cal_vc,(size_t)117*120*bands);if(e==cudaSuccess)e=c->reserve(c->cal_counts,c->cal_cc,(size_t)2*bands);
 if(e==cudaErrorMemoryAllocation){cudaGetLastError();c->release_growth(c->o,c->oc,before[0]);c->release_growth(c->d,c->dc,before[1]);c->release_growth(c->r,c->rc,before[2]);c->release_growth(c->cal_edges,c->cal_ec,before[3]);c->release_growth(c->cal_valid,c->cal_vc,before[4]);c->release_growth(c->cal_counts,c->cal_cc,before[5]);return (int)cudaErrorNotSupported;}
 REQUIRE(e);
 REQUIRE(cudaMemcpyAsync(c->o,geometry,(size_t)117*14*bands*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemsetAsync(c->cal_counts,0,(size_t)2*bands*sizeof(unsigned long long),c->stream));
 if(c->model_flags)launch_calibration<true>(c,count,bands);else launch_calibration<false>(c,count,bands);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)117*13*15*bands*sizeof(double)));REQUIRE(c->download(edges,c->cal_edges,(size_t)117*12*bands*sizeof(double)));REQUIRE(c->download(statistics,c->cal_counts,(size_t)2*bands*sizeof(unsigned long long)));return 0;
}
extern "C" __declspec(dllexport) int huygens_context_gpu(void*ptr,const double*rays,int count,const double*targets,int pixels,double k,double*out){
 if(!ptr||count<1||pixels<1)return (int)cudaErrorInvalidValue;auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->start_timing());REQUIRE(c->reserve(c->o,c->oc,(size_t)count*9));REQUIRE(c->reserve(c->d,c->dc,(size_t)pixels*3));REQUIRE(c->reserve(c->r,c->rc,(size_t)pixels));
 REQUIRE(cudaMemcpyAsync(c->o,rays,(size_t)count*9*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,targets,(size_t)pixels*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 huygens_kernel<<<pixels,128,0,c->stream>>>(c->o,count,c->d,pixels,k,c->r);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->r,(size_t)pixels*sizeof(double)));REQUIRE(cudaStreamSynchronize(c->stream));return 0;
}
constexpr int FLARE_SUMMARY_THREADS=512;
__global__ void flare_summary_kernel(const double*,int,const int*,const double*,int,double,double,double*);
extern "C" __declspec(dllexport) int flare_rows_begin_gpu(void*ptr,int rows){
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;if(rows<1||rows>2048*64)return (int)cudaErrorInvalidValue;cudaError_t e;
 REQUIRE(c->reserve(c->flare_rows,c->flare_rows_capacity,(size_t)rows*26));c->flare_rows_count=0;c->flare_rows_limit=rows;c->deferred_calls=0;return 0;
}
extern "C" __declspec(dllexport) int flare_rows_read_gpu(void*ptr,double*out,int rows){
 // Downloads the deferred summaries (synchronizing the frame) and sums the
 // per-call stage times into the usual telemetry fields.
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;if(!out||rows!=c->flare_rows_count||rows<1)return (int)cudaErrorInvalidValue;cudaError_t e;
 REQUIRE(c->start_timing());REQUIRE(c->download(out,c->flare_rows,(size_t)rows*26*sizeof(double)));
 float trace=0,raster=0,part;
 for(int k=0;k<c->deferred_calls;k++){cudaEvent_t*t=c->deferred_events.data()+3*k;if(cudaEventElapsedTime(&part,t[0],t[1])==cudaSuccess)trace+=part;if(cudaEventElapsedTime(&part,t[1],t[2])==cudaSuccess)raster+=part;}
 c->last_trace_ms=trace;c->last_raster_ms=raster;if(cudaEventElapsedTime(&c->last_download_ms,c->begin_event,c->end_event)!=cudaSuccess)c->last_download_ms=0;
 c->flare_rows_limit=0;c->deferred_calls=0;cudaGetLastError();return 0;
}
// A whole unweighted flare frame: every band traced in the same DAG level
// launches, then each band rasterized and summarized in order, as successive
// deferred flare_resident calls would. Returns cudaErrorNotSupported, before
// queuing any work, when the frame needs the per-band path: physical models, no
// shared DAG, more than 64 bands, or band buffers that do not fit the session.
extern "C" __declspec(dllexport) int flare_bands_context_gpu(void*ptr,const double*s,int count,int bands,const double*wavelengths,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*colors,int width,int height,double sw,double sh){
 if(!ptr||!s||!wavelengths||!origins||!direction||!paths||!triangles||!areas||!colors||count<1||bands<1||rays<3||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    (long long)rays*path_count>INT_MAX/11||count>INT_MAX/SURFACE_STRIDE||width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane))return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i]))return (int)cudaErrorInvalidValue;
 if(bands>64||(long long)count*bands>INT_MAX/SURFACE_STRIDE||(long long)rays*path_count*bands>INT_MAX/11)return (int)cudaErrorNotSupported;
 for(int i=0;i<bands*3;i++)if(!isfinite(colors[i])||colors[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<bands;i++)if(!isfinite(wavelengths[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<2||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 if(c->flare_rows_count+(long long)bands*path_count>c->flare_rows_limit)return (int)cudaErrorInvalidValue;
 // Physical models must have been uploaded for exactly these bands.
 if((c->model_flags&&!c->banded_models(bands,count))||!(c->transport_mode==1||(c->transport_mode==2&&path_count>=32)))return (int)cudaErrorNotSupported;
 int total=rays*path_count;
 // Band buffers that do not fit leave the frame to the per-band path, which
 // needs one band's results and DAG states at a time. A result buffer grown for
 // the bands is released (cudaFree waits for its users) so that path has room.
 size_t results_before=c->rc;
 auto unsupported=[&](){if(c->rc!=results_before){cudaFree(c->r);c->r=nullptr;c->rc=0;}cudaGetLastError();return (int)cudaErrorNotSupported;};
 e=c->reserve(c->r,c->rc,(size_t)total*11*bands);if(e==cudaSuccess)e=c->reserve(c->f,c->fc,(size_t)width*height*3);
 if(e==cudaErrorMemoryAllocation)return unsupported();REQUIRE(e);
 REQUIRE(c->surfaces(s,count*bands));
 size_t need=3*(size_t)(c->deferred_calls+1);while(c->deferred_events.size()<need){cudaEvent_t event;REQUIRE(cudaEventCreate(&event));c->deferred_events.push_back(event);}
 cudaEvent_t*timing=c->deferred_events.data()+3*c->deferred_calls;REQUIRE(cudaEventRecord(timing[0],c->stream));
 REQUIRE(c->cached(c->flare_o,c->flare_oc,c->flare_origins,origins,(size_t)rays*3));
 REQUIRE(c->cached(c->flare_a,c->flare_ac,c->flare_areas,areas,triangle_count));
 REQUIRE(c->cached(c->flare_nodes,c->flare_nc,c->flare_paths,paths,(size_t)path_count*9));
 REQUIRE(c->cached(c->flare_tri,c->flare_tc,c->flare_triangle_data,triangles,(size_t)triangle_count*3));
 c->dag_used=false;c->dag_fallback=false;
 // DAG states are reserved before the first launch, so a failure here has queued nothing.
 e=c->model_flags?c->trace_dag<true>(count,rays,direction,plane,paths,path_count,bands,wavelengths):c->trace_dag<false>(count,rays,direction,plane,paths,path_count,bands,wavelengths);
 if(e==cudaErrorMemoryAllocation)return unsupported();REQUIRE(e);c->deferred_calls++;
 REQUIRE(cudaGetLastError());REQUIRE(cudaEventRecord(timing[1],c->stream));
 REQUIRE(cudaMemsetAsync(c->f,0,(size_t)width*height*3*sizeof(float),c->stream));c->frame_width=width;c->frame_height=height;c->precise.active=false;
 for(int band=0;band<bands;band++)REQUIRE(c->raster(c->r+(size_t)band*total*11,rays,c->flare_tri,c->flare_a,triangle_count,path_count,c->f,width,height,sw,sh,colors+3*band));
 REQUIRE(cudaGetLastError());REQUIRE(cudaEventRecord(timing[2],c->stream));
 // Summaries read the results only, so they follow the rasters and stay out of the raster time.
 for(int band=0;band<bands;band++){
  flare_summary_kernel<<<path_count,FLARE_SUMMARY_THREADS,0,c->stream>>>(c->r+(size_t)band*total*11,rays,c->flare_tri,c->flare_a,triangle_count,sw,sh,c->flare_rows+(size_t)c->flare_rows_count*26);
  c->flare_rows_count+=path_count;REQUIRE(cudaGetLastError());
 }
 return 0;
}
extern "C" __declspec(dllexport) int flare_resident_context_gpu(void*ptr,void*optix,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,float*out,double*results,int width,int height,double sw,double sh,int reset,int compact){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    (long long)rays*path_count>INT_MAX/11||width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane))return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<2||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 int total=rays*path_count,max_order=2;for(int i=0;i<path_count;i++)max_order=max(max_order,paths[9*i]);int capacity=count*(max_order+2)+4;
 if(!reset&&(c->frame_width!=width||c->frame_height!=height))return (int)cudaErrorInvalidValue;
 bool deferred=compact==2;
 if(deferred&&(results||out||c->flare_rows_count+path_count>c->flare_rows_limit))return (int)cudaErrorInvalidValue;
 REQUIRE(c->surfaces(s,count));
 cudaEvent_t*timing=nullptr;
 if(deferred){
  size_t need=3*(size_t)(c->deferred_calls+1);while(c->deferred_events.size()<need){cudaEvent_t event;REQUIRE(cudaEventCreate(&event));c->deferred_events.push_back(event);}
  timing=c->deferred_events.data()+3*c->deferred_calls++;REQUIRE(cudaEventRecord(timing[0],c->stream));
 }
 REQUIRE(c->reserve(c->r,c->rc,(size_t)total*11));REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));
 capacity=0;
 REQUIRE(c->cached(c->flare_o,c->flare_oc,c->flare_origins,origins,(size_t)rays*3));
 REQUIRE(c->cached(c->flare_a,c->flare_ac,c->flare_areas,areas,triangle_count));
 REQUIRE(c->cached(c->flare_nodes,c->flare_nc,c->flare_paths,paths,(size_t)path_count*9));
 REQUIRE(c->cached(c->flare_tri,c->flare_tc,c->flare_triangle_data,triangles,(size_t)triangle_count*3));
 V light={direction[0],direction[1],direction[2]};
 if(!c->trace_event)REQUIRE(cudaEventCreate(&c->trace_event));if(!c->raster_event)REQUIRE(cudaEventCreate(&c->raster_event));
 if(optix){int code=scene_flare_device(optix,c->stream,c->s,count,c->flare_o,rays,light,plane,c->flare_nodes,path_count,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,c->events,capacity);if(code)return code;}
 else {
  c->dag_used=false;c->dag_fallback=false;
  // With the certified Newton fast path for polynomial aspheres, shared path
  // prefixes beat independent streaming from 32 paths up for every surface kind.
  if(c->transport_mode==1||(c->transport_mode==2&&path_count>=32)){
   e=c->model_flags?c->trace_dag<true>(count,rays,direction,plane,paths,path_count):c->trace_dag<false>(count,rays,direction,plane,paths,path_count);
   if(e!=cudaSuccess){if(e!=cudaErrorMemoryAllocation)return (int)e;c->dag_fallback=true;}
  }
  if(!c->dag_used)flare_batch_kernel<<<(total+127)/128,128,0,c->stream>>>(c->s,count,c->flare_o,rays,light,plane,c->flare_nodes,path_count,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,nullptr,0);
 }
 REQUIRE(cudaGetLastError());REQUIRE(cudaEventRecord(c->trace_event,c->stream));if(timing)REQUIRE(cudaEventRecord(timing[1],c->stream));if(reset){REQUIRE(cudaMemsetAsync(c->f,0,(size_t)width*height*3*sizeof(float),c->stream));c->frame_width=width;c->frame_height=height;c->precise.active=false;}
 REQUIRE(c->raster(c->r,rays,c->flare_tri,c->flare_a,triangle_count,path_count,c->f,width,height,sw,sh,color));
 REQUIRE(cudaGetLastError());REQUIRE(cudaEventRecord(c->raster_event,c->stream));if(timing)REQUIRE(cudaEventRecord(timing[2],c->stream));
 if(deferred){
  flare_summary_kernel<<<path_count,FLARE_SUMMARY_THREADS,0,c->stream>>>(c->r,rays,c->flare_tri,c->flare_a,triangle_count,sw,sh,c->flare_rows+(size_t)c->flare_rows_count*26);
  c->flare_rows_count+=path_count;REQUIRE(cudaGetLastError());return 0;
 }
 if(results&&compact){REQUIRE(c->reserve(c->transport,c->transport_capacity,(size_t)path_count*26));
  flare_summary_kernel<<<path_count,FLARE_SUMMARY_THREADS,0,c->stream>>>(c->r,rays,c->flare_tri,c->flare_a,triangle_count,sw,sh,c->transport);
  REQUIRE(cudaGetLastError());REQUIRE(c->download(results,c->transport,(size_t)path_count*26*sizeof(double)));}
 else if(results)REQUIRE(c->download(results,c->r,(size_t)total*11*sizeof(double)));
 if(out)REQUIRE(c->download(out,c->f,(size_t)width*height*3*sizeof(float)));
 if(!results&&!out){REQUIRE(cudaEventRecord(c->end_event,c->stream));REQUIRE(cudaStreamSynchronize(c->stream));}
 if(cudaEventElapsedTime(&c->last_trace_ms,c->begin_event,c->trace_event)!=cudaSuccess)c->last_trace_ms=0;
 if(cudaEventElapsedTime(&c->last_raster_ms,c->trace_event,c->raster_event)!=cudaSuccess)c->last_raster_ms=0;
 if(cudaEventElapsedTime(&c->last_download_ms,c->raster_event,c->end_event)!=cudaSuccess)c->last_download_ms=0;
 cudaGetLastError();return 0;
}

extern "C" __declspec(dllexport) int flare_context_gpu(void*ptr,void*optix,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,float*out,double*results,int width,int height,double sw,double sh){
 return flare_resident_context_gpu(ptr,optix,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,results,width,height,sw,sh,1,0);
}
extern "C" __declspec(dllexport) int frame_read_context_gpu(void*ptr,float*out,int width,int height){
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c||!out||width<1||height<1||width!=c->frame_width||height!=c->frame_height)return (int)cudaErrorInvalidValue;cudaError_t e;
 REQUIRE(c->start_timing());
 if(c->precise.active){int n=width*height*3;precise_frame_read_kernel<<<(n+255)/256,256,0,c->stream>>>(c->precise.data,c->f,n);REQUIRE(cudaGetLastError());}
 REQUIRE(c->download(out,c->f,(size_t)width*height*3*sizeof(float)));return 0;
}
extern "C" __declspec(dllexport) int flare_vertices_context_gpu(void*ptr,void*optix,const double*s,int count,const double*origins,const int*paths,int rays,const double*direction,double plane,double*results){
 if(!ptr||!s||!origins||!paths||!direction||!results||count<1||count>INT_MAX/SURFACE_STRIDE||rays<1||rays>600000||!isfinite(plane))return (int)cudaErrorInvalidValue;
 int max_order=2;for(int i=0;i<rays;i++){const int*p=paths+9*i;if(p[0]<2||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;max_order=max(max_order,p[0]);for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;for(int i=0;i<3;i++)if(!isfinite(direction[i]))return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;int capacity=count*(max_order+2)+4;
 REQUIRE(c->surfaces(s,count));REQUIRE(c->reserve(c->o,c->oc,(size_t)rays*3));REQUIRE(c->reserve(c->path,c->pc,(size_t)rays*9));REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*11));
 capacity=0;
 REQUIRE(cudaMemcpyAsync(c->o,origins,(size_t)rays*3*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->path,paths,(size_t)rays*9*sizeof(int),cudaMemcpyHostToDevice,c->stream));
 V light={direction[0],direction[1],direction[2]};
 if(optix){int code=scene_flare_device(optix,c->stream,c->s,count,c->o,rays,light,plane,c->path,0,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,c->events,capacity);if(code)return code;}
 else flare_batch_kernel<<<(rays+127)/128,128,0,c->stream>>>(c->s,count,c->o,rays,light,plane,c->path,1,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r,c->events,capacity,true);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(results,c->r,(size_t)rays*11*sizeof(double)));return 0;
}
extern "C" __declspec(dllexport) int raster_footprints_context_gpu(void*ptr,const double*results,int rays,const int*triangles,const double*areas,int triangle_count,const double*color,float*out,int width,int height,double sw,double sh){
 if(!ptr||!results||!triangles||!areas||!color||!out||rays<3||rays>INT_MAX/11||triangle_count<1||triangle_count>INT_MAX/3||width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;for(int i=0;i<3;i++)if(!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->start_timing());REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*11));REQUIRE(c->reserve(c->triangles,c->triangle_capacity,(size_t)triangle_count*3));REQUIRE(c->reserve(c->d,c->dc,triangle_count));REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));
 c->triangle_data.clear();
 REQUIRE(cudaMemcpyAsync(c->r,results,(size_t)rays*11*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->triangles,triangles,(size_t)triangle_count*3*sizeof(int),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemcpyAsync(c->d,areas,(size_t)triangle_count*sizeof(double),cudaMemcpyHostToDevice,c->stream));REQUIRE(cudaMemsetAsync(c->f,0,(size_t)width*height*3*sizeof(float),c->stream));
 REQUIRE(c->reserve(c->precise.data,c->precise.capacity,(size_t)width*height*3));
 REQUIRE(cudaMemsetAsync(c->precise.data,0,(size_t)width*height*3*sizeof(double),c->stream));
 c->precise.active=true;c->frame_width=width;c->frame_height=height;
 REQUIRE(c->raster_precise(c->r,rays,c->triangles,c->d,triangle_count,width,height,sw,sh,color));
 precise_frame_read_kernel<<<(width*height*3+255)/256,256,0,c->stream>>>(c->precise.data,c->f,width*height*3);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->f,(size_t)width*height*3*sizeof(float)));return 0;
}
__global__ void bokeh_project_kernel(const double*exit,const double*params,int rays,int bands,double z,double cx,double cy,const double*barrel,int count,double*out){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays*bands)return;int band=i/rays;
 double*q=out+11*i;project_exit(exit+9*i,z,params[2*band],params[2*band+1],barrel,count,q);q[0]-=cx;q[1]-=cy;
}
__global__ void bokeh_scale_kernel(const double*image,float*out,int count,double factor){int i=blockIdx.x*blockDim.x+threadIdx.x;if(i<count)out[i]=(float)(image[i]*factor);}
extern "C" __declspec(dllexport) int bokeh_reconstruct_context_gpu(void*ptr,const double*exit,int rays,int bands,const int*triangles,const double*areas,int triangle_count,const double*params,const double*colors,const double*barrel,int bcount,double z,const double*bounds,float*out,int pixels){
 if(!ptr||!exit||!triangles||!areas||!params||!colors||!bounds||!out||rays<3||bands<1||bands>64||(long long)rays*bands>INT_MAX/11||triangle_count<1||triangle_count>INT_MAX/3||bcount<0||bcount>INT_MAX/4||pixels<1||(long long)pixels*pixels>INT_MAX/3||!isfinite(z))return (int)cudaErrorInvalidValue;
 for(int k=0;k<4;k++)if(!isfinite(bounds[k]))return (int)cudaErrorInvalidValue;
 double sw=bounds[1]-bounds[0],sh=bounds[3]-bounds[2];if(sw<=0||sh<=0)return (int)cudaErrorInvalidValue;
 for(int k=0;k<bands;k++)if(!isfinite(params[2*k])||params[2*k]<=0||!isfinite(params[2*k+1])||params[2*k+1]<0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;
 REQUIRE(c->start_timing());REQUIRE(c->cached(c->bokeh_exit,c->bokeh_capacity,c->bokeh_data,exit,(size_t)rays*bands*9));
 REQUIRE(c->cached(c->bokeh_params,c->bokeh_pc,c->bokeh_parameter_data,params,(size_t)bands*2));
 REQUIRE(c->cached(c->triangles,c->triangle_capacity,c->triangle_data,triangles,(size_t)triangle_count*3));
 REQUIRE(c->cached(c->flare_a,c->flare_ac,c->flare_areas,areas,triangle_count));
 if(bcount)REQUIRE(c->cached(c->barrel,c->barrel_capacity,c->barrel_data,barrel,(size_t)bcount*4));c->barrel_count=bcount;
 REQUIRE(c->reserve(c->r,c->rc,(size_t)rays*bands*11));REQUIRE(c->reserve(c->f,c->fc,(size_t)pixels*pixels*3));
 // Integrate the same per-vertex power as the CPU before scaling to pixel flux.
 c->precise.active=false;c->frame_width=c->frame_height=0;
 REQUIRE(c->reserve(c->precise.data,c->precise.capacity,(size_t)pixels*pixels*3));
 REQUIRE(cudaMemsetAsync(c->precise.data,0,(size_t)pixels*pixels*3*sizeof(double),c->stream));
 bokeh_project_kernel<<<(rays*bands+127)/128,128,0,c->stream>>>(c->bokeh_exit,c->bokeh_params,rays,bands,z,(bounds[0]+bounds[1])*.5,(bounds[2]+bounds[3])*.5,c->barrel,bcount,c->r);
 for(int k=0;k<bands;k++)REQUIRE(c->raster_precise(c->r+(size_t)k*rays*11,rays,c->triangles,c->flare_a,triangle_count,pixels,pixels,sw,sh,colors+3*k));
 bokeh_scale_kernel<<<(pixels*pixels*3+255)/256,256,0,c->stream>>>(c->precise.data,c->f,pixels*pixels*3,sw*sh/(pixels*pixels));
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->f,(size_t)pixels*pixels*3*sizeof(float)));return 0;
}
__device__ inline double summary_combine(int k,double a,double b){return k==17||k==19?fmin(a,b):k==18||k==20||k==23?fmax(a,b):a+b;}
__global__ void flare_summary_kernel(const double*r,int rays,const int*triangles,const double*areas,int triangle_count,double sw,double sh,double*out){
 // One block per path. Status counts go to a shared histogram so the other
 // accumulators stay in registers; warp shuffles then shared memory reduce them.
 int path=blockIdx.x,thread=threadIdx.x;double v[26]={};v[17]=v[19]=INFINITY;v[18]=v[20]=-INFINITY;
 __shared__ unsigned status_counts[13];__shared__ double partial[26][FLARE_SUMMARY_THREADS/32];
 if(thread<13)status_counts[thread]=0;__syncthreads();
 const double*details=r+(size_t)path*rays*11;
 for(int i=thread;i<rays;i+=blockDim.x){const double*q=details+11*i;v[0]++;int status=(int)q[9];if(status>=0&&status<=12)atomicAdd(status_counts+status,1u);
  if(q[8]){v[17]=fmin(v[17],q[0]);v[18]=fmax(v[18],q[0]);v[19]=fmin(v[19],q[1]);v[20]=fmax(v[20],q[1]);if(fabs(q[0])<=sw*.5&&fabs(q[1])<=sh*.5)v[21]++;v[23]=fmax(v[23],q[7]);}}
 for(int i=thread;i<triangle_count;i+=blockDim.x){const int*idx=triangles+3*i;const double*a=details+11*idx[0],*b=details+11*idx[1],*c=details+11*idx[2];v[25]++;if(!a[8]||!b[8]||!c[8]){if(a[8]||b[8]||c[8])v[24]++;continue;}
  double energy=areas[i]*(a[7]+b[7]+c[7])/3.,cx=(a[0]+b[0]+c[0])/3,cy=(a[1]+b[1]+c[1])/3;v[22]+=energy;v[15]+=energy*cx;v[16]+=energy*cy;
  double ax=.5-a[0]/sw,ay=.5+a[1]/sh,bx=.5-b[0]/sw,by=.5+b[1]/sh,dx=.5-c[0]/sw,dy=.5+c[1]/sh,det=(bx-ax)*(dy-ay)-(by-ay)*(dx-ax);
  // Nearly every triangle lies wholly on or off the sensor: only one crossing
  // its edge needs the FP64 polygon clip.
  double lx=fmin(ax,fmin(bx,dx)),hx=fmax(ax,fmax(bx,dx)),ly=fmin(ay,fmin(by,dy)),hy=fmax(ay,fmax(by,dy));
  double fraction=fabs(det)<1e-16?(fabs(cx)<=sw*.5&&fabs(cy)<=sh*.5?1.:0.):lx>=0&&hx<=1&&ly>=0&&hy<=1?1.:hx<=0||lx>=1||hy<=0||ly>=1?0.:fmin(1.,triangle_boundary_area(ax,ay,bx,by,dx,dy,0,0)*2/fabs(det));v[14]+=energy*fraction;
 }
 int lane=thread%32,warp=thread/32,warps=blockDim.x/32;
 #pragma unroll
 for(int k=0;k<26;k++){if(k>=1&&k<=13)continue;double value=v[k];for(int offset=16;offset;offset/=2)value=summary_combine(k,value,__shfl_down_sync(0xffffffffu,value,offset));if(!lane)partial[k][warp]=value;}
 __syncthreads();
 if(warp==0){
  #pragma unroll
  for(int k=0;k<26;k++){if(k>=1&&k<=13)continue;double value=lane<warps?partial[k][lane]:k==17||k==19?INFINITY:k==18||k==20||k==23?-INFINITY:0.;
   for(int offset=16;offset;offset/=2)value=summary_combine(k,value,__shfl_down_sync(0xffffffffu,value,offset));if(!lane)v[k]=value;}
  if(!lane){double*o=out+path*26;for(int k=0;k<26;k++)o[k]=k>=1&&k<=13?(double)status_counts[k-1]:isfinite(v[k])?v[k]:0.;if(v[22]>0){o[15]/=v[22];o[16]/=v[22];}}
 }
}
extern "C" __declspec(dllexport) int flare_summary_context_gpu(void*ptr,int rays,int paths,int triangles,double sw,double sh,double*out){
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c||!out||rays<1||paths<1||paths>2048||triangles<1||sw<=0||sh<=0||(size_t)rays*paths*11>c->rc||(size_t)triangles*3>c->flare_tc||(size_t)triangles>c->flare_ac)return (int)cudaErrorInvalidValue;cudaError_t e;
 REQUIRE(c->reserve(c->transport,c->transport_capacity,(size_t)paths*26));flare_summary_kernel<<<paths,FLARE_SUMMARY_THREADS,0,c->stream>>>(c->r,rays,c->flare_tri,c->flare_a,triangles,sw,sh,c->transport);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->transport,(size_t)paths*26*sizeof(double)));return 0;
}
#include "flare_adaptive.h"
extern "C" __declspec(dllexport) int flare_adaptive_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||!out||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||rays>600000||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane)||levels<1||levels>3)return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<2||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;
 if(!reset&&(c->frame_width!=width||c->frame_height!=height))return (int)cudaErrorInvalidValue;
 try{return (int)adaptive_flare(c,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel);}
 catch(const std::bad_alloc&){cudaStreamSynchronize(c->stream);return (int)cudaErrorMemoryAllocation;}
 catch(...){cudaStreamSynchronize(c->stream);return (int)cudaErrorInvalidValue;}
}
// Production area route: parametrized criteria, clipped boundaries, unknown measure, rim segments.
extern "C" __declspec(dllexport) int flare_production_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||!out||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||rays>600000||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane)||levels<1||levels>12||!settings)return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<2||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;
 if(!reset&&(c->frame_width!=width||c->frame_height!=height))return (int)cudaErrorInvalidValue;
 try{return (int)adaptive_flare(c,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,32);}
 catch(const std::bad_alloc&){cudaStreamSynchronize(c->stream);return (int)cudaErrorMemoryAllocation;}
 catch(...){cudaStreamSynchronize(c->stream);return (int)cudaErrorInvalidValue;}
}
extern "C" __declspec(dllexport) int flare_production_v2_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||!out||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||rays>600000||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane)||levels<1||levels>12||!settings)return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<2||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<12;i++)if(!isfinite(settings[i]))return (int)cudaErrorInvalidValue;
 if(settings[0]!=2||settings[9]<0||settings[9]>rays-3||settings[10]<=0||settings[11]<=0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;
 if(!reset&&(c->frame_width!=width||c->frame_height!=height))return (int)cudaErrorInvalidValue;
 try{return (int)adaptive_flare(c,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,40);}
 catch(const std::bad_alloc&){cudaStreamSynchronize(c->stream);return (int)cudaErrorMemoryAllocation;}
 catch(...){cudaStreamSynchronize(c->stream);return (int)cudaErrorInvalidValue;}
}
// Area maps: point-source launch rule (bokeh lights) on the same production engine.
extern "C" __declspec(dllexport) int area_maps_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings,const double*maps){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||!out||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||rays>600000||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane)||levels<1||levels>12||!settings||!maps)return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<0||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<12;i++)if(!isfinite(settings[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const double*m=maps+12*i;for(int k=0;k<11;k++)if(!isfinite(m[k]))return (int)cudaErrorInvalidValue;if(m[2]<=0||m[10]<0)return (int)cudaErrorInvalidValue;}
 if((settings[0]!=2&&settings[0]!=3)||settings[9]<0||settings[9]>rays-3||settings[10]<=0||settings[11]<=0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;
 if(!reset&&(c->frame_width!=width||c->frame_height!=height))return (int)cudaErrorInvalidValue;
 try{return (int)adaptive_flare(c,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,40,maps);}
 catch(const std::bad_alloc&){cudaStreamSynchronize(c->stream);return (int)cudaErrorMemoryAllocation;}
 catch(...){cudaStreamSynchronize(c->stream);return (int)cudaErrorInvalidValue;}
}
// Area maps v2: 32-double maps with a role (0 aperture/point source, 1 object area to a fixed aperture target).
static int area_maps_role_context(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings,const double*maps,int stride){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||!out||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||rays>600000||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane)||levels<1||levels>12||!settings||!maps)return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<0||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<12;i++)if(!isfinite(settings[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const double*m=maps+stride*i;for(int k=0;k<stride;k++)if(!isfinite(m[k]))return (int)cudaErrorInvalidValue;if(stride==35&&(m[32]<0||m[33]<0||m[34]<0))return (int)cudaErrorInvalidValue;if(m[31]!=0&&m[31]!=1)return (int)cudaErrorInvalidValue;if(m[31]==1){if(m[9]<=0||m[16]<0||m[17]<0||m[17]>6||m[30]<0)return (int)cudaErrorInvalidValue;continue;}if(m[2]<=0||m[10]<0)return (int)cudaErrorInvalidValue;}
 if((settings[0]!=2&&settings[0]!=3)||settings[9]<0||settings[9]>rays-3||settings[10]<=0||settings[11]<=0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;
 if(!reset&&(c->frame_width!=width||c->frame_height!=height))return (int)cudaErrorInvalidValue;
 try{return (int)adaptive_flare(c,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,40,maps,stride);}
 catch(const std::bad_alloc&){cudaStreamSynchronize(c->stream);return (int)cudaErrorMemoryAllocation;}
 catch(...){cudaStreamSynchronize(c->stream);return (int)cudaErrorInvalidValue;}
}
extern "C" __declspec(dllexport) int area_maps_v2_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings,const double*maps){
 return area_maps_role_context(ptr,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,maps,32);
}
extern "C" __declspec(dllexport) int area_maps_colored_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings,const double*maps){
 return area_maps_role_context(ptr,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,maps,35);
}
// Textured area maps: role-0/1 maps whose radiance is a bilinear RGB texture (texel coordinates
// affine in launch coordinates, constant surround outside) integrated exactly per pixel preimage.
extern "C" __declspec(dllexport) int area_maps_textured_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings,const double*maps,const double*texture_rgb,int texture_w,int texture_h,const double*texture_affine,int map_stride){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||!out||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||rays>600000||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane)||levels<1||levels>12||!settings||!maps||!texture_rgb||!texture_affine||(map_stride!=32&&map_stride!=64)||texture_w<2||texture_h<2||(long long)texture_w*texture_h>(1ll<<26))return (int)cudaErrorInvalidValue;
 for(long long i=0;i<3ll*texture_w*texture_h;i++)if(!isfinite(texture_rgb[i])||texture_rgb[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<9;i++)if(!isfinite(texture_affine[i])||(i>=6&&texture_affine[i]<0))return (int)cudaErrorInvalidValue;if(!(texture_affine[0]*texture_affine[3]-texture_affine[1]*texture_affine[2]!=0))return (int)cudaErrorInvalidValue;
 LaunchTexture texture{texture_rgb,texture_w,texture_h,texture_affine[0],texture_affine[1],texture_affine[2],texture_affine[3],texture_affine[4],texture_affine[5],{texture_affine[6],texture_affine[7],texture_affine[8]}};
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<0||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<12;i++)if(!isfinite(settings[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const double*m=maps+(size_t)map_stride*i;for(int k=0;k<map_stride;k++)if(!isfinite(m[k]))return (int)cudaErrorInvalidValue;if(m[31]!=1)return (int)cudaErrorInvalidValue;if(map_stride==64){if(m[32]<0||m[32]>6||m[32]!=floor(m[32]))return (int)cudaErrorInvalidValue;for(int k=0;k<(int)m[32];k++){const double*q=m+33+5*k;if(!(q[1]<q[2])||!(q[3]<q[4]))return (int)cudaErrorInvalidValue;}}if(m[31]==1){if(m[9]<=0||m[16]<0||m[17]<0||m[17]>6||m[30]<0)return (int)cudaErrorInvalidValue;continue;}if(m[2]<=0||m[10]<0)return (int)cudaErrorInvalidValue;}
 if((settings[0]!=2&&settings[0]!=3)||settings[9]<0||settings[9]>rays-3||settings[10]<=0||settings[11]<=0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;
 if(!reset&&(c->frame_width!=width||c->frame_height!=height))return (int)cudaErrorInvalidValue;
 try{return (int)adaptive_flare(c,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,40,maps,map_stride,false,&texture);}
 catch(const std::bad_alloc&){cudaStreamSynchronize(c->stream);return (int)cudaErrorMemoryAllocation;}
 catch(...){cudaStreamSynchronize(c->stream);return (int)cudaErrorInvalidValue;}
}
extern "C" __declspec(dllexport) int adaptive_phase_times_gpu(double*out,int reset){if(!out)return (int)cudaErrorInvalidValue;for(int i=0;i<6;i++){out[i]=adaptive_phases[i];if(reset)adaptive_phases[i]=0;}return 0;}
// Integral-only area maps: summaries (44 columns, all-valid landing extrema 40..43), no frame
// or raster; roles 0, 1 and 2 (camera node: reverse, masked object plane).
extern "C" __declspec(dllexport) int area_integrals_context_gpu(void*ptr,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,const double*settings,const double*maps){
 if(!ptr||!s||!origins||!direction||!paths||!triangles||!areas||!color||!out||count<1||count>INT_MAX/SURFACE_STRIDE||rays<3||rays>600000||path_count<1||path_count>2048||triangle_count<1||triangle_count>INT_MAX/3||
    width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||!isfinite(plane)||levels<1||levels>12||!settings||!maps)return (int)cudaErrorInvalidValue;
 for(int i=0;i<rays*3;i++)if(!isfinite(origins[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<3;i++)if(!isfinite(direction[i])||!isfinite(color[i])||color[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count;i++)if(!isfinite(areas[i])||areas[i]<0)return (int)cudaErrorInvalidValue;
 for(int i=0;i<triangle_count*3;i++)if(triangles[i]<0||triangles[i]>=rays)return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const int*p=paths+9*i;if(p[0]<0||p[0]>8||p[0]%2)return (int)cudaErrorInvalidValue;for(int j=1;j<=p[0];j++)if(p[j]<0||p[j]>=count)return (int)cudaErrorInvalidValue;}
 for(int i=0;i<12;i++)if(!isfinite(settings[i]))return (int)cudaErrorInvalidValue;
 for(int i=0;i<path_count;i++){const double*m=maps+32*i;for(int k=0;k<32;k++)if(!isfinite(m[k]))return (int)cudaErrorInvalidValue;if(m[31]!=0&&m[31]!=1&&m[31]!=2)return (int)cudaErrorInvalidValue;if(m[31]==2){if(m[5]<=0||m[7]<0||m[8]<0||m[8]>3||m[24]<=0)return (int)cudaErrorInvalidValue;continue;}if(m[31]==1){if(m[9]<=0||m[16]<0||m[17]<0||m[17]>6||m[30]<0)return (int)cudaErrorInvalidValue;continue;}if(m[2]<=0||m[10]<0)return (int)cudaErrorInvalidValue;}
 if((settings[0]!=2&&settings[0]!=3)||settings[9]<0||settings[9]>rays-3||settings[10]<=0||settings[11]<=0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;

 try{return (int)adaptive_flare(c,s,count,origins,rays,direction,plane,paths,path_count,triangles,areas,triangle_count,color,out,width,height,sw,sh,levels,reset,cancel,settings,44,maps,32,true);}
 catch(const std::bad_alloc&){cudaStreamSynchronize(c->stream);return (int)cudaErrorMemoryAllocation;}
 catch(...){cudaStreamSynchronize(c->stream);return (int)cudaErrorInvalidValue;}
}
__global__ void fast_grid_kernel(const double*data,int bands,int depths,int rays,int fields,const float*chart,int cw,int ch,double physical_width,int scene,float*out,int width,int height){
 // Eight adjacent lanes share one pixel's pupil integral. Geometry remains
 // FP64; only the final image is FP32, as in the scalar reference.
 int i=(blockIdx.x*blockDim.x+threadIdx.x)/8,lane=threadIdx.x%8;if(i>=width*height)return;const double*rgb=data+(size_t)bands*depths*fields*rays*3;V color=fast_grid_pixel(data,rgb,bands,depths,rays,chart,cw,ch,physical_width,scene,i,width,height,fields,rgb[bands*3],rgb[bands*3+1],lane,8);
 unsigned mask=__activemask();for(int offset=4;offset;offset/=2){color.x+=__shfl_down_sync(mask,color.x,offset,8);color.y+=__shfl_down_sync(mask,color.y,offset,8);color.z+=__shfl_down_sync(mask,color.z,offset,8);}if(lane==0){out[i*3]=(float)color.x;out[i*3+1]=(float)color.y;out[i*3+2]=(float)color.z;}
}
extern "C" __declspec(dllexport) int fast_grid_context_gpu(void*ptr,const double*data,int bands,int depths,int rays,int fields,int scene,float*out,int width,int height,double physical_width){
 if(!ptr||!data||!out||bands<1||bands>64||depths<1||depths>5||rays<1||rays>128||(fields!=117&&fields!=425&&fields!=825)||width<1||height<1||(long long)width*height>INT_MAX/3||scene<0||scene>2||!isfinite(physical_width)||physical_width<=0)return (int)cudaErrorInvalidValue;
 auto lease=gpu_sessions.get(ptr);GPUContext*c=lease.get();if(!c)return (int)cudaErrorInvalidResourceHandle;cudaError_t e;size_t size=(size_t)bands*depths*fields*rays*3+(bands+1)*3;
 REQUIRE(c->start_timing());REQUIRE(c->reserve(c->fast_models,c->fast_capacity,size));REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));
 if(c->fast_data.size()!=size||memcmp(c->fast_data.data(),data,size*sizeof(double))){REQUIRE(cudaMemcpyAsync(c->fast_models,data,size*sizeof(double),cudaMemcpyHostToDevice,c->stream));c->fast_data.assign(data,data+size);}
 if(scene==0&&!c->chart)return (int)cudaErrorInvalidValue;
 fast_grid_kernel<<<((long long)width*height*8+127)/128,128,0,c->stream>>>(c->fast_models,bands,depths,rays,fields,c->chart,c->cw,c->ch,physical_width,scene,c->f,width,height);
 REQUIRE(cudaGetLastError());REQUIRE(c->download(out,c->f,(size_t)width*height*3*sizeof(float)));return 0;
}
