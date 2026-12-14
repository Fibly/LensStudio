#include <pybind11/pybind11.h>
#include <pybind11/numpy.h>
#include <pybind11/stl.h>
#include <climits>
#include <algorithm>
#include <array>
#ifdef _OPENMP
#include <omp.h>
#include <vector>
#endif
inline int preview_threads(){
#ifdef _OPENMP
 return std::min(4,omp_get_max_threads());
#else
 return 1;
#endif
}
using std::isfinite;
#include "optics.h"
#include "aim_cache.h"
#include "aim_certification.h"
#include "aiming.h"
#include "physical.h"
#include "footprint.h"
#include "source_scene.h"
#include "enclosing_circle.h"
#include "fast_grid.h"
#include <complex>
namespace py=pybind11;
using Array=py::array_t<double,py::array::c_style|py::array::forcecast>;
#include "scene_bvh.h"
// One immutable chart belongs to one packed prescription, origin and stop.
// Python can retain it across small cancellable batches without global state.
struct ReverseAimMap {
 std::vector<double> surfaces;std::vector<ReachableSeed> seeds;V source;int count,stop;
 ReverseAimMap(Array packed,Array origin,int index){
  auto s=packed.request(),o=origin.request();
  if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||s.shape[0]<1||s.shape[0]>INT_MAX/SURFACE_STRIDE||index<0||index>=s.shape[0]||o.size!=3)throw py::value_error("Invalid reverse map inputs");
  const double*sp=(double*)s.ptr,*op=(double*)o.ptr;
  for(py::ssize_t i=0;i<s.size;i++)if(!isfinite(sp[i]))throw py::value_error("Non-finite reverse map surfaces");
  for(int i=0;i<3;i++)if(!isfinite(op[i]))throw py::value_error("Non-finite reverse map origin");
  surfaces.assign(sp,sp+s.size);source={op[0],op[1],op[2]};count=(int)s.shape[0];stop=index;
  {py::gil_scoped_release release;seeds=reachable_seeds(surfaces.data(),count,stop,source);}
 }
 py::array_t<double> aim(Array targets)const{
  auto t=targets.request();
  if(t.ndim!=2||t.shape[1]!=2||t.shape[0]>INT_MAX/4)throw py::value_error("Invalid reverse map targets");
  const double*xy=(double*)t.ptr;
  for(py::ssize_t i=0;i<t.size;i++)if(!isfinite(xy[i]))throw py::value_error("Non-finite reverse map target");
  py::array_t<double> result({t.shape[0],py::ssize_t(4)});double*r=result.mutable_data();
  {py::gil_scoped_release release;for(py::ssize_t i=0;i<t.shape[0];i++){
   V d={0,0,-1};int status=scientific_reverse(surfaces.data(),count,stop,source,{xy[2*i],xy[2*i+1],0},seeds,d);
   r[4*i]=d.x;r[4*i+1]=d.y;r[4*i+2]=d.z;r[4*i+3]=status;
  }}return result;
 }
};
void validate(const py::buffer_info&s,const py::buffer_info&o,const py::buffer_info&d){
 if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||s.shape[0]<1||s.shape[0]>INT_MAX/SURFACE_STRIDE||o.ndim!=2||o.shape[1]!=3||d.ndim!=2||d.shape[0]!=o.shape[0]||d.shape[1]!=3||o.shape[0]>INT_MAX/9)throw py::value_error("Invalid ray/surface arrays");
 const double*sp=(double*)s.ptr;for(py::ssize_t i=0;i<s.size;i++)if(!isfinite(sp[i]))throw py::value_error("Non-finite surface data");
 const double*op=(double*)o.ptr,*dp=(double*)d.ptr;
 for(py::ssize_t i=0;i<o.shape[0];i++){
  for(int j=0;j<3;j++)if(!isfinite(op[3*i+j])||!isfinite(dp[3*i+j]))throw py::value_error("Non-finite ray");
  double norm=dp[3*i]*dp[3*i]+dp[3*i+1]*dp[3*i+1]+dp[3*i+2]*dp[3*i+2];if(norm<=0||!isfinite(norm))throw py::value_error("Invalid ray direction");
 }
}
py::array_t<double> trace(Array surfaces,Array origins,Array directions,double image,int gi,int gj,bool reverse){
 auto s=surfaces.request(),o=origins.request(),d=directions.request();
 validate(s,o,d);
 if((gi!=-1||gj!=-1) && (gi<0||gj<=gi||gj>=s.shape[0]||((double*)s.ptr)[SURFACE_STRIDE*gi+8]==4||((double*)s.ptr)[SURFACE_STRIDE*gj+8]==4))throw py::value_error("Invalid reflection pair");

 py::array_t<double> result({o.shape[0],py::ssize_t(9)});auto*r=result.mutable_data();auto*op=(double*)o.ptr;auto*dp=(double*)d.ptr;
 {py::gil_scoped_release release;
#pragma omp parallel for if(o.shape[0]>=1024) num_threads(preview_threads())
 for(int i=0;i<o.shape[0];i++)raytrace((double*)s.ptr,(int)s.shape[0],{op[3*i],op[3*i+1],op[3*i+2]},unit({dp[3*i],dp[3*i+1],dp[3*i+2]}),image,gi,gj,reverse,r+9*i);}
 return result;
}
py::array_t<double> trace_path(Array surfaces,Array origins,Array directions,double image,std::vector<int> path){
 auto s=surfaces.request(),o=origins.request(),d=directions.request();
 validate(s,o,d);if(path.size()>8||path.size()%2)throw py::value_error("Invalid reflection order");
 for(size_t j=0;j<path.size();j++)if(path[j]<0||path[j]>=s.shape[0]||((double*)s.ptr)[SURFACE_STRIDE*path[j]+8]==4||(j && (j%2 ? path[j]>=path[j-1] : path[j]<=path[j-1])))throw py::value_error("Invalid reflection sequence");
 py::array_t<double> result({o.shape[0],py::ssize_t(9)});auto*r=result.mutable_data();auto*op=(double*)o.ptr;auto*dp=(double*)d.ptr;
 {py::gil_scoped_release release;
#pragma omp parallel for if(o.shape[0]>=1024) num_threads(preview_threads())
 for(int i=0;i<o.shape[0];i++)raytrace_path((double*)s.ptr,(int)s.shape[0],{op[3*i],op[3*i+1],op[3*i+2]},unit({dp[3*i],dp[3*i+1],dp[3*i+2]}),image,path.data(),(int)path.size(),false,r+9*i);}
 return result;
}
py::array_t<double> trace_segments(Array surfaces,Array origins,Array directions,double image){
 auto s=surfaces.request(),o=origins.request(),d=directions.request();validate(s,o,d);
 py::array_t<double> result({o.shape[0],s.shape[0]+2,py::ssize_t(3)});auto*r=result.mutable_data();std::fill(r,r+result.size(),NAN);
 const double*op=(double*)o.ptr,*dp=(double*)d.ptr;
 {py::gil_scoped_release release;for(py::ssize_t i=0;i<o.shape[0];i++){
  double out[9];raytrace_path((double*)s.ptr,(int)s.shape[0],{op[3*i],op[3*i+1],op[3*i+2]},unit({dp[3*i],dp[3*i+1],dp[3*i+2]}),image,nullptr,0,false,out,r+3*(s.shape[0]+2)*i);
 }}return result;
}
py::array_t<double> trace_detailed(Array surfaces,Array origins,Array directions,double image,bool reverse,bool clip){
 auto s=surfaces.request(),o=origins.request(),d=directions.request();validate(s,o,d);
 py::array_t<double> result({o.shape[0],py::ssize_t(11)});auto*r=result.mutable_data();auto*op=(double*)o.ptr;auto*dp=(double*)d.ptr;
 {py::gil_scoped_release release;
#pragma omp parallel for if(o.shape[0]>=1024) num_threads(preview_threads())
 for(int i=0;i<o.shape[0];i++)raytrace_path((double*)s.ptr,(int)s.shape[0],{op[3*i],op[3*i+1],op[3*i+2]},unit({dp[3*i],dp[3*i+1],dp[3*i+2]}),image,nullptr,0,reverse,r+11*i,nullptr,r+11*i+9,clip);}
 return result;
}
py::array_t<double> aim(Array surfaces,Array targets,int stop,Array source,bool infinite,double launch){
 auto s=surfaces.request(),t=targets.request(),v=source.request();
 if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||t.ndim!=2||t.shape[1]!=2||v.size!=3)throw py::value_error("Invalid aiming arrays");
 py::array_t<double> result({t.shape[0],py::ssize_t(9)});auto*r=result.mutable_data();auto*xy=(double*)t.ptr;auto*src=(double*)v.ptr;
 {py::gil_scoped_release release;
#pragma omp parallel for if(t.shape[0]>=1024) num_threads(preview_threads())
 for(int i=0;i<t.shape[0];i++)aim_ray((double*)s.ptr,stop,xy[2*i],xy[2*i+1],{src[0],src[1],src[2]},infinite,launch,r+9*i);}
 return result;
}
py::array_t<double> aim_reverse(Array surfaces,Array origins,Array targets,int stop){
 auto s=surfaces.request(),o=origins.request(),t=targets.request();
 if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||o.ndim!=2||o.shape[1]!=3||t.ndim!=2||t.shape[1]!=2||t.shape[0]!=o.shape[0])throw py::value_error("Invalid reverse aiming arrays");
 py::array_t<double> result({o.shape[0],py::ssize_t(4)});auto*r=result.mutable_data();auto*op=(double*)o.ptr;auto*xy=(double*)t.ptr;
 {py::gil_scoped_release release;
 V cached={NAN,NAN,NAN};std::vector<ReachableSeed> seeds;
 for(int i=0;i<o.shape[0];i++){V source={op[3*i],op[3*i+1],op[3*i+2]};
  if(source.x!=cached.x||source.y!=cached.y||source.z!=cached.z){seeds=reachable_seeds((double*)s.ptr,(int)s.shape[0],stop,source);cached=source;}
  V d={0,0,-1};int status=scientific_reverse((double*)s.ptr,(int)s.shape[0],stop,source,{xy[2*i],xy[2*i+1],0},seeds,d);
  r[4*i]=d.x;r[4*i+1]=d.y;r[4*i+2]=d.z;r[4*i+3]=status;}}
 return result;
}
using FloatArray=py::array_t<float,py::array::c_style|py::array::forcecast>;
void validate_estimate(const py::buffer_info&m,int width,int height){
 if(width<1||height<1||width>INT_MAX/3||height>INT_MAX/(width*3))throw py::value_error("Invalid estimate dimensions");
 const auto*data=(const double*)m.ptr;
 for(py::ssize_t i=0;i<m.size;i++)if(!isfinite(data[i])||fabs(data[i])>1e100)throw py::value_error("Non-finite or overflowing estimate data");
}
py::array_t<double> forward_seedmap(Array surfaces,Array origins,int stop,Array source,bool infinite,bool physical){
 auto s=surfaces.request(),o=origins.request(),v=source.request();
 if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||o.ndim!=2||o.shape[1]!=3||v.size!=3)throw py::value_error("Invalid seed arrays");
 py::array_t<double> result({o.shape[0],py::ssize_t(5)});auto*r=result.mutable_data();std::fill(r,r+result.size(),NAN);auto*op=(double*)o.ptr,*src=(double*)v.ptr;
 {py::gil_scoped_release release;for(int i=0;i<o.shape[0];i++){
  V origin={op[3*i],op[3*i+1],op[3*i+2]},res;
  if(aim_residual((double*)s.ptr,stop,origin,{src[0],src[1],src[2]},infinite,{0,0,0},res,physical)){
   r[5*i]=origin.x;r[5*i+1]=origin.y;r[5*i+2]=origin.z;r[5*i+3]=res.x;r[5*i+4]=res.y;
  }
 }}return result;
}
py::array_t<double> aim_seeded(Array surfaces,Array targets,int stop,Array source,bool infinite,double launch,Array seeds){
 auto result=aim(surfaces,targets,stop,source,infinite,launch);auto s=surfaces.request(),t=targets.request(),v=source.request(),b=seeds.request();
 if(b.ndim!=2||b.shape[1]!=5)throw py::value_error("Invalid seed map");
 auto*r=result.mutable_data();auto*xy=(double*)t.ptr,*src=(double*)v.ptr,*map=(double*)b.ptr;V sourcev={src[0],src[1],src[2]};
 {py::gil_scoped_release release;for(int i=0;i<t.shape[0];i++){
  V target={xy[2*i],xy[2*i+1],0},candidates[9];int n=0;
  if(!r[9*i+7])candidates[n++]={r[9*i],r[9*i+1],r[9*i+2]};
  double best[8];int indices[8];for(int j=0;j<8;j++){best[j]=INFINITY;indices[j]=-1;}
  for(int k=0;k<b.shape[0];k++){double dx=map[5*k+3]-target.x,dy=map[5*k+4]-target.y,distance=dx*dx+dy*dy;
   for(int j=0;j<8;j++)if(distance<best[j]){for(int a=7;a>j;a--){best[a]=best[a-1];indices[a]=indices[a-1];}best[j]=distance;indices[j]=k;break;}
  }
  for(int j=0;j<8;j++)if(indices[j]>=0){int k=indices[j];V o;if(!forward_trust_seed((double*)s.ptr,stop,sourcev,infinite,target,{map[5*k],map[5*k+1],map[5*k+2]},o))candidates[n++]=o;}
  V geometric[9],transmitted[9];int roots=0,valid=0,mismatched=0;
  for(int j=0;j<n;j++){V residual;if(!aim_residual((double*)s.ptr,stop,candidates[j],sourcev,infinite,target,residual)||dot(residual,residual)>=1e-16)continue;
   bool duplicate=false;for(int k=0;k<roots;k++)duplicate|=dot(candidates[j]-geometric[k],candidates[j]-geometric[k])<1e-14;
   if(duplicate)continue;geometric[roots++]=candidates[j];V d=unit(infinite?sourcev:candidates[j]-sourcev),physical;
   if(physical_stop_residual((double*)s.ptr,(int)s.shape[0],stop,candidates[j],d,false,target,physical)&&dot(physical,physical)>=1e-16){mismatched++;continue;}
   double ray[9];raytrace_path((double*)s.ptr,(int)s.shape[0],candidates[j],d,NAN,nullptr,0,false,ray);
   if(ray[8])transmitted[valid++]=candidates[j];
  }
  if(valid>1){r[9*i+7]=12;continue;}
  if(valid==1||(roots==1&&!mismatched)){V origin=valid?transmitted[0]:geometric[0],d=unit(infinite?sourcev:origin-sourcev),res;
   aim_residual((double*)s.ptr,stop,origin,sourcev,infinite,target,res);r[9*i]=origin.x;r[9*i+1]=origin.y;r[9*i+2]=origin.z;r[9*i+3]=d.x;r[9*i+4]=d.y;r[9*i+5]=d.z;r[9*i+6]=infinite?dot(origin,d):sqrt(dot(origin-sourcev,origin-sourcev));r[9*i+7]=0;r[9*i+8]=sqrt(dot(res,res));
  }else r[9*i+7]=10;
 }}return result;
}
py::array_t<double> aim_reverse_jacobian(Array surfaces,Array origins,Array targets,int stop,py::object supplied){
 Array directions=supplied.is_none()?aim_reverse(surfaces,origins,targets,stop):py::cast<Array>(supplied);auto s=surfaces.request(),o=origins.request(),t=targets.request(),v=directions.request();
 if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||o.ndim!=2||o.shape[1]!=3||t.ndim!=2||t.shape[1]!=2||t.shape[0]!=o.shape[0]||v.ndim!=2||v.shape[1]!=4||v.shape[0]!=o.shape[0])throw py::value_error("Invalid reverse derivative arrays");
 for(auto info:{&s,&o,&t,&v})for(py::ssize_t j=0;j<info->size;j++)if(!isfinite(((double*)info->ptr)[j]))throw py::value_error("Non-finite reverse derivative data");
 const double*input=directions.data();for(py::ssize_t i=0;i<o.shape[0];i++)if(input[4*i+3]==0){double norm=input[4*i]*input[4*i]+input[4*i+1]*input[4*i+1]+input[4*i+2]*input[4*i+2];if(norm<=0||!isfinite(norm)||input[4*i+2]>=0)throw py::value_error("Invalid reverse direction");}
 py::array_t<double> result({o.shape[0],py::ssize_t(10)});auto*r=result.mutable_data();std::fill(r,r+result.size(),0.);auto*op=(double*)o.ptr,*xy=(double*)t.ptr;const double*d=directions.data();
 {py::gil_scoped_release release;for(int i=0;i<o.shape[0];i++){
  for(int j=0;j<4;j++)r[10*i+j]=d[4*i+j];if(d[4*i+3])continue;
  V direction=unit({d[4*i],d[4*i+1],d[4*i+2]}),slopes=direction*(-1/direction.z),res;double J[4];
  r[10*i]=direction.x;r[10*i+1]=direction.y;r[10*i+2]=direction.z;
  V source={op[3*i],op[3*i+1],op[3*i+2]},target={xy[2*i],xy[2*i+1],0},physical;
  bool cap=physical_stop_residual((double*)s.ptr,(int)s.shape[0],stop,source,direction,true,target,physical);
  if(cap&&dot(physical,physical)>=1e-16){r[10*i+3]=10;continue;}
  if(!reverse_jacobian((double*)s.ptr,(int)s.shape[0],stop,source,slopes,target,res,J,cap)){r[10*i+3]=5;continue;}
  if(!isfinite(res.x)||!isfinite(res.y)||dot(res,res)>=1e-16){r[10*i+3]=10;continue;}
  if(!isfinite(J[0])||!isfinite(J[1])||!isfinite(J[2])||!isfinite(J[3])){r[10*i+3]=5;continue;}
  double det=J[0]*J[3]-J[1]*J[2];if(fabs(det)<1e-18){r[10*i+3]=5;continue;}
  V a=unit_derivative(slopes,{J[3]/det,-J[2]/det,0}),b=unit_derivative(slopes,{-J[1]/det,J[0]/det,0});
  r[10*i+4]=a.x;r[10*i+5]=a.y;r[10*i+6]=a.z;r[10*i+7]=b.x;r[10*i+8]=b.y;r[10*i+9]=b.z;
 }}return result;
}
py::array_t<double> aim_candidates(Array surfaces,Array targets,int stop,Array source,bool infinite,double launch,Array seeds){
 auto s=surfaces.request(),t=targets.request(),v=source.request(),b=seeds.request();
 if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||s.shape[0]<1||stop<0||stop>=s.shape[0]||t.ndim!=2||t.shape[1]!=2||v.size!=3||b.ndim!=3||b.shape[0]!=t.shape[0]||b.shape[1]>32||b.shape[2]!=4)throw py::value_error("Invalid indexed aiming arrays");
 for(py::ssize_t j=0;j<s.size;j++)if(!isfinite(((double*)s.ptr)[j]))throw py::value_error("Non-finite surface");
 for(py::ssize_t j=0;j<t.size;j++)if(!isfinite(((double*)t.ptr)[j]))throw py::value_error("Non-finite target");
 for(int j=0;j<3;j++)if(!isfinite(((double*)v.ptr)[j]))throw py::value_error("Non-finite source");
 py::array_t<double> result({t.shape[0],py::ssize_t(9)});auto*r=result.mutable_data();auto*xy=(double*)t.ptr,*src=(double*)v.ptr,*map=(double*)b.ptr;
 {py::gil_scoped_release release;
 #pragma omp parallel for if(t.shape[0]>=128) num_threads(preview_threads())
 for(int i=0;i<t.shape[0];i++)aim_forward_candidates((double*)s.ptr,(int)s.shape[0],stop,{src[0],src[1],src[2]},infinite,launch,{xy[2*i],xy[2*i+1],0},map+i*b.shape[1]*4,(int)b.shape[1],r+9*i);
 }return result;
}
py::array_t<float> estimate_chart(Array model,std::vector<FloatArray> charts,double physical_width,int width,int height){
 auto m=model.request();if(m.ndim!=2||m.shape[0]!=117||m.shape[1]!=6||charts.empty()||!isfinite(physical_width)||physical_width<=0)throw py::value_error("Invalid estimate arrays");validate_estimate(m,width,height);
 std::vector<const float*>data;std::vector<int>ws,hs;
 for(auto&a:charts){auto b=a.request();if(b.ndim!=3||b.shape[2]!=3||b.shape[0]<1||b.shape[1]<1||b.size>INT_MAX)throw py::value_error("Invalid chart pyramid");data.push_back((float*)b.ptr);hs.push_back((int)b.shape[0]);ws.push_back((int)b.shape[1]);}
 py::array_t<float> result({height,width,3});float*out=result.mutable_data();const double*values=(double*)m.ptr;
 {py::gil_scoped_release release;
 auto sample=[&](int k,double px,double py,int channel){
  double u=px/physical_width+.5,v=.5-py/(physical_width*hs[k]/ws[k]);if(!isfinite(u)||!isfinite(v)||u<0||u>1||v<0||v>1)return .025;
  double x=u*(ws[k]-1),y=v*(hs[k]-1);int x0=(int)x,y0=(int)y,x1=std::min(x0+1,ws[k]-1),y1=std::min(y0+1,hs[k]-1);double tx=x-x0,ty=y-y0;const float*a=data[k];
  return (a[(y0*ws[k]+x0)*3+channel]*(1-tx)+a[(y0*ws[k]+x1)*3+channel]*tx)*(1-ty)+(a[(y1*ws[k]+x0)*3+channel]*(1-tx)+a[(y1*ws[k]+x1)*3+channel]*tx)*ty;
 };
 double pixel=physical_width/ws[0];
 #pragma omp parallel for if(height>=64) num_threads(preview_threads())
 for(int y=0;y<height;y++)for(int x=0;x<width;x++){
  double fx=(x+.5)/width*12,fy=(y+.5)/height*8;int ix=std::min((int)fx,11),iy=std::min((int)fy,7);double tx=fx-ix,ty=fy-iy;double v[6];
  for(int c=0;c<6;c++)v[c]=((1-tx)*values[(iy*13+ix)*6+c]+tx*values[(iy*13+ix+1)*6+c])*(1-ty)+((1-tx)*values[((iy+1)*13+ix)*6+c]+tx*values[((iy+1)*13+ix+1)*6+c])*ty;
  double disc=sqrt(fmax(0.,(v[2]-v[4])*(v[2]-v[4])+4*v[3]*v[3])),major=fmax(0.,(v[2]+v[4]+disc)*.5),minor=fmax(0.,(v[2]+v[4]-disc)*.5),angle=.5*atan2(2*v[3],v[2]-v[4]);
  int k=(int)std::min((double)charts.size()-1,fmax(0.,floor(log2(fmax(1.,sqrt(12*minor)/pixel)))));double blur=pow(pixel*pow(2.,k),2)/12;
  double u=sqrt(fmax(0.,major-blur)/.3),w=sqrt(fmax(0.,minor-blur)/.3),dx=u*cos(angle),dy=u*sin(angle),ex=-w*sin(angle),ey=w*cos(angle);
  for(int c=0;c<3;c++)out[(y*width+x)*3+c]=(float)(v[5]*(.4*sample(k,v[0],v[1],c)+.15*(sample(k,v[0]+dx,v[1]+dy,c)+sample(k,v[0]-dx,v[1]-dy,c)+sample(k,v[0]+ex,v[1]+ey,c)+sample(k,v[0]-ex,v[1]-ey,c))));
 }
 }return result;
}
// Fast-estimate blur only: 1/256 lookup spacing on erf's [-8,8] domain.
// Linear interpolation stays within 1.5e-6 of erf; reference optics use no lookup.
inline double estimated_erf(double x){
 static const auto table=[](){std::array<double,4097> a{};for(int i=0;i<=4096;i++)a[i]=erf(-8.+i/256.);return a;}();
 if(x<=-8.)return -1.;if(x>=8.)return 1.;double t=(x+8.)*256.;int i=(int)t;return table[i]+(t-i)*(table[i+1]-table[i]);
}
py::array_t<float> estimate_scene(Array models,int kind,int width,int height){
 auto m=models.request();if(m.ndim!=3||m.shape[1]!=117||m.shape[2]!=6||m.shape[0]<1||width<1||height<1||kind<0||kind>1)throw py::value_error("Invalid scene estimate");
 validate_estimate(m,width,height);if(m.shape[0]>INT_MAX/(117*6))throw py::value_error("Too many estimate depths");
 py::array_t<float> result({height,width,3});auto*out=result.mutable_data();const double*values=(double*)m.ptr;int depths=(int)m.shape[0];
 {py::gil_scoped_release release;
 #pragma omp parallel for if(height>=64) num_threads(preview_threads())
 for(int y=0;y<height;y++)for(int x=0;x<width;x++){
  double color[3]={.02,.03,.05},fx=(x+.5)/width*12,fy=(y+.5)/height*8;int ix=std::min((int)fx,11),iy=std::min((int)fy,7);double tx=fx-ix,ty=fy-iy;
  for(int j=0;j<depths;j++){
   double v[6];const double*a=values+j*117*6;
   for(int c=0;c<6;c++)v[c]=((1-tx)*a[(iy*13+ix)*6+c]+tx*a[(iy*13+ix+1)*6+c])*(1-ty)+((1-tx)*a[((iy+1)*13+ix)*6+c]+tx*a[((iy+1)*13+ix+1)*6+c])*ty;
   if(kind==0){
    double disc=sqrt(fmax(0.,(v[2]-v[4])*(v[2]-v[4])+4*v[3]*v[3])),minor=fmax(1e-8,(v[2]+v[4]-disc)*.5),angle=.5*atan2(2*v[3],v[2]-v[4]),sigma=sqrt(2*minor),extent=sqrt(2*disc),alpha=0.;
    for(int tap=-1;tap<=1;tap++){
     double px=v[0]+tap*extent*cos(angle)-(j-2)*65,py=v[1]+tap*extent*sin(angle);
     double coverage=.25*(estimated_erf((22-px)/sigma)-estimated_erf((-22-px)/sigma))*(estimated_erf((100-py)/sigma)-estimated_erf((-100-py)/sigma));alpha+=(tap==0?.5:.25)*coverage;
    }
    double object[3]={.2+.15*j,.7-.09*j,.5};for(int c=0;c<3;c++)color[c]=color[c]*(1-alpha)+object[c]*alpha;
    if(j==depths-1)for(int c=0;c<3;c++)color[c]*=v[5];
   }else{
    color[0]=.003*v[5];color[1]=.004*v[5];color[2]=.008*v[5];double vx=fmax(v[2]+4,1e-6),vy=fmax(v[4]+4,1e-6),det=fmax(vx*vy-v[3]*v[3],1e-12);
    for(int ixLight=-3;ixLight<=3;ixLight++)for(int iyLight=-2;iyLight<=2;iyLight++){
     double dx=v[0]-ixLight*80,dy=v[1]-iyLight*80,density=8/sqrt(det)*exp(-.5*(vy*dx*dx-2*v[3]*dx*dy+vx*dy*dy)/det)*v[5];
     color[0]+=12*density;color[1]+=(11+ixLight)*density;color[2]+=(11+3*iyLight)*density;
    }
   }
  }
  for(int c=0;c<3;c++)out[(y*width+x)*3+c]=(float)color[c];
 }}return result;
}
py::array_t<double> reverse_trace(Array surfaces,Array origins,Array targets,int stop,Array barrel){
 auto s=surfaces.request(),o=origins.request(),t=targets.request();
 if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||o.ndim!=2||o.shape[1]!=3||t.ndim!=2||t.shape[1]!=2||t.shape[0]!=o.shape[0])throw py::value_error("Invalid reverse arrays");
 auto b=barrel.request();if(b.ndim!=2||b.shape[1]!=4)throw py::value_error("Invalid barrel array");
 py::array_t<double> result({o.shape[0],py::ssize_t(12)});auto*r=result.mutable_data();std::fill(r,r+result.size(),0.);auto*op=(double*)o.ptr;auto*xy=(double*)t.ptr;
 {py::gil_scoped_release release;
#pragma omp parallel for if(o.shape[0]>=1024) num_threads(preview_threads())
 for(int i=0;i<o.shape[0];i++){
  V d={0,0,-1};V origin={op[3*i],op[3*i+1],op[3*i+2]};int status=reverse_aim_status((double*)s.ptr,(int)s.shape[0],stop,origin,xy[2*i],xy[2*i+1],d);
  if(status){r[12*i+9]=status;r[12*i+10]=stop;continue;}
  r[12*i+11]=d.z;raytrace_path((double*)s.ptr,(int)s.shape[0],origin,d,NAN,nullptr,0,true,r+12*i,nullptr,r+12*i+9,true,(double*)b.ptr,(int)b.shape[0]);
 }}return result;
}
py::tuple trace_events(Array surfaces,Array origins,Array directions,double image,std::vector<int> path,bool reverse,Array barrel,bool events_enabled){
 auto s=surfaces.request(),o=origins.request(),d=directions.request(),b=barrel.request();validate(s,o,d);
 if(b.ndim!=2||b.shape[1]!=4||path.size()>8||path.size()%2)throw py::value_error("Invalid system arrays");
 for(size_t k=0;k<path.size();k++)if(path[k]<0||path[k]>=s.shape[0]||((double*)s.ptr)[SURFACE_STRIDE*path[k]+8]==4||(k&&(k%2?path[k]>=path[k-1]:path[k]<=path[k-1])))throw py::value_error("Invalid reflection sequence");
 py::ssize_t capacity=events_enabled?s.shape[0]*(path.size()+2)+4:0;
 py::array_t<double> result({o.shape[0],py::ssize_t(11)}),events({o.shape[0],capacity,py::ssize_t(14)});py::array_t<int>counts(o.shape[0]);
 auto*r=result.mutable_data();auto*e=events.mutable_data();auto*c=counts.mutable_data();std::fill(c,c+o.shape[0],0);auto*op=(double*)o.ptr,*dp=(double*)d.ptr;
 {py::gil_scoped_release release;
#pragma omp parallel for if(o.shape[0]>=1024) num_threads(preview_threads())
 for(int i=0;i<o.shape[0];i++)raytrace_path((double*)s.ptr,(int)s.shape[0],{op[3*i],op[3*i+1],op[3*i+2]},unit({dp[3*i],dp[3*i+1],dp[3*i+2]}),image,path.data(),(int)path.size(),reverse,r+11*i,nullptr,r+11*i+9,true,(double*)b.ptr,(int)b.shape[0],events_enabled?e+i*capacity*14:nullptr,c+i);}
 return py::make_tuple(result,events,counts);
}
py::tuple physical_events(Array rays,Array events,py::array_t<int,py::array::c_style|py::array::forcecast> counts,Array metadata,Array layers,int flags,Array source,double wavelength,bool reverse){
 auto r=rays.request(),e=events.request(),c=counts.request(),m=metadata.request(),l=layers.request(),v=source.request();
 if(r.ndim!=2||r.shape[1]!=11||e.ndim!=3||e.shape[0]!=r.shape[0]||e.shape[2]!=14||c.ndim!=1||c.shape[0]!=r.shape[0]||m.ndim!=2||m.shape[1]!=6||m.shape[0]<1||l.ndim!=2||l.shape[1]!=3||v.size!=4||flags<0||flags>15||((flags&8)&&!(flags&2))||!isfinite(wavelength)||wavelength<=0)throw py::value_error("Invalid physical transport arrays");
 auto*rp=(double*)r.ptr,*ep=(double*)e.ptr,*mp=(double*)m.ptr,*lp=(double*)l.ptr,*vp=(double*)v.ptr;auto*cp=(int*)c.ptr;
 for(py::ssize_t i=0;i<m.shape[0];i++){const double*a=mp+6*i;for(int k=0;k<6;k++)if(!isfinite(a[k]))throw py::value_error("Non-finite model data");if(a[0]<0||a[1]<0||a[0]+a[1]>l.shape[0]||floor(a[0])!=a[0]||floor(a[1])!=a[1]||a[2]<0||a[3]<0||a[4]<-1||a[4]>1)throw py::value_error("Invalid model range");}
 for(py::ssize_t i=0;i<l.shape[0];i++){auto*a=lp+3*i;if(!isfinite(a[0])||!isfinite(a[1])||!isfinite(a[2])||a[0]<=0||a[1]<0||a[2]<0)throw py::value_error("Invalid passive layer data");}
 for(int k=0;k<4;k++)if(!isfinite(vp[k]))throw py::value_error("Invalid source Stokes");if(vp[0]<0||(vp[0]==0&&(vp[1]!=0||vp[2]!=0||vp[3]!=0))||(vp[0]>0&&hypot(hypot(vp[1]/vp[0],vp[2]/vp[0]),vp[3]/vp[0])>1+1e-12))throw py::value_error("Invalid source Stokes");
 for(py::ssize_t i=0;i<r.shape[0];i++){if(cp[i]<0||cp[i]>e.shape[1])throw py::value_error("Invalid physical event count");for(int k=0;k<11;k++)if(!isfinite(rp[11*i+k]))throw py::value_error("Non-finite physical ray");for(int j=0;j<cp[i];j++){auto*a=ep+14*(i*e.shape[1]+j);for(int k=0;k<14;k++)if(!isfinite(a[k]))throw py::value_error("Non-finite physical event");if(a[0]<0||a[0]>=m.shape[0]||floor(a[0])!=a[0]||a[11]<=0||a[12]<=0)throw py::value_error("Invalid physical event");}}
 py::array_t<double> output({r.shape[0],py::ssize_t(11)}),stokes({r.shape[0],py::ssize_t(4)});py::array_t<std::complex<double>>jones({r.shape[0],py::ssize_t(2),py::ssize_t(2)});auto*out=output.mutable_data();auto*j=reinterpret_cast<double*>(jones.mutable_data());auto*st=stokes.mutable_data();std::copy(rp,rp+r.size,out);int error=0;
 {py::gil_scoped_release release;
#pragma omp parallel for if(r.shape[0]>=512) num_threads(preview_threads()) reduction(|:error)
 for(py::ssize_t i=0;i<r.shape[0];i++)error|=physical_transport(out+11*i,ep+i*e.shape[1]*14,cp[i],mp,lp,flags,vp,wavelength,reverse,j+8*i,st+4*i);}
 if(error)throw py::value_error("Physical transport failed energy, phase or finite-value validation ("+std::to_string(error)+")");return py::make_tuple(output,jones,stokes);
}
// Flare refinement helpers, equal to their NumPy formulations element for
// element. subdivision_edges is np.unique(np.sort(edges,axis=1),axis=0,
// return_inverse=True) over a triangle list's edges: pairs in ascending
// lexicographic order, found by a counting sort on the first vertex and a sort
// of each (short) bucket on the second.
using IndexArray=py::array_t<long long,py::array::c_style|py::array::forcecast>;
py::tuple subdivision_edges(IndexArray triangles,long long vertices){
 auto t=triangles.request();if(t.ndim!=2||t.shape[1]!=3||vertices<0)throw py::value_error("Subdivision needs an (n, 3) triangle array");
 const long long*tri=(long long*)t.ptr;long long count=t.shape[0]*3;
 for(long long i=0;i<count;i++)if(tri[i]<0||tri[i]>=vertices)throw py::value_error("Triangle vertex out of range");
 py::array_t<long long> inverse({t.shape[0],py::ssize_t(3)});long long*inv=inverse.mutable_data();
 std::vector<long long> first(count),second(count);
 {py::gil_scoped_release release;
  for(long long i=0;i<t.shape[0];i++)for(int j=0;j<3;j++){long long a=tri[3*i+j],b=tri[3*i+(j+1)%3];first[3*i+j]=std::min(a,b);second[3*i+j]=std::max(a,b);}
  std::vector<long long> start(vertices+1,0),order(count);
  for(long long i=0;i<count;i++)start[first[i]+1]++;
  for(long long v=0;v<vertices;v++)start[v+1]+=start[v];
  {std::vector<long long> cursor(start.begin(),start.end()-1);for(long long i=0;i<count;i++)order[cursor[first[i]]++]=i;}
  for(long long v=0;v<vertices;v++)std::sort(order.begin()+start[v],order.begin()+start[v+1],[&](long long x,long long y){return second[x]<second[y];});
  long long unique=-1,previous_a=-1,previous_b=-1;
  for(long long k=0;k<count;k++){long long e=order[k];if(first[e]!=previous_a||second[e]!=previous_b){unique++;previous_a=first[e];previous_b=second[e];}inv[e]=unique;}
  first.resize(unique+1>0?unique+1:0);
 }
 long long n=0;for(long long k=0;k<count;k++)n=std::max(n,inv[k]+1);
 py::array_t<long long> pairs({py::ssize_t(n),py::ssize_t(2)});long long*pp=pairs.mutable_data();
 for(long long e=0;e<count;e++){long long u=inv[e];long long a=std::min(tri[e],tri[e/3*3+(e%3+1)%3]),b=std::max(tri[e],tri[e/3*3+(e%3+1)%3]);pp[2*u]=a;pp[2*u+1]=b;}
 return py::make_tuple(pairs,inverse);
}
// The split test of adaptive_flare.refine: NumPy maxima propagate NaN, and a
// NaN compares false, exactly as here.
static inline double numpy_maximum(double a,double b){return a!=a||b!=b?NAN:(a>b?a:b);}
py::array_t<bool> subdivision_split(Array rays,Array mid,IndexArray unique,IndexArray inverse,IndexArray selected,double sx,double sy){
 auto r=rays.request(),m=mid.request(),u=unique.request(),i=inverse.request(),s=selected.request();
 if(r.ndim!=2||r.shape[1]!=11||m.ndim!=2||m.shape[1]!=11||u.ndim!=2||u.shape[1]!=2||u.shape[0]!=m.shape[0]||i.ndim!=2||i.shape[1]!=3||s.ndim!=2||s.shape[1]!=3||s.shape[0]!=i.shape[0])throw py::value_error("Invalid subdivision arrays");
 const double*R=(double*)r.ptr,*M=(double*)m.ptr;const long long*U=(long long*)u.ptr,*I=(long long*)i.ptr,*S=(long long*)s.ptr;long long edges=u.shape[0],tris=s.shape[0],rows=r.shape[0];
 for(long long k=0;k<edges*2;k++)if(U[k]<0||U[k]>=rows)throw py::value_error("Edge vertex out of range");
 for(long long k=0;k<tris*3;k++)if(S[k]<0||S[k]>=rows||I[k]<0||I[k]>=edges)throw py::value_error("Triangle index out of range");
 py::array_t<bool> split(tris);bool*out=split.mutable_data();std::vector<double> error(edges),power(edges);
 {py::gil_scoped_release release;
  #pragma omp parallel for if(edges>=16384) num_threads(preview_threads())
  for(long long e=0;e<edges;e++){
   const double*a=R+11*U[2*e],*b=R+11*U[2*e+1],*q=M+11*e;
   double px=(a[0]+b[0])*.5,py=(a[1]+b[1])*.5,ex=(q[0]-px)*sx,ey=(q[1]-py)*sy;error[e]=std::sqrt(ex*ex+ey*ey);
   double expected=(a[7]+b[7])*.5;power[e]=std::fabs(q[7]-expected)/numpy_maximum(numpy_maximum(q[7],expected),1e-20);
  }
  #pragma omp parallel for if(tris>=16384) num_threads(preview_threads())
  for(long long k=0;k<tris;k++){
   bool cv[3],mv[3];double worst_error=-INFINITY,worst_power=-INFINITY;
   for(int j=0;j<3;j++){cv[j]=R[11*S[3*k+j]+8]>0;long long e=I[3*k+j];mv[j]=M[11*e+8]>0;worst_error=numpy_maximum(worst_error,error[e]);worst_power=numpy_maximum(worst_power,power[e]);}
   bool any=cv[0]||cv[1]||cv[2]||mv[0]||mv[1]||mv[2],all=cv[0]&&cv[1]&&cv[2]&&mv[0]&&mv[1]&&mv[2];
   out[k]=(any&&!all)||(all&&((worst_error>.25)||(worst_power>.025)));
  }
 }
 return split;
}
// Later refinement levels split triangles with mixed corner validity, or
// valid ones whose scaled image determinant exceeds .2 (NumPy order of ops).
py::array_t<long long> subdivision_candidates(Array rays,IndexArray triangles,double sx,double sy){
 auto r=rays.request(),t=triangles.request();
 if(r.ndim!=2||r.shape[1]!=11||t.ndim!=2||t.shape[1]!=3)throw py::value_error("Invalid subdivision arrays");
 const double*R=(double*)r.ptr;const long long*T=(long long*)t.ptr;long long n=t.shape[0],rows=r.shape[0];
 for(long long k=0;k<n*3;k++)if(T[k]<0||T[k]>=rows)throw py::value_error("Triangle vertex out of range");
 std::vector<unsigned char> keep(n);
 {py::gil_scoped_release release;
  #pragma omp parallel for if(n>=16384) num_threads(preview_threads())
  for(long long k=0;k<n;k++){
   const double*a=R+11*T[3*k],*b=R+11*T[3*k+1],*c=R+11*T[3*k+2];bool va=a[8]>0,vb=b[8]>0,vc=c[8]>0,any=va||vb||vc,all=va&&vb&&vc;
   double x0=a[0]*sx,y0=a[1]*sy,x1=b[0]*sx,y1=b[1]*sy,x2=c[0]*sx,y2=c[1]*sy,det=(x1-x0)*(y2-y0)-(y1-y0)*(x2-x0);
   keep[k]=(any&&!all)||(all&&std::fabs(det)>.2);
  }
 }
 long long count=0;for(long long k=0;k<n;k++)count+=keep[k];
 py::array_t<long long> out(count);long long*o=out.mutable_data(),w=0;for(long long k=0;k<n;k++)if(keep[k])o[w++]=k;
 return out;
}
PYBIND11_MODULE(_core,m){
 m.def("subdivision_edges",&subdivision_edges);m.def("subdivision_split",&subdivision_split);m.def("subdivision_candidates",&subdivision_candidates);
 m.def("project_exit",[](Array rays,double z,double index,double alpha,Array barrel){
  auto r=rays.request(),b=barrel.request();if(r.ndim!=2||r.shape[1]!=9||b.ndim!=2||b.shape[1]!=4||!isfinite(z)||!isfinite(index)||index<=0||!isfinite(alpha)||alpha<0)throw py::value_error("Invalid exit propagation");
  auto*input=(double*)r.ptr;for(py::ssize_t k=0;k<r.size;k++)if(!isfinite(input[k]))throw py::value_error("Nonfinite exit ray");
  py::array_t<double> result({r.shape[0],py::ssize_t(11)});auto*out=result.mutable_data();
  {py::gil_scoped_release release;
   #pragma omp parallel for if(r.shape[0]>=1024) num_threads(preview_threads())
   for(py::ssize_t i=0;i<r.shape[0];i++)project_exit(input+9*i,z,index,alpha,(double*)b.ptr,(int)b.shape[0],out+11*i);
  }return result;
 });
 m.def("display_pixels",[](py::array_t<float,py::array::c_style|py::array::forcecast> image,bool normalize,double exposure){
   auto a=image.request();if(a.ndim!=3||a.shape[2]!=3||a.shape[0]<1||a.shape[1]<1||!isfinite(exposure)||fabs(exposure)>100)throw py::value_error("Invalid display image");
   py::array_t<unsigned char> result({a.shape[0],a.shape[1],(py::ssize_t)3});const float*in=(float*)a.ptr;auto*out=result.mutable_data();
   {py::gil_scoped_release release;double maximum=1e-20;if(normalize)for(py::ssize_t i=0;i<a.size;i++)if(isfinite(in[i]))maximum=std::max(maximum,(double)in[i]);double scale=exp2(exposure)/(normalize?maximum:1.);
    // A 65536-entry table replaces pow(); it is exact at its samples and the
    // 8-bit output cannot resolve the error between them.
    static const std::vector<unsigned char> gamma=[]{std::vector<unsigned char> table(65537);for(int k=0;k<=65536;k++)table[k]=(unsigned char)(pow(k/65536.,1./2.2)*255);return table;}();
    #pragma omp parallel for if(a.size>=65536) num_threads(preview_threads())
    for(py::ssize_t i=0;i<a.size;i++){double value=isfinite(in[i])?std::max(0.,(double)in[i])*scale:0.;if(!normalize)value=value/(1+value);value=std::min(1.,value);out[i]=gamma[(size_t)(value*65536.)];}}
   return result;
 });
 m.def("pack_rgba",[](py::array_t<float,py::array::c_style|py::array::forcecast> image){
   // One pass: RGBA float payload for GPU presentation, maximum finite value
   // and non-finite count. Returns (bytes, maximum, nonfinite).
   auto a=image.request();if(a.ndim!=3||a.shape[2]!=3||a.shape[0]<1||a.shape[1]<1)throw py::value_error("Invalid display image");
   py::ssize_t pixels=a.shape[0]*a.shape[1];const float*in=(float*)a.ptr;
   py::bytes result(nullptr,(size_t)pixels*4*sizeof(float));char*raw=PyBytes_AS_STRING(result.ptr());float*out=(float*)raw;
   double maximum=1e-20;long long nonfinite=0;
   {py::gil_scoped_release release;
    // MSVC OpenMP 2.0 has no max reduction: per-row-block partial results.
    const int blocks=64;std::vector<double> peaks(blocks,1e-20);std::vector<long long> invalid(blocks,0);
    #pragma omp parallel for if(pixels>=65536) num_threads(preview_threads())
    for(int block=0;block<blocks;block++){
      py::ssize_t begin=pixels*block/blocks,end=pixels*(block+1)/blocks;double peak=1e-20;long long bad=0;
      for(py::ssize_t i=begin;i<end;i++){
        for(int k=0;k<3;k++){float v=in[3*i+k];out[4*i+k]=v;if(std::isfinite(v)){if(v>peak)peak=v;}else bad++;}
        out[4*i+3]=1.f;}
      peaks[block]=peak;invalid[block]=bad;}
    for(int block=0;block<blocks;block++){maximum=std::max(maximum,peaks[block]);nonfinite+=invalid[block];}}
   return py::make_tuple(result,maximum,nonfinite);
 });
 m.def("raster_footprints",[](Array rays,py::array_t<int,py::array::c_style|py::array::forcecast> triangles,Array areas,Array color,int width,int height,double sw,double sh){
   auto r=rays.request(),t=triangles.request(),a=areas.request(),c=color.request();
   if(r.ndim!=3||r.shape[2]!=11||r.shape[0]<1||r.shape[1]<3||r.shape[1]>INT_MAX/11||t.ndim!=2||t.shape[1]!=3||t.shape[0]>INT_MAX/3||a.size!=t.shape[0]||c.size!=3||width<1||height<1||!isfinite(sw)||!isfinite(sh)||sw<=0||sh<=0||(long long)width*height>INT_MAX/3)throw py::value_error("Invalid footprint arrays");
   int paths=(int)r.shape[0],count=(int)r.shape[1],tri=(int)t.shape[0];auto*indices=(int*)t.ptr;
   for(int i=0;i<tri*3;i++)if(indices[i]<0||indices[i]>=count)throw py::value_error("Invalid footprint index");
   const double*data=(double*)r.ptr,*weights=(double*)a.ptr,*rgb=(double*)c.ptr;
   for(py::ssize_t i=0;i<r.size;i++)if(!isfinite(data[i])||(i%11==7&&data[i]<0))throw py::value_error("Invalid footprint ray");
   for(py::ssize_t i=0;i<a.size;i++)if(!isfinite(weights[i])||weights[i]<0)throw py::value_error("Invalid footprint area");
   for(int i=0;i<3;i++)if(!isfinite(rgb[i])||rgb[i]<0)throw py::value_error("Invalid footprint color");
   py::array_t<float> image({height,width,3});auto*out=image.mutable_data();
   std::vector<double> accumulation((size_t)width*height*3,0.);
   {py::gil_scoped_release release;
    // Row bands: each pixel is summed by one thread in the serial order, so the
    // result does not depend on the thread count.
    int bands=std::min(height,64);
    #pragma omp parallel for schedule(dynamic) if((long long)paths*tri>=256&&height>=64) num_threads(preview_threads())
    for(int band=0;band<bands;band++){
      int row0=(int)((long long)height*band/bands),row1=(int)((long long)height*(band+1)/bands);
      for(int p=0;p<paths;p++)for(int i=0;i<tri;i++){const int*q=indices+3*i;raster_footprint_cpu(data+11*(p*count+q[0]),data+11*(p*count+q[1]),data+11*(p*count+q[2]),weights[i],rgb,accumulation.data(),width,height,sw,sh,row0,row1);}}
    for(size_t i=0;i<accumulation.size();i++)out[i]=(float)accumulation[i];}
   return image;
 });
 m.def("raster_mesh",[](Array xy,py::array_t<float,py::array::c_style|py::array::forcecast> colors,py::array_t<int,py::array::c_style|py::array::forcecast> order,int width,int height){
   // Back-to-front painter's raster of screen-space triangles with exact pixel
   // coverage as antialiasing. xy is (N,3,2) in pixels, colors (N,4) straight
   // RGBA in [0,1], order the drawing sequence. Returns premultiplied RGBA8.
   auto v=xy.request(),c=colors.request(),o=order.request();
   if(v.ndim!=3||v.shape[1]!=3||v.shape[2]!=2||c.ndim!=2||c.shape[0]!=v.shape[0]||c.shape[1]!=4||o.ndim!=1||width<1||height<1||(long long)width*height>INT_MAX/4)throw py::value_error("Invalid mesh raster arrays");
   int count=(int)v.shape[0],drawn=(int)o.shape[0];const double*p=(double*)v.ptr;const float*rgba=(float*)c.ptr;const int*sequence=(int*)o.ptr;
   for(int k=0;k<drawn;k++)if(sequence[k]<0||sequence[k]>=count)throw py::value_error("Invalid mesh raster order");
   py::array_t<uint8_t> image({height,width,4});uint8_t*out=image.mutable_data();
   {py::gil_scoped_release release;
    std::vector<float> accumulated((size_t)width*height*4,0.f);float*acc=accumulated.data();
    int bands=std::min(height,64);
    #pragma omp parallel for schedule(dynamic) if(drawn>=64&&height>=64) num_threads(preview_threads())
    for(int band=0;band<bands;band++){
      int row0=(int)((long long)height*band/bands),row1=(int)((long long)height*(band+1)/bands);
      for(int k=0;k<drawn;k++){
        int t=sequence[k];const double*q=p+6*t;const float*col=rgba+4*t;
        if(!(col[3]>0.f)||!std::isfinite(q[0]+q[1]+q[2]+q[3]+q[4]+q[5]))continue;
        double lowy=std::min({q[1],q[3],q[5]}),highy=std::max({q[1],q[3],q[5]});
        if(highy<row0||lowy>=row1)continue;
        double lowx=std::min({q[0],q[2],q[4]}),highx=std::max({q[0],q[2],q[4]});
        if(highx<0||lowx>=width)continue;
        if(std::abs((q[2]-q[0])*(q[5]-q[1])-(q[3]-q[1])*(q[4]-q[0]))<1e-12)continue;
        int xmin=(int)std::floor(std::max(0.,lowx)),xmax=(int)std::floor(std::min((double)width-1,highx));
        int ymin=std::max(row0,(int)std::floor(std::max(0.,lowy))),ymax=std::min(row1-1,(int)std::floor(std::min((double)height-1,highy)));
        float ax=(float)q[0],ay=(float)q[1],bx=(float)q[2],by=(float)q[3],cx=(float)q[4],cy=(float)q[5];
        for(int y=ymin;y<=ymax;y++)for(int x=xmin;x<=xmax;x++){
          float a=col[3]*triangle_pixel_area_fast(ax,ay,bx,by,cx,cy,x,y);if(a<=0.f)continue;
          float*d=acc+4*((size_t)y*width+x),keep=1.f-a;
          d[0]=d[0]*keep+col[0]*a;d[1]=d[1]*keep+col[1]*a;d[2]=d[2]*keep+col[2]*a;d[3]=d[3]*keep+a;}
      }
      for(size_t i=(size_t)row0*width*4;i<(size_t)row1*width*4;i++)out[i]=(uint8_t)std::lround(std::min(1.f,std::max(0.f,acc[i]))*255.f);
    }}
   return image;
 });
 m.def("bokeh_colors",[](Array rays,Array grid){
   auto r=rays.request(),g=grid.request();if(r.ndim!=2||r.shape[1]<9||g.size!=14)throw py::value_error("Invalid light grid arrays");
   LightGrid scene;std::copy((double*)g.ptr,(double*)g.ptr+14,scene.data);py::array_t<double> result({r.shape[0],(py::ssize_t)3});double*out=result.mutable_data();
   {py::gil_scoped_release release;double*p=(double*)r.ptr;for(int i=0;i<r.shape[0];i++){double*q=p+i*r.shape[1];V color=q[8]?grid_radiance({q[0],q[1],q[2]},{q[3],q[4],q[5]},scene):V{0,0,0};out[i*3]=color.x;out[i*3+1]=color.y;out[i*3+2]=color.z;}}return result;
 });
 m.def("fast_traced",[](Array models,Array colors,py::array_t<float,py::array::c_style|py::array::forcecast> chart,int scene,int width,int height,double physical_width){
  auto m=models.request(),c=colors.request(),t=chart.request();if(m.ndim!=5||(m.shape[2]!=117&&m.shape[2]!=425&&m.shape[2]!=825)||m.shape[4]!=3||m.shape[0]<1||m.shape[1]<1||m.shape[3]<1||(c.size!=m.shape[0]*3&&c.size!=(m.shape[0]+1)*3)||t.ndim!=3||t.shape[2]!=3||t.shape[0]<1||t.shape[1]<1||scene<0||scene>2||width<1||height<1||(long long)width*height>INT_MAX/3||!isfinite(physical_width)||physical_width<=0)throw py::value_error("Invalid traced footprint grid");
  double*data=(double*)m.ptr,*rgb=(double*)c.ptr;for(int i=0;i<m.size;i++)if(!isfinite(data[i])||(i%3==2&&data[i]<0))throw py::value_error("Invalid footprint coordinate or power");
  py::array_t<float> result({height,width,3});float*out=result.mutable_data();
  {py::gil_scoped_release release;
   #pragma omp parallel for num_threads(preview_threads())
   for(int i=0;i<width*height;i++){V color=fast_grid_pixel(data,rgb,(int)m.shape[0],(int)m.shape[1],(int)m.shape[3],(float*)t.ptr,(int)t.shape[1],(int)t.shape[0],physical_width,scene,i,width,height,(int)m.shape[2],c.size>m.shape[0]*3?rgb[m.shape[0]*3]:4,c.size>m.shape[0]*3?rgb[m.shape[0]*3+1]:80);out[i*3]=(float)color.x;out[i*3+1]=(float)color.y;out[i*3+2]=(float)color.z;}
  }return result;
 });
 m.def("enclosing_circle",[](Array points){auto p=points.request();if(p.ndim!=2||p.shape[1]!=2||p.shape[0]<1)throw py::value_error("Circle requires finite XY points");std::vector<CirclePoint> vertices(p.shape[0]);double*data=(double*)p.ptr;for(int i=0;i<p.shape[0];i++){if(!isfinite(data[2*i])||!isfinite(data[2*i+1]))throw py::value_error("Circle requires finite points");vertices[i]={data[2*i],data[2*i+1]};}CirclePoint center;double radius;{py::gil_scoped_release release;smallest_circle(vertices,center,radius);}return py::make_tuple(py::make_tuple(center.x,center.y),radius);});
 m.def("physical_events",&physical_events);
 m.def("certify_reverse",[](Array surfaces,Array source,Array target,int stop,uint64_t budget,double seconds){
  auto s=surfaces.request(),o=source.request(),t=target.request();
  if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||o.size!=3||t.size!=2||budget<1||!isfinite(seconds)||seconds<=0)throw py::value_error("Invalid reverse certification inputs or budgets");
  for(auto info:{&s,&o,&t})for(py::ssize_t j=0;j<info->size;j++)if(!isfinite(((double*)info->ptr)[j]))throw py::value_error("Non-finite reverse certification data");
  auto*op=(double*)o.ptr,*tp=(double*)t.ptr;CertResult result;
  {py::gil_scoped_release release;result=certify_reverse_cover((double*)s.ptr,(int)s.shape[0],stop,{op[0],op[1],op[2]},{tp[0],tp[1],0},budget,seconds);}
  py::dict r;r["classification"]=!result.supported?"unsupported":result.complete?"certified_absent":"unresolved";r["coverage_complete"]=result.complete;r["boxes"]=result.boxes;r["remaining_boxes"]=result.remaining;r["depth"]=result.depth;
  r["cover_domain"]=result.domain==0?"physical rear cap":result.domain==1?"reciprocal stop-side cap":"incomplete";
  r["tolerance_mm"]=1e-8;r["precision"]="FP64 outward intervals";
  r["method"]="Outward interval covering of the complete physical rear cap; first admitted intersections";return r;
 });
 m.def("certify_transmitted_reverse",[](Array surfaces,Array source,Array target,int stop,uint64_t budget,double seconds){
  auto s=surfaces.request(),o=source.request(),t=target.request();
  if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||o.size!=3||t.size!=2||budget<1||!isfinite(seconds)||seconds<=0)throw py::value_error("Invalid transmitted certification inputs or budgets");
  for(auto info:{&s,&o,&t})for(py::ssize_t j=0;j<info->size;j++)if(!isfinite(((double*)info->ptr)[j]))throw py::value_error("Non-finite transmitted certification data");
  auto*op=(double*)o.ptr,*tp=(double*)t.ptr;CertResult result;
  {py::gil_scoped_release release;result=certify_reverse_cover((double*)s.ptr,(int)s.shape[0],stop,{op[0],op[1],op[2]},{tp[0],tp[1],0},budget,seconds,true);}
  py::dict r;r["classification"]=!result.supported?"unsupported":result.complete?"certified_absent":"unresolved";r["coverage_complete"]=result.complete;r["boxes"]=result.boxes;r["remaining_boxes"]=result.remaining;r["depth"]=result.depth;
  r["cover_domain"]="physical rear cap with internal target and subsequent cap admission";r["tolerance_mm"]=1e-8;r["precision"]="FP64 outward intervals";
  r["method"]="Complete physical launch cover, first admitted intersections, internal stop target and remaining sequential caps; surviving boxes remain unknown";return r;
 });
 m.def("reverse_refine",[](Array surfaces,Array source,Array target,Array seed,int stop){auto s=surfaces.request(),o=source.request(),t=target.request(),d=seed.request();if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||stop<0||stop>=s.shape[0]||o.size!=3||t.size!=2||d.size!=3)throw py::value_error("Invalid reverse refinement");auto*op=(double*)o.ptr,*tp=(double*)t.ptr,*dp=(double*)d.ptr;V direction={dp[0],dp[1],dp[2]};int status;{py::gil_scoped_release release;status=reverse_trust_seed((double*)s.ptr,(int)s.shape[0],stop,{op[0],op[1],op[2]},{tp[0],tp[1],0},direction,direction,true);}return py::make_tuple(direction.x,direction.y,direction.z,status);});
 py::class_<SceneBVH>(m,"SceneBVH").def(py::init<Array>()).def("intersect",&SceneBVH::intersect);
 m.def("surface_sags",[](Array surfaces,Array points){auto s=surfaces.request(),p=points.request();if(s.ndim!=2||s.shape[0]!=1||s.shape[1]!=SURFACE_STRIDE||p.ndim!=2||p.shape[1]!=2)throw py::value_error("Invalid sag arrays");py::array_t<double> out(p.shape[0]);auto*r=out.mutable_data();auto*xy=(double*)p.ptr;{py::gil_scoped_release release;for(int i=0;i<p.shape[0];i++)r[i]=sag((double*)s.ptr,xy[2*i],xy[2*i+1]);}return out;});
 // Outward-rounded sag interval of the last surface over its clear aperture (local
 // axis units); (-inf, inf) when the aperture or the interval is unbounded.
 m.def("sag_bounds",[](Array surfaces)->py::tuple{auto s=surfaces.request();if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||s.shape[0]<1)throw py::value_error("Invalid surfaces");const double*a=(double*)s.ptr+(s.shape[0]-1)*SURFACE_STRIDE;double radius=a[2];
  if(!(radius<1e8))return py::make_tuple(-INFINITY,INFINITY);radius=up(radius*sqrt(1+1e-12));double qmax=up(radius*radius);
  if(a[8]==1||a[8]==4)return py::make_tuple(0.,0.);
  // Union over contiguous sub-intervals of r^2: each piece's interval sag is
  // conservative and much tighter than one evaluation over the whole range.
  const int pieces=2048;double lo=INFINITY,hi=-INFINITY;
  for(int k=0;k<pieces;k++){I q={qmax*k/pieces,k==pieces-1?qmax:up(qmax*(k+1)/pieces)},z=sag_interval(a,q);if(!isfinite(z.lo)||!isfinite(z.hi))return py::make_tuple(-INFINITY,INFINITY);lo=fmin(lo,z.lo);hi=fmax(hi,z.hi);}
  return py::make_tuple(lo,hi);});
 // Exact textured launch integral (the production raster's shared integrand), for verification:
 // sensor (3,2) vertex positions in pixels, rect (left,right,bottom,top), power (3), launch (3,2),
 // texture (h,w,3) nonnegative, affine (9: texel = A launch + b, outside RGB). Returns twice the
 // simplex integral of L*P over the rectangle's preimage (as triangle_box_launch_power).
 m.def("launch_texture_integral",[](Array sensor,Array rect,Array power,Array launch,Array texture,Array affine,bool prefix)->py::array_t<double>{
  auto s=sensor.request(),r=rect.request(),p=power.request(),l=launch.request(),t=texture.request(),a=affine.request();
  if(s.size!=6||r.size!=4||p.size!=3||l.size!=6||t.ndim!=3||t.shape[2]!=3||t.shape[0]<2||t.shape[1]<2||a.size!=9)throw py::value_error("Invalid texture integral arrays");
  const double*S=(double*)s.ptr,*R=(double*)r.ptr,*P=(double*)p.ptr,*L=(double*)l.ptr,*T=(double*)t.ptr,*A=(double*)a.ptr;
  for(py::ssize_t i=0;i<t.size;i++)if(!std::isfinite(T[i])||T[i]<0)throw py::value_error("Texture radiance must be finite and nonnegative");
  for(int i=0;i<9;i++)if(!std::isfinite(A[i])||(i>=6&&A[i]<0))throw py::value_error("Invalid texture affine");
  if(!(A[0]*A[3]-A[1]*A[2]!=0))throw py::value_error("The texture affine must be invertible");
  LaunchTexture tex{T,(int)t.shape[1],(int)t.shape[0],A[0],A[1],A[2],A[3],A[4],A[5],{A[6],A[7],A[8]}};
  std::vector<double>table;
  if(prefix){table.resize((size_t)t.shape[0]*(t.shape[1]+1)*6);launch_texture_prefix(T,(int)t.shape[1],(int)t.shape[0],table.data());tex.prefix=table.data();}
  py::array_t<double>out(3);double la[3]={L[0],L[1],0},lb[3]={L[2],L[3],0},lc[3]={L[4],L[5],0};
  triangle_box_launch_texture(S[0],S[1],S[2],S[3],S[4],S[5],R[0],R[1],R[2],R[3],P[0],P[1],P[2],la,lb,lc,tex,(double*)out.request().ptr);
  return out;},py::arg("sensor"),py::arg("rect"),py::arg("power"),py::arg("launch"),py::arg("texture"),py::arg("affine"),py::arg("prefix")=true);
 m.def("aperture_bound",[](Array surfaces)->double{auto s=surfaces.request();if(s.ndim!=2||s.shape[1]!=SURFACE_STRIDE||s.shape[0]<1)throw py::value_error("Invalid surfaces");const double*a=(double*)s.ptr+(s.shape[0]-1)*SURFACE_STRIDE;double radius=a[2];
  if(radius>=1e8){I D=conic_domain_interval(a);if(a[8]==3||a[8]==1||a[8]==4||D.lo<=0)return INFINITY;radius=up(sqrt(up(1/D.lo)));}
  radius=up(radius*sqrt(1+1e-12));I q={0,up(radius*radius)},z=(a[8]==1||a[8]==4)?point(0):sag_interval(a,q);
  if(!isfinite(z.lo)||!isfinite(z.hi))return INFINITY;double maximum=fmax(fabs(z.lo),fabs(z.hi)),norm=0;
  // Gershgorin bound on R^T R includes rounding in packed pose matrices.
  for(int i=0;i<3;i++){double row=0;for(int j=0;j<3;j++){I value=point(0);for(int k=0;k<3;k++)value=plus(value,times(point(a[13+3*k+i]),point(a[13+3*k+j])));row=up(row+fmax(fabs(value.lo),fabs(value.hi)));}norm=fmax(norm,row);}
  return up(up(sqrt(up(up(radius*radius)+up(maximum*maximum))))*up(sqrt(norm)));});
 m.attr("ABI_VERSION")=OPTICAL_ABI_VERSION;m.def("trace_events",&trace_events);m.def("aim",&aim);m.def("aim_reverse",&aim_reverse);
 py::class_<ReverseAimMap>(m,"ReverseAimMap").def(py::init<Array,Array,int>()).def("aim",&ReverseAimMap::aim);
 m.def("aim_reverse_jacobian",&aim_reverse_jacobian,py::arg("surfaces"),py::arg("origins"),py::arg("targets"),py::arg("stop"),py::arg("directions")=py::none());
 m.def("aim_candidates",&aim_candidates);
 m.def("forward_seedmap",&forward_seedmap,py::arg("surfaces"),py::arg("origins"),py::arg("stop"),py::arg("source"),py::arg("infinite"),py::arg("physical")=false);m.def("aim_seeded",&aim_seeded);
 m.def("reverse_trace",&reverse_trace,py::arg("surfaces"),py::arg("origins"),py::arg("targets"),py::arg("stop"),py::arg("barrel")=py::array_t<double>({0,4}));
 m.def("estimate_chart",&estimate_chart);m.def("estimate_scene",&estimate_scene);m.def("trace_detailed",&trace_detailed,py::arg("surfaces"),py::arg("origins"),py::arg("directions"),py::arg("image"),py::arg("reverse")=false,py::arg("clip")=true);
 m.def("trace",&trace,py::arg("surfaces"),py::arg("origins"),py::arg("directions"),py::arg("image"),py::arg("gi")=-1,py::arg("gj")=-1,py::arg("reverse")=false);m.def("trace_path",&trace_path);m.def("trace_segments",&trace_segments);
}
