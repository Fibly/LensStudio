// Sparse adaptive flare. Optical states and the image remain on the device;
// the host handles mesh indices and reads only candidate/split flags per level.
// Included after GPUContext so all allocations obey the session's memory cap.
#include <cstdint>
#include <array>
#include <unordered_map>
#include <cstdio>
#include <cstdlib>
#include <chrono>
// Wall seconds of the adaptive area-map phases, accumulated over calls (read and reset with
// adaptive_phase_times_gpu): [0] setup, initial trace and refinement, [1] classification
// and boundary clipping, [2] summaries and extents, [3] raster, [4] calls, [5] integral-only
// calls. Boundaries are existing synchronization points, so no phase adds a sync.
inline double adaptive_phases[6]={0,0,0,0,0,0};
inline double adaptive_phase_lap(std::chrono::steady_clock::time_point&last){
 auto now=std::chrono::steady_clock::now();double seconds=std::chrono::duration<double>(now-last).count();last=now;return seconds;}

// The adaptive mesh is append-only. Compact, linear-probed slots avoid a heap
// allocation per edge. A key is two nonnegative point IDs, so -1 is unused.
inline uint64_t adaptive_hash(uint64_t key){
 key^=key>>30;
 key*=0xbf58476d1ce4e5b9ULL;
 key^=key>>27;
 key*=0x94d049bb133111ebULL;
 return key^(key>>31);
}

class AdaptiveMidpoints {
 std::vector<uint64_t> keys;
 std::vector<int> indices;
 size_t used=0;
 size_t slot(uint64_t key)const{
  size_t mask=keys.size()-1;
  size_t i=adaptive_hash(key)&mask;
  while(keys[i]!=UINT64_MAX&&keys[i]!=key)i=(i+1)&mask;
  return i;
 }
 public:
 void reserve(size_t additional){
  if((used+additional)*2<=keys.size())return;
  size_t capacity=16;
  while(capacity<(used+additional)*2)capacity*=2;
  auto old_keys=std::move(keys);
  auto old_indices=std::move(indices);
  keys.assign(capacity,UINT64_MAX);
  indices.resize(capacity);
  used=0;
  for(size_t i=0;i<old_keys.size();i++)
   if(old_keys[i]!=UINT64_MAX)insert(old_keys[i],old_indices[i]);
 }
 void insert(uint64_t key,int index){
  size_t i=slot(key);
  if(keys[i]==UINT64_MAX)used++;
  keys[i]=key;
  indices[i]=index;
 }
 int find(uint64_t key)const{
  size_t i=slot(key);
  return keys[i]==UINT64_MAX?-1:indices[i];
 }
};

// Launch rules. Collimated (maps==nullptr): origins are launch-plane points and every ray
// travels along light. Point source (area maps): origins are unit-disk coordinates; map m
// (12 doubles: plane centre x, y, radius, plane z, source x, y, z, emitter normal x, y, z,
// scale, unused) launches from (cx + rho x, cy + rho y, z) away from its source, and the
// traced power is multiplied by the Lambertian density
// scale |d . n_e| |d_z| / r^2 (scale = emitter cell area x launch disk area), so a launch
// fraction times the result is the cell's power through that part of the disk.
// Object role (32-double maps, m[31]=1): origins are unit-disk coordinates on an emitter disc
// (centre m[0..2], in-plane basis m[3..5], m[6..8], radius m[9]); every ray travels to one fixed
// aperture target m[10..12]; density scale m[16] |d . n_e| |d_z| / r^2 with n_e = m[13..15]
// (scale = target cell area x disc area). Points covered by a later disc (m[17] discs, local
// centres m[18..29], radius m[30]) do not emit here (last-match rule): a resolved loss.
__global__ void adaptive_trace_kernel(const double*s,int count,const double*origins,int rays,
 const int*owners,const int*paths,V light,double plane,const double*barrel,int bcount,
 const double*models,int layers,int flags,double wavelength,double*out,const double*maps=nullptr,int map_stride=12){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays)return;
 V o={origins[3*i],origins[3*i+1],origins[3*i+2]},d=light;double r2=1;const double*m=maps?maps+(size_t)map_stride*owners[i]:nullptr;
 int role=m&&map_stride>12?(int)m[31]:0;double*q=out+11*i;
 if(m&&role==0){o={m[0]+m[2]*o.x,m[1]+m[2]*o.y,m[3]};V delta={o.x-m[4],o.y-m[5],o.z-m[6]};r2=dot(delta,delta);d=delta*(1/sqrt(r2));}
 if(role==1){
  double u=m[9]*o.x,v=m[9]*o.y;bool hidden=false;
  for(int k=0;k<(int)m[17];k++){double du=u-m[18+2*k],dv=v-m[19+2*k];hidden|=du*du+dv*dv<m[30]*m[30];}
  if(hidden){for(int k=0;k<11;k++)q[k]=0;q[9]=2;q[10]=-1;return;}
  o={m[0]+m[3]*u+m[6]*v,m[1]+m[4]*u+m[7]*v,m[2]+m[5]*u+m[8]*v};
  V delta={m[10]-o.x,m[11]-o.y,m[12]-o.z};r2=dot(delta,delta);d=delta*(1/sqrt(r2));
  // Maps of stride 64 carry m[32] (<= 6) opaque occluders: rectangles perpendicular to z,
  // m[33+5k..37+5k] = (z, x0, x1, y0, y1). A segment from the emitter point to the aperture
  // target that crosses one is a resolved loss (nearest opaque object).
  if(map_stride>=64){for(int k=0;k<(int)m[32];k++){const double*b=m+33+5*k;double t=(b[0]-o.z)/delta.z;
    if(t>0&&t<1){double x=o.x+t*delta.x,y=o.y+t*delta.y;hidden|=x>b[1]&&x<b[2]&&y>b[3]&&y<b[4];}}
   if(hidden){for(int k=0;k<11;k++)q[k]=0;q[9]=2;q[10]=-1;return;}}
 }
 if(role==2){
  // Camera node: origin a sensor node m[0..2]; the target lies on the rear-plane disk
  // (centre m[3],m[4], radius m[5], plane z m[6]). Reverse transport (endpoint source
  // contract via the flags set by the caller); density m[7] |d_z|^2 / r^2 with m[7] =
  // disk area x (n_image/n_object)^2, zero outside the detector hemisphere. After
  // transport the object-side ray must reach the scene plane (point m[10..12], normal
  // m[13..15], basis m[16..18], m[19..21]) outside every object region (m[8]: 0 no scene plane,
  // 1 disc grid of spacing m[22], radius m[23] (7 x 5), 2 rectangle of half sizes m[22], m[23],
  // 3 plane reach only (the uniform base of a scene); legacy wording follows:
  // m[22], m[23]); otherwise the ray is a resolved loss. Positions are replaced by the
  // launch coordinates times m[24] (integral-only maps form no image).
  double lx=o.x,ly=o.y;V node={m[0],m[1],m[2]};V target={m[3]+m[5]*lx,m[4]+m[5]*ly,m[6]};V delta=target-node;
  r2=dot(delta,delta);d=delta*(1/sqrt(r2));
  if(flags)flare_stream<true>(s,count,node,d,NAN,paths+9*owners[i],barrel,bcount,models,layers,flags,wavelength,q,true);
  else flare_stream<false>(s,count,node,d,NAN,paths+9*owners[i],barrel,bcount,models,layers,flags,wavelength,q,true);
  double weight=d.z<0?m[7]*d.z*d.z/r2:0.;
  if(m[8]>=1&&q[8]>0&&q[9]==0){
   V pos={q[0],q[1],q[2]},dir={q[3],q[4],q[5]},n={m[13],m[14],m[15]},p0={m[10],m[11],m[12]};
   double denom=dot(dir,n),t=fabs(denom)>1e-300?dot(p0-pos,n)/denom:-1;bool lost=!(t>0);
   if(!lost){V hit=pos+dir*t;V rel=hit-p0;double u=dot(rel,{m[16],m[17],m[18]}),v=dot(rel,{m[19],m[20],m[21]});
    if(m[8]==1){double sp=m[22];int j=(int)fmin(fmax(round(u/sp),-3.),3.),k=(int)fmin(fmax(round(v/sp),-2.),2.);
     double du=u-j*sp,dv=v-k*sp;lost=du*du+dv*dv<m[23]*m[23];}
    else if(m[8]==2)lost=fabs(u)<m[22]&&fabs(v)<m[23];}
   if(lost){q[7]=0;q[8]=0;q[9]=2;}
  }
  q[7]*=weight;q[0]=lx*m[24];q[1]=ly*m[24];return;
 }
 flare_transport(s,count,o,d,plane,paths+9*owners[i],barrel,bcount,models,layers,flags,wavelength,q,nullptr,0);
 if(m&&role==0)q[7]*=m[10]*fabs(d.x*m[7]+d.y*m[8]+d.z*m[9])*fabs(d.z)/r2;
 if(role==1)q[7]*=m[16]*fabs(d.x*m[13]+d.y*m[14]+d.z*m[15])*fabs(d.z)/r2;
}
__global__ void adaptive_gather_kernel(const double*shared,int rays,const int*indices,int n,double*out){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n)return;
 const double*q=shared+11*((size_t)indices[2*i]*rays+indices[2*i+1]);
 for(int k=0;k<11;k++)out[11*i+k]=q[k];
}
__global__ void adaptive_candidate_kernel(const double*r,const int*t,int n,double sx,double sy,int*out,double area_limit=.2){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n)return;
 const double*a=r+11*t[3*i],*b=r+11*t[3*i+1],*c=r+11*t[3*i+2];
 bool va=a[8]>0,vb=b[8]>0,vc=c[8]>0,any=va||vb||vc,all=va&&vb&&vc;
 double x0=a[0]*sx,y0=a[1]*sy,x1=b[0]*sx,y1=b[1]*sy,x2=c[0]*sx,y2=c[1]*sy;
 out[i]=(any&&!all)||(all&&fabs((x1-x0)*(y2-y0)-(y1-y0)*(x2-x0))>area_limit);
}
__global__ void adaptive_scale_kernel(const double*r,const double*xy,const int*t,const int*m,const int*owners,
 int n,double sx,double sy,double*scales){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n)return;
 int v[6]={t[3*i],t[3*i+1],t[3*i+2],m[3*i],m[3*i+1],m[3*i+2]};double scale=0;
 for(int j=0;j<6;j++)for(int k=j+1;k<6;k++)if(r[11*v[j]+8]>0&&r[11*v[k]+8]>0){
  double launch=hypot(xy[3*v[j]]-xy[3*v[k]],xy[3*v[j]+1]-xy[3*v[k]+1]);
  if(launch>0)scale=fmax(scale,hypot((r[11*v[j]]-r[11*v[k]])*sx,(r[11*v[j]+1]-r[11*v[k]+1])*sy)/launch);}
 if(isfinite(scale)&&scale>0)atomicMax(reinterpret_cast<unsigned long long*>(scales+owners[i]),(unsigned long long)__double_as_longlong(scale));
}
__global__ void adaptive_split_kernel(const double*r,const int*t,const int*m,int n,double sx,double sy,int*out,
 double position=.25,double power=.025,double boundary=0,bool rigorous=false,
 const double*launch=nullptr,const int*owners=nullptr,const double*scales=nullptr,bool compact_fold=false,
 double pixel_x0=0.,double pixel_y0=0.,double integration_position=.01){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n)return;
 bool any=false,all=true;double worst_error=0,worst_power=0;
 int valid=0;double lo_x=INFINITY,hi_x=-INFINITY,lo_y=INFINITY,hi_y=-INFINITY;
 for(int j=0;j<3;j++){
  const double*a=r+11*t[3*i+j],*b=r+11*t[3*i+(j+1)%3],*q=r+11*m[3*i+j];
  bool cv=a[8]>0,mv=q[8]>0;any|=cv||mv;all&=cv&&mv;
  for(int w=0;w<2;w++){const double*v=w?q:a;if(v[8]>0){valid++;lo_x=fmin(lo_x,v[0]*sx);hi_x=fmax(hi_x,v[0]*sx);lo_y=fmin(lo_y,v[1]*sy);hi_y=fmax(hi_y,v[1]*sy);}}
  double ex=(q[0]-(a[0]+b[0])*.5)*sx,ey=(q[1]-(a[1]+b[1])*.5)*sy;
  worst_error=fmax(worst_error,sqrt(ex*ex+ey*ey));
  double expected=(a[7]+b[7])*.5;
  worst_power=fmax(worst_power,fabs(q[7]-expected)/fmax(fmax(q[7],expected),1e-20));
 }
 // A boundary triangle splits while its transmitting points span more than boundary_px
 // on the sensor (always when boundary<=0, or with fewer than two transmitting points).
 bool large=boundary<=0||valid<2||hypot(hi_x-lo_x,hi_y-lo_y)>boundary;
 if(rigorous&&launch&&any&&!all){
  double diameter=0;for(int j=0;j<3;j++){int a=t[3*i+j],b=t[3*i+(j+1)%3];
   diameter=fmax(diameter,hypot(launch[3*a]-launch[3*b],launch[3*a+1]-launch[3*b+1]));}
  int ids[6]={t[3*i],t[3*i+1],t[3*i+2],m[3*i],m[3*i+1],m[3*i+2]};double local=0;
  for(int j=0;j<6;j++)for(int k=j+1;k<6;k++)if(r[11*ids[j]+8]>0&&r[11*ids[k]+8]>0){
   double distance=hypot(launch[3*ids[j]]-launch[3*ids[k]],launch[3*ids[j]+1]-launch[3*ids[k]+1]);
   if(distance>0)local=fmax(local,hypot((r[11*ids[j]]-r[11*ids[k]])*sx,(r[11*ids[j]+1]-r[11*ids[k]+1])*sy)/distance);}
  double scale=local>0?local:scales[owners[i]];
  large=boundary<=0||!(scale>0)||diameter*scale>boundary;
 }
 if(!rigorous){out[i]=(any&&!all&&large)||(all&&(worst_error>position||worst_power>power));return;}
 int reasons=0;
 if(all){
  if(worst_error>position)reasons|=1;if(worst_power>power)reasons|=2;
  int v[6]={t[3*i],t[3*i+1],t[3*i+2],m[3*i],m[3*i+1],m[3*i+2]};
  const int children[4][3]={{0,3,5},{3,1,4},{5,4,2},{3,4,5}};bool positive=false,negative=false;
  // Orientation and area ratios have no meaning below coordinate roundoff.
  // A true affine line image is integrated by launch-measure clipping in the
  // raster; numerical sign flips must not refine that map without limit.
  double span=hypot(hi_x-lo_x,hi_y-lo_y),coordinate=fmax(fmax(fabs(lo_x),fabs(hi_x)),fmax(fabs(lo_y),fabs(hi_y)));
  double area_roundoff=64*2.2204460492503131e-16*fmax(1.,coordinate+span)*fmax(1.,span);
  double smallest=INFINITY,largest=0,sum_area=0;
  for(int j=0;j<4;j++){const double*a=r+11*v[children[j][0]],*b=r+11*v[children[j][1]],*c=r+11*v[children[j][2]];
   double d=((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]))*sx*sy;
   positive|=d>area_roundoff;negative|=d<-area_roundoff;double area=fabs(d);smallest=fmin(smallest,area);largest=fmax(largest,area);sum_area+=area;}
  // Retain all four tested child footprints at integration. A small footprint
  // is a finite geometry criterion, not a bound on redistributed pixel power.
  double padding=2*worst_error+1e-10;
  bool one_pixel=floor(pixel_x0-hi_x-padding)==floor(pixel_x0-lo_x+padding)&&
                 floor(pixel_y0+lo_y-padding)==floor(pixel_y0+hi_y+padding);
  bool resolved=one_pixel||hypot(hi_x-lo_x,hi_y-lo_y)<=integration_position;
  if(positive&&negative&&!resolved)reasons|=4;
  // Equal launch children must not be assigned one constant mapped density
  // across several pixels when the mapped Jacobian varies sharply.
  if(!resolved&&sum_area>4*area_roundoff&&(largest-smallest)/(sum_area*.25)>4*power)reasons|=128;
 }
 if(any&&!all){
  if(large)reasons|=8;
  // A uniform corner pattern with a different midpoint pattern is an unresolved
  // opening/obstruction, even if the few transmitting samples span a tiny area.
  int corners=(r[11*t[3*i]+8]>0)+(r[11*t[3*i+1]+8]>0)+(r[11*t[3*i+2]+8]>0);
  if((corners==0||corners==3)&&hypot(hi_x-lo_x,hi_y-lo_y)>position*.1)reasons|=16;
 }
 out[i]=reasons;
}
// Full-domain witnesses test the current leaf's affine map. This is an independent
// launch cohort, not another midpoint lattice; finite silence never proves coverage.
__global__ void adaptive_witness_kernel(const double*r,const double*xy,const int*t,const int*pairs,int n,
 double sx,double sy,double position,double power,int*flags){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n)return;
 int point=pairs[2*i],leaf=pairs[2*i+1];if(leaf<0)return;const int*v=t+3*leaf;
 const double*a=r+11*v[0],*b=r+11*v[1],*c=r+11*v[2],*q=r+11*point;
 bool av=a[8]>0,bv=b[8]>0,cv=c[8]>0,qv=q[8]>0;
 int qs=(int)q[9];bool finite=true;for(int j=0;j<11;j++)finite&=isfinite(q[j]);
 if(!finite||q[7]<0||(qv&&qs!=0)||(!qv&&qs!=1&&qs!=2&&qs!=7&&qs!=11)){atomicOr(flags+leaf,64);return;}
 bool wrong=(!av&&!bv&&!cv&&qv)||(av&&bv&&cv&&!qv);
 if(av&&bv&&cv&&qv){
  const double*pa=xy+3*v[0],*pb=xy+3*v[1],*pc=xy+3*v[2],*pq=xy+3*point;
  double ux=pb[0]-pa[0],uy=pb[1]-pa[1],vx=pc[0]-pa[0],vy=pc[1]-pa[1],d=ux*vy-uy*vx;
  double s=((pq[0]-pa[0])*vy-(pq[1]-pa[1])*vx)/d;
  double u=(ux*(pq[1]-pa[1])-uy*(pq[0]-pa[0]))/d;
  double x=a[0]*(1-s-u)+b[0]*s+c[0]*u,y=a[1]*(1-s-u)+b[1]*s+c[1]*u;
  double expected=a[7]*(1-s-u)+b[7]*s+c[7]*u;
  wrong|=hypot((x-q[0])*sx,(y-q[1])*sy)>position;
  wrong|=fabs(expected-q[7])>power*fmax(fmax(expected,q[7]),1e-20);
 }
 if(wrong)atomicOr(flags+leaf,32);
}
// For an all-valid leaf the midpoint rule integrates quadratic launch power
// exactly. It changes physical flux, not image normalization.
__global__ void adaptive_quadratic_flux_kernel(const double*r,const int*t,const int*parent,double*areas,int n){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=n||parent[6*i]<0)return;
 double corners=0,midpoints=0;
 for(int j=0;j<3;j++){corners+=r[11*parent[6*i+j]+7];midpoints+=r[11*parent[6*i+j+3]+7];}
 double mean=0;for(int j=0;j<3;j++)mean+=r[11*t[3*i+j]+7]/3;
 double target=mean+(midpoints-corners)/12;
 if(mean>0&&target>=0)areas[i]*=target/mean;
}
__device__ inline int adaptive_status(const double*q){
 int status=(int)q[9];
 bool finite=true;
 for(int k=0;k<11;k++)finite&=isfinite(q[k]);
 return finite&&q[8]>0&&status==0&&q[7]>=0?0:
        finite&&q[8]==0&&(status==1||status==2||status==7||status==11)?1:2;
}
__global__ void adaptive_status_kernel(const double*r,int n,int*out){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i<n)out[i]=adaptive_status(r+11*i);
}

// Fixed-width bisection leaves all ray states in the usual iteration-major
// order for the status, extent and power summaries. A short bracket or unknown
// ray requests replay by the compacting path, which can retire individual edges.
__global__ void adaptive_bracket_kernel(double*brackets,double*origins,int n,double z,
 const double*r,int first,int*replay,bool last){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i>=n)return;
 double*b=brackets+6*i;
 if(r){
  int state=adaptive_status(r+11*(first+i));
  if(state==2)atomicExch(replay,1);
  if(state==0)b[5]=first+i;
  int end=state==0?0:2;
  b[end]=origins[3*i];b[end+1]=origins[3*i+1];
 }
 if(last)return;
 if(hypot(b[0]-b[2],b[1]-b[3])<=b[4])atomicExch(replay,1);
 origins[3*i]=(b[0]+b[2])*.5;
 origins[3*i+1]=(b[1]+b[3])*.5;
 origins[3*i+2]=z;
}
// Linear launch-power integral reaching the sensor, including line/point images.
HD inline double sensor_power(const double*a,const double*b,const double*c,double sw,double sh){
 double ax=.5-a[0]/sw,ay=.5+a[1]/sh,bx=.5-b[0]/sw,by=.5+b[1]/sh,cx=.5-c[0]/sw,cy=.5+c[1]/sh;
 if(fmax(ax,fmax(bx,cx))<0||fmin(ax,fmin(bx,cx))>=1||fmax(ay,fmax(by,cy))<0||fmin(ay,fmin(by,cy))>=1)return 0.;
 if(fmin(ax,fmin(bx,cx))>=0&&fmax(ax,fmax(bx,cx))<=1&&fmin(ay,fmin(by,cy))>=0&&fmax(ay,fmax(by,cy))<=1)
  return (a[7]+b[7]+c[7])/3.;
 return triangle_box_launch_power(ax,ay,bx,by,cx,cy,0.,1.,0.,1.,a[7],b[7],c[7]);
}
// Landing extrema of EVERY strictly transmitted traced ray of each path (retained vertices,
// midpoints, crossings, witnesses, probes), for integral-only maps.
__global__ void adaptive_extent_kernel(const double*r,const int*ray_indices,const int*ranges,double*out){
 int path=blockIdx.x;__shared__ double lo_x[128],hi_x[128],lo_y[128],hi_y[128];
 double a=INFINITY,b=-INFINITY,c=INFINITY,d=-INFINITY;
 for(int k=ranges[path]+threadIdx.x;k<ranges[path+1];k+=blockDim.x){const double*q=r+11*ray_indices[k];
  if(q[8]>0&&q[9]==0){a=fmin(a,q[0]);b=fmax(b,q[0]);c=fmin(c,q[1]);d=fmax(d,q[1]);}}
 lo_x[threadIdx.x]=a;hi_x[threadIdx.x]=b;lo_y[threadIdx.x]=c;hi_y[threadIdx.x]=d;__syncthreads();
 for(int step=blockDim.x/2;step;step/=2){if(threadIdx.x<step){lo_x[threadIdx.x]=fmin(lo_x[threadIdx.x],lo_x[threadIdx.x+step]);
  hi_x[threadIdx.x]=fmax(hi_x[threadIdx.x],hi_x[threadIdx.x+step]);lo_y[threadIdx.x]=fmin(lo_y[threadIdx.x],lo_y[threadIdx.x+step]);
  hi_y[threadIdx.x]=fmax(hi_y[threadIdx.x],hi_y[threadIdx.x+step]);}__syncthreads();}
 if(!threadIdx.x){out[4*path]=lo_x[0];out[4*path+1]=hi_x[0];out[4*path+2]=lo_y[0];out[4*path+3]=hi_y[0];}
}
__global__ void adaptive_summary_kernel(const double*r,const int*ray_owner,const int*ray_indices,const int*ranges,
 const int*t,const double*areas,int paths,double sw,double sh,double*out,bool area_clip=false){
 int path=blockIdx.x,thread=threadIdx.x;double v[29]={};v[17]=v[19]=INFINITY;v[18]=v[20]=-INFINITY;
 __shared__ unsigned counts[13];__shared__ double partial[29][FLARE_SUMMARY_THREADS/32];
 if(thread<13)counts[thread]=0;__syncthreads();
 for(int k=ranges[path]+thread;k<ranges[path+1];k+=blockDim.x){
  int i=ray_indices[k];const double*q=r+11*i;v[0]++;
  int status=(int)q[9];if(status>=0&&status<13)atomicAdd(counts+status,1u);else v[28]++;
  for(int k=0;k<11;k++)if(!isfinite(q[k]))v[28]++;
  if(q[10]<-1000)v[28]++;
  if(ray_owner[i]>0&&q[8]>0){
   v[17]=fmin(v[17],q[0]);v[18]=fmax(v[18],q[0]);v[19]=fmin(v[19],q[1]);v[20]=fmax(v[20],q[1]);
   if(fabs(q[0])<=sw*.5&&fabs(q[1])<=sh*.5)v[21]++;
   v[23]=fmax(v[23],q[7]);
  }
 }
 for(int i=ranges[paths+1+path]+thread;i<ranges[paths+2+path];i+=blockDim.x){
  v[25]++;const int*idx=t+3*i;
  const double*a=r+11*idx[0],*b=r+11*idx[1],*c=r+11*idx[2];
  if(!(a[8]>0&&b[8]>0&&c[8]>0)){if(a[8]>0||b[8]>0||c[8]>0)v[24]++;continue;}
  // The production raster integrates linearly varying transport over each
  // pixel's launch preimage. Integrate the same field for sensor power/moments.
  if(area_clip){
   double ps=a[7]+b[7]+c[7],xs=a[0]+b[0]+c[0],ys=a[1]+b[1]+c[1];
   v[14]+=areas[i]*sensor_power(a,b,c,sw,sh);v[22]+=areas[i]*ps/3.;
   v[15]+=areas[i]*(ps*xs+a[7]*a[0]+b[7]*b[0]+c[7]*c[0])/12.;
   v[16]+=areas[i]*(ps*ys+a[7]*a[1]+b[7]*b[1]+c[7]*c[1])/12.;
   continue;
  }
  for(int j=0;j<3;j++){
   const double*q=r+11*idx[j];double weight=areas[i]/3*fmax(q[7],0.);
   v[22]+=weight;v[15]+=weight*q[0];v[16]+=weight*q[1];
   if(fabs(q[0])<=sw*.5&&fabs(q[1])<=sh*.5)v[14]+=weight;
  }
 }
 int lane=thread%32,warp=thread/32,warps=blockDim.x/32;
 for(int k=0;k<29;k++){
  if(k>=1&&k<=13)continue;double value=v[k];
  for(int offset=16;offset;offset/=2)value=summary_combine(k,value,__shfl_down_sync(0xffffffffu,value,offset));
  if(!lane)partial[k][warp]=value;
 }
 __syncthreads();
 if(warp==0)for(int k=0;k<29;k++){
  if(k>=1&&k<=13){if(!lane)out[path*29+k]=counts[k-1];continue;}
  double value=lane<warps?partial[k][lane]:k==17||k==19?INFINITY:k==18||k==20||k==23?-INFINITY:0.;
  for(int offset=16;offset;offset/=2)value=summary_combine(k,value,__shfl_down_sync(0xffffffffu,value,offset));
  if(!lane)out[path*29+k]=isfinite(value)?value:0.;
 }
 __syncthreads();if(!thread&&out[path*29+22]>0){out[path*29+15]/=out[path*29+22];out[path*29+16]/=out[path*29+22];}
}

struct AdaptiveTriangle {int a,b,c,owner;double area;bool done;int mid[3]={-1,-1,-1};bool witness_unknown=false;
 int quadratic_parent[6]={-1,-1,-1,-1,-1,-1};};
using AdaptiveCancel=int(*)();
// settings (optional, production route): [0] unused, [1] position_px, [2] relative power,
// [3] all-valid candidate area (twice px^2), [4] boundary_px, [5] crossing_fraction (0: no
// clipping), [6] launch disk area (mm^2), [7] rim points, [8] rim radius (mm).
// Without settings the original preview behaviour is unchanged. stride: output columns per
// path (29; 32 adds unknown launch measure, clipped fans and bisection rays).
static cudaError_t adaptive_flare(GPUContext*c,const double*s,int count,const double*origins,int rays,
 const double*direction,double plane,const int*paths,int path_count,const int*triangles,const double*areas,int triangle_count,
 const double*color,double*out,int width,int height,double sw,double sh,int levels,int reset,AdaptiveCancel cancel,
 const double*settings=nullptr,int stride=29,const double*maps=nullptr,int map_stride=12,bool integral_only=false,
 const LaunchTexture*texture=nullptr){
 double position=.25,power_tolerance=.025,area_limit=.2,boundary=0,crossing_fraction=0,disk_area=0,rim_count=0,rim_radius=0;
 if(settings){position=settings[1];power_tolerance=settings[2];area_limit=settings[3];boundary=settings[4];
  crossing_fraction=settings[5];disk_area=settings[6];rim_count=settings[7];rim_radius=settings[8];}
 bool production=settings!=nullptr;
 bool rigorous=production&&settings[0]>=2;
 int witness_count=rigorous?(int)settings[9]:0;
 // Sparse meshes normally use far less than uniform subdivision's upper bound.
 // Keep production ray states bounded at 256 MiB and preserve live states on
 // growth. The old preview keeps its 128 MiB ceiling.
 const size_t ray_limit=(rigorous?256ull:128ull)<<20;
 size_t maximum=std::min((size_t)path_count*(rays+(size_t)triangle_count*((1ull<<(2*levels))-1)),(128ull<<20)/(11*sizeof(double)));
 if(rigorous)maximum=ray_limit/(11*sizeof(double)); // clipping and witness probes are not limited by uniform mesh vertex counts
 cudaError_t ad_error;
 // Point-source map parameters live on the device for this call only.
 struct MapBuffer{double*p=nullptr;~MapBuffer(){if(p)cudaFree(p);}}device_maps;
 if(maps){if(cudaMalloc(&device_maps.p,(size_t)path_count*map_stride*sizeof(double))!=cudaSuccess)return cudaErrorMemoryAllocation;
  if(cudaMemcpy(device_maps.p,maps,(size_t)path_count*map_stride*sizeof(double),cudaMemcpyHostToDevice)!=cudaSuccess)return cudaErrorInvalidValue;}
 #define AD_REQUIRE(call) do{ad_error=(call);if(ad_error!=cudaSuccess){cudaStreamSynchronize(c->stream);return ad_error;}}while(0)
 #define AD_CANCEL() do{if(cancel&&cancel()){cudaStreamSynchronize(c->stream);return cudaErrorNotReady;}}while(0)
 auto phase_clock=std::chrono::steady_clock::now();adaptive_phases[4]+=1;
 AD_CANCEL();
 // These arrays contain no state between completed area-map calls. A previous
 // large mesh can otherwise retain growth margins while a tighter call grows
 // its live ray states, exhausting the 512 MiB session despite fitting fresh.
 // Keep the frame, optical uploads and live-ray allocation; rebuild only this
 // scratch when the retained context has consumed half the session budget.
 if(rigorous&&c->bytes()>(256ull<<20)){
  AD_REQUIRE(cudaStreamSynchronize(c->stream));
  c->release_growth(c->o,c->oc,0);c->release_growth(c->d,c->dc,0);
  c->release_growth(c->triangles,c->triangle_capacity,0);c->triangle_data.clear();
  c->release_growth(c->flare_tri,c->flare_tc,0);c->flare_triangle_data.clear();
  c->release_growth(c->cal_valid,c->cal_vc,0);c->release_growth(c->path,c->pc,0);
  c->release_growth(c->aim_index,c->aim_ic,0);c->release_growth(c->transport,c->transport_capacity,0);
 }
 AD_REQUIRE(c->start_timing());AD_REQUIRE(c->surfaces(s,count));
 if(!integral_only)AD_REQUIRE(c->reserve(c->f,c->fc,(size_t)width*height*3));
 // Host refinement integrates linear vertex power over each pixel. Use that
 // same integral for resident meshes, independently of the subdivision policy.
 if(!integral_only){if(!reset&&(!c->precise.active||c->frame_width!=width||c->frame_height!=height))return cudaErrorInvalidValue;
  AD_REQUIRE(c->reserve(c->precise.data,c->precise.capacity,(size_t)width*height*3));}
 AD_REQUIRE(c->cached(c->flare_nodes,c->flare_nc,c->flare_paths,paths,(size_t)path_count*9));
 std::vector<double>points;points.reserve(maximum*3);
 std::vector<int>owner,retained;owner.reserve(maximum);retained.reserve(maximum);
 std::vector<AdaptiveTriangle>mesh;mesh.reserve((size_t)triangle_count*path_count);
 std::vector<int>traced(path_count,0),splits(path_count,0);
 auto edge_key=[](int a,int b){return (uint64_t)(unsigned)std::min(a,b)<<32|(unsigned)std::max(a,b);};
 // Every path uses the same initial mesh. Trace its vertices and first edge
 // midpoints together through the existing shared-prefix DAG, rather than
 // independently repeating every common interface for every ghost path.
 std::vector<uint64_t>initial_edges;initial_edges.reserve((size_t)triangle_count*3);
 for(int t=0;t<triangle_count;t++)for(int j=0;j<3;j++)initial_edges.push_back(edge_key(triangles[3*t+j],triangles[3*t+(j+1)%3]));
 std::sort(initial_edges.begin(),initial_edges.end());initial_edges.erase(std::unique(initial_edges.begin(),initial_edges.end()),initial_edges.end());
 std::vector<double>shared_origins(origins,origins+(size_t)rays*3);
 for(uint64_t key:initial_edges){int a=(int)(key>>32),b=(int)(unsigned)key;for(int k=0;k<3;k++)shared_origins.push_back((origins[3*a+k]+origins[3*b+k])*.5);}
 int initial=rays+(int)initial_edges.size();std::vector<int>initial_mids;initial_mids.reserve((size_t)triangle_count*3);
 AdaptiveMidpoints mid_cache;
 if(rigorous){mid_cache.reserve(initial_edges.size()*path_count);
  for(int p=0;p<path_count;p++)for(size_t j=0;j<initial_edges.size();j++){
   int a=(int)(initial_edges[j]>>32)+p*initial,b=(int)(unsigned)initial_edges[j]+p*initial;
   mid_cache.insert(edge_key(a,b),p*initial+rays+(int)j);}}
 if((size_t)initial*path_count>maximum)return cudaErrorNotSupported;
 size_t initial_size=(size_t)initial*path_count*11;
 if(c->rc*sizeof(double)>ray_limit){AD_REQUIRE(cudaFree(c->r));c->r=nullptr;c->rc=0;}
 AD_REQUIRE(c->reserve(c->r,c->rc,initial_size,true));
 for(int t=0;t<triangle_count;t++)for(int j=0;j<3;j++)initial_mids.push_back(rays+(int)(std::lower_bound(initial_edges.begin(),initial_edges.end(),edge_key(triangles[3*t+j],triangles[3*t+(j+1)%3]))-initial_edges.begin()));
 for(int p=0;p<path_count;p++){
  points.insert(points.end(),shared_origins.begin(),shared_origins.end());owner.insert(owner.end(),initial,p);
  retained.insert(retained.end(),rays,p+1);retained.insert(retained.end(),initial_edges.size(),-p-1);traced[p]=rigorous?initial:(int)initial_edges.size();
  for(int t=0;t<triangle_count;t++)mesh.push_back({triangles[3*t]+p*initial,triangles[3*t+1]+p*initial,triangles[3*t+2]+p*initial,p,areas[t],false});
 }
 V light={direction[0],direction[1],direction[2]};
 const double chord=rim_radius*(1-1e-9)*cos(3.141592653589793/fmax(rim_count,1.));
 // A witness has the same projected position at every level and on every path.
 std::vector<std::array<double,2>> projected(witness_count);
 for(int w=0;w<witness_count;w++){
  const double*p=origins+3*(rays-witness_count+w);
  double px=p[0],py=p[1],r=hypot(px,py);
  if(chord>0&&r>chord){px*=chord*(1-1e-10)/r;py*=chord*(1-1e-10)/r;}
  projected[w]={px,py};
 }
 auto contains=[&](const AdaptiveTriangle&t,int w)->bool{
  const double*a=points.data()+3*(size_t)t.a,*b=points.data()+3*(size_t)t.b,*q=points.data()+3*(size_t)t.c;
  const double px=projected[w][0],py=projected[w][1];
  double ux=b[0]-a[0],uy=b[1]-a[1],vx=q[0]-a[0],vy=q[1]-a[1],d=ux*vy-uy*vx;
  if(d==0)return false;double s=((px-a[0])*vy-(py-a[1])*vx)/d,u=(ux*(py-a[1])-uy*(px-a[0]))/d;
  return s>=-1e-10&&u>=-1e-10&&s+u<=1+1e-10;
 };
 std::vector<int>witness_leaf((size_t)witness_count*path_count,-1),cap(path_count,0),witness_unresolved(path_count,0),
   level_cap(path_count,0),bracket_cap(path_count,0),curve_cap(path_count,0),cap_reasons(path_count,0);
 if(witness_count){
  // The cache contains only initial leaf indices. Every call re-traces witnesses,
  // classifies the actual paths, and relocates them after each refinement.
  auto&layout=c->witness_layout;
  size_t coords=(size_t)rays*3,indices=(size_t)triangle_count*3;
  if(layout.leaves.size()!=witness_count||layout.chord!=chord||
     layout.origins.size()!=coords||memcmp(layout.origins.data(),origins,coords*sizeof(double))||
     layout.triangles.size()!=indices||memcmp(layout.triangles.data(),triangles,indices*sizeof(int))){
   GPUContext::WitnessLayout fresh;
   fresh.origins.assign(origins,origins+coords);fresh.triangles.assign(triangles,triangles+indices);
   fresh.leaves.assign(witness_count,-1);fresh.chord=chord;
   for(int w=0;w<witness_count;w++){
    if((w%128)==0)AD_CANCEL();
    for(int t=0;t<triangle_count;t++)if(contains(mesh[t],w)){fresh.leaves[w]=t;break;}
   }
   layout=std::move(fresh);
  }
  for(int p=0;p<path_count;p++)for(int w=0;w<witness_count;w++){
   int leaf=layout.leaves[w];witness_leaf[(size_t)p*witness_count+w]=leaf<0?-1:p*triangle_count+leaf;
  }
 }
 std::vector<int>gather_data,active_paths;std::vector<double>union_points;
 auto grow_rays=[&](size_t need,size_t live)->cudaError_t{
  if(need*11<=c->rc)return cudaSuccess;
  double*next=nullptr;size_t capacity=0;cudaError_t error=c->reserve(next,capacity,need*11,true);
  if(error!=cudaSuccess)return error;
  c->peak_bytes=std::max(c->peak_bytes,c->bytes()+capacity*sizeof(double));
  error=cudaMemcpyAsync(next,c->r,live*11*sizeof(double),cudaMemcpyDeviceToDevice,c->stream);
  if(error==cudaSuccess)error=cudaStreamSynchronize(c->stream);
  if(error!=cudaSuccess){cudaFree(next);return error;}
  cudaFree(c->r);c->r=next;c->rc=capacity;return cudaSuccess;
 };
 // Through refinement, o holds the same append-only coordinates as points.
 // After refinement, boundary probes can reuse the beginning of the buffer.
 size_t uploaded=0;
 auto upload_points=[&]()->cudaError_t{
  if(points.size()>c->oc)uploaded=0;
  auto error=c->reserve(c->o,c->oc,points.size());
  if(error!=cudaSuccess||uploaded==points.size())return error;
  error=cudaMemcpyAsync(c->o+uploaded,points.data()+uploaded,(points.size()-uploaded)*sizeof(double),
                        cudaMemcpyHostToDevice,c->stream);
  if(error==cudaSuccess)uploaded=points.size();
  return error;
 };
 auto trace_new=[&](size_t first,bool refining=false)->cudaError_t{
  size_t n=owner.size()-first;cudaError_t error;
  if((error=grow_rays(owner.size(),first))!=cudaSuccess)return error;
  if(first&&c->transport_mode&&path_count>=8&&!maps){
   // Different paths often request the very same dyadic mesh points. Share
   // transport only at bit-identical coordinates, with no spatial quantization.
   // A sparse union that would trace too much unused work uses the original
   // independent kernel instead. All selected rows keep their own path result.
   size_t slots=16;
   while(slots<n*2)slots*=2;
   std::vector<int>positions(slots,-1);
   union_points.clear();gather_data.clear();gather_data.reserve(n*2);active_paths.clear();
   std::vector<int>remap(path_count,-1);
   for(size_t i=first;i<owner.size();i++)if(remap[owner[i]]<0){remap[owner[i]]=(int)active_paths.size()/9;active_paths.insert(active_paths.end(),paths+9*owner[i],paths+9*owner[i]+9);}
   for(size_t i=first;i<owner.size();i++){
    const double*xyz=points.data()+3*i;
    uint64_t key[3];memcpy(key,xyz,sizeof(key));
    size_t slot=adaptive_hash(key[0]^adaptive_hash(key[1])^key[2])&(slots-1);
    while(positions[slot]>=0&&memcmp(union_points.data()+3*positions[slot],xyz,sizeof(key)))
     slot=(slot+1)&(slots-1);
    if(positions[slot]<0){
     positions[slot]=(int)(union_points.size()/3);
     union_points.insert(union_points.end(),xyz,xyz+3);
    }
    gather_data.push_back(remap[owner[i]]);gather_data.push_back(positions[slot]);
   }
   size_t shared=union_points.size()/3;
   int active=(int)active_paths.size()/9;
   if(active>=2&&shared*active<=n*4){
    error=c->reserve(c->transport,c->transport_capacity,shared*active*11);
    if(error==cudaSuccess)error=c->cached(c->flare_o,c->flare_oc,c->flare_origins,union_points.data(),union_points.size());
    if(error==cudaSuccess)error=c->cached(c->flare_nodes,c->flare_nc,c->flare_paths,active_paths.data(),active_paths.size());
    if(error==cudaSuccess)error=c->model_flags?c->trace_dag<true>(count,(int)shared,direction,plane,active_paths.data(),active,1,nullptr,c->transport):c->trace_dag<false>(count,(int)shared,direction,plane,active_paths.data(),active,1,nullptr,c->transport);
    if(error==cudaSuccess){
     if((error=c->reserve(c->aim_index,c->aim_ic,gather_data.size()))!=cudaSuccess)return error;
     if((error=cudaMemcpyAsync(c->aim_index,gather_data.data(),gather_data.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream))!=cudaSuccess)return error;
     adaptive_gather_kernel<<<(unsigned)((n+127)/128),128,0,c->stream>>>(c->transport,(int)shared,c->aim_index,(int)n,c->r+11*first);
     return cudaGetLastError();
    }
    if(error!=cudaErrorMemoryAllocation)return error;cudaGetLastError();c->dag_fallback=true;
   }
  }
  if((error=c->cached(c->flare_nodes,c->flare_nc,c->flare_paths,paths,(size_t)path_count*9))!=cudaSuccess)return error;
  if(refining){
   if((error=upload_points())!=cudaSuccess)return error;
  }else if((error=c->reserve(c->o,c->oc,n*3))!=cudaSuccess)return error;
  if((error=c->reserve(c->aim_index,c->aim_ic,n))!=cudaSuccess)return error;
  if(!refining&&(error=cudaMemcpyAsync(c->o,points.data()+3*first,n*3*sizeof(double),cudaMemcpyHostToDevice,c->stream))!=cudaSuccess)return error;
  if((error=cudaMemcpyAsync(c->aim_index,owner.data()+first,n*sizeof(int),cudaMemcpyHostToDevice,c->stream))!=cudaSuccess)return error;
  adaptive_trace_kernel<<<(unsigned)((n+127)/128),128,0,c->stream>>>(c->s,count,c->o+(refining?3*first:0),(int)n,c->aim_index,c->flare_nodes,light,plane,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,c->r+11*first,device_maps.p,map_stride);
  return cudaGetLastError();
 };
 c->dag_used=false;c->dag_fallback=false;
 if(c->transport_mode&&path_count>=8&&!maps){
  AD_REQUIRE(c->cached(c->flare_o,c->flare_oc,c->flare_origins,shared_origins.data(),shared_origins.size()));
  ad_error=c->model_flags?c->trace_dag<true>(count,initial,direction,plane,paths,path_count):c->trace_dag<false>(count,initial,direction,plane,paths,path_count);
  if(ad_error!=cudaSuccess){if(ad_error!=cudaErrorMemoryAllocation)return ad_error;cudaGetLastError();c->dag_fallback=true;}
 }
 if(!c->dag_used)AD_REQUIRE(trace_new(0,rigorous));
 if(rigorous){AD_REQUIRE(c->reserve(c->d,c->dc,path_count));AD_REQUIRE(cudaMemsetAsync(c->d,0,path_count*sizeof(double),c->stream));}
 c->triangle_data.clear();c->flare_triangle_data.clear();
 double sx=width/sw,sy=height/sh;
 for(int level=0;level<levels+(rigorous?1:0);level++){
  AD_CANCEL();std::vector<int>indices;indices.reserve(mesh.size()*3);
  AD_REQUIRE(c->reserve(c->path,c->pc,mesh.size()));
  std::vector<int>candidates,flags(mesh.size(),1);
  candidates.reserve(mesh.size());
  if(level&&!rigorous){
   for(const auto&t:mesh){indices.push_back(t.a);indices.push_back(t.b);indices.push_back(t.c);}
   AD_REQUIRE(c->reserve(c->triangles,c->triangle_capacity,indices.size()));
   AD_REQUIRE(cudaMemcpyAsync(c->triangles,indices.data(),indices.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
   adaptive_candidate_kernel<<<(unsigned)((mesh.size()+127)/128),128,0,c->stream>>>(c->r,c->triangles,(int)mesh.size(),sx,sy,c->path,area_limit);
   AD_REQUIRE(cudaGetLastError());AD_REQUIRE(c->download(flags.data(),c->path,flags.size()*sizeof(int)));
  }
  for(size_t t=0;t<mesh.size();t++)if(flags[t]&&!(production&&mesh[t].done))candidates.push_back((int)t);
  if(candidates.empty())break;
  std::vector<uint64_t>edges;edges.reserve(candidates.size()*3);
  indices.clear();for(int t:candidates){const auto&q=mesh[t];indices.push_back(q.a);indices.push_back(q.b);indices.push_back(q.c);
   if(level){edges.push_back(edge_key(q.a,q.b));edges.push_back(edge_key(q.b,q.c));edges.push_back(edge_key(q.c,q.a));}}
  if(level){std::sort(edges.begin(),edges.end());edges.erase(std::unique(edges.begin(),edges.end()),edges.end());}
  if(rigorous)edges.erase(std::remove_if(edges.begin(),edges.end(),[&](uint64_t key){return mid_cache.find(key)>=0;}),edges.end());
  size_t first=owner.size();if(first+edges.size()>maximum)return cudaErrorNotSupported;
  if(rigorous)mid_cache.reserve(edges.size());
  if(rigorous)for(size_t i=0;i<edges.size();i++)mid_cache.insert(edges[i],(int)(first+i));
  std::vector<int>mids; mids.reserve(candidates.size()*3);
  for(int t:candidates){const auto&q=mesh[t];int v[3]={q.a,q.b,q.c};for(int j=0;j<3;j++)mids.push_back(rigorous?mid_cache.find(edge_key(v[j],v[(j+1)%3])):level?(int)first+(int)(std::lower_bound(edges.begin(),edges.end(),edge_key(v[j],v[(j+1)%3]))-edges.begin()):q.owner*initial+initial_mids[3*(t%triangle_count)+j]);}
  for(uint64_t key:edges){int a=(int)(key>>32),b=(int)(unsigned)key,p=owner[a];
   for(int k=0;k<3;k++)points.push_back((points[3*(size_t)a+k]+points[3*(size_t)b+k])*.5);
   owner.push_back(p);retained.push_back(-p-1);traced[p]++;
  }
  if(level&&first<owner.size())AD_REQUIRE(trace_new(first,rigorous));
  AD_CANCEL();
  AD_REQUIRE(c->reserve(c->triangles,c->triangle_capacity,indices.size()));
  AD_REQUIRE(cudaMemcpyAsync(c->triangles,indices.data(),indices.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
  AD_REQUIRE(c->reserve(c->flare_tri,c->flare_tc,mids.size()));
  AD_REQUIRE(cudaMemcpyAsync(c->flare_tri,mids.data(),mids.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
  if(rigorous){
   std::vector<int>candidate_owners;candidate_owners.reserve(candidates.size());for(int t:candidates)candidate_owners.push_back(mesh[t].owner);
   AD_REQUIRE(upload_points());
   AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,candidate_owners.size()));AD_REQUIRE(cudaMemcpyAsync(c->aim_index,candidate_owners.data(),candidate_owners.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
   adaptive_scale_kernel<<<(unsigned)((candidates.size()+127)/128),128,0,c->stream>>>(c->r,c->o,c->triangles,c->flare_tri,c->aim_index,(int)candidates.size(),sx,sy,c->d);AD_REQUIRE(cudaGetLastError());
  }
  adaptive_split_kernel<<<(unsigned)((candidates.size()+127)/128),128,0,c->stream>>>(c->r,c->triangles,c->flare_tri,(int)candidates.size(),sx,sy,c->path,position,power_tolerance,boundary,rigorous,c->o,c->aim_index,c->d,settings&&settings[0]>=3,width*.5,height*.5,rigorous?settings[11]:.01);
  AD_REQUIRE(cudaGetLastError());flags.resize(candidates.size());if(!rigorous)AD_REQUIRE(c->download(flags.data(),c->path,flags.size()*sizeof(int)));
  if(rigorous){
   // Only candidates can change this level. Map active witnesses directly
   // into the candidate index buffer and OR the flags before one download.
   std::vector<int>candidate_index(mesh.size(),-1),pairs;
   for(size_t i=0;i<candidates.size();i++){
    candidate_index[candidates[i]]=(int)i;
    for(int j=0;j<3;j++)mesh[candidates[i]].mid[j]=mids[3*i+j];
   }
   pairs.reserve((size_t)witness_count*path_count*2);
   for(int p=0;p<path_count;p++)for(int w=0;w<witness_count;w++){
    int leaf=witness_leaf[(size_t)p*witness_count+w];
    if(leaf<0||candidate_index[leaf]<0)continue;
    pairs.push_back(p*initial+rays-witness_count+w);
    pairs.push_back(candidate_index[leaf]);
   }
   if(!pairs.empty()){
    AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,pairs.size()));
    AD_REQUIRE(cudaMemcpyAsync(c->aim_index,pairs.data(),pairs.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
    adaptive_witness_kernel<<<(unsigned)((pairs.size()/2+127)/128),128,0,c->stream>>>(c->r,c->o,c->triangles,c->aim_index,(int)pairs.size()/2,sx,sy,position,power_tolerance,c->path);
    AD_REQUIRE(cudaGetLastError());
   }
   AD_REQUIRE(c->download(flags.data(),c->path,flags.size()*sizeof(int)));
   for(size_t i=0;i<candidates.size();i++)mesh[candidates[i]].witness_unknown=(flags[i]&64)!=0;
   if(level==levels){for(size_t i=0;i<candidates.size();i++)if(flags[i]){int p=mesh[candidates[i]].owner;cap[p]++;level_cap[p]++;cap_reasons[p]|=flags[i];if(flags[i]&32)witness_unresolved[p]++;}break;}
  }
  std::vector<int>chosen(mesh.size(),-1),made(path_count,0);
  for(size_t i=0;i<candidates.size();i++)if(flags[i]){chosen[candidates[i]]=(int)i;made[mesh[candidates[i]].owner]++;}
   else if(production)mesh[candidates[i]].done=true;
  if(std::none_of(made.begin(),made.end(),[](int n){return n>0;}))break;
  for(size_t i=first;i<owner.size();i++)if(made[owner[i]])retained[i]=owner[i]+1;
  if(!level)for(int p=0;p<path_count;p++)if(made[p])for(int i=rays;i<initial;i++)retained[(size_t)p*initial+i]=p+1;
  std::vector<AdaptiveTriangle>next;next.reserve(mesh.size()+3*candidates.size());
  std::vector<int>next_index(mesh.size(),-1),child_count(mesh.size(),1);
  size_t cursor=0;
  if(rigorous){
   // Incorporate a split edge in both incident faces. One- and two-edge green
   // splits avoid a hanging edge without spreading uniform red refinement over
   // the entire pupil. Previously rejected neighbors are evaluated again.
   // Each edge already has a unique midpoint ID shared by its incident faces.
   std::vector<unsigned char>split_mid(owner.size());
   for(size_t i=0;i<candidates.size();i++)if(flags[i])
    for(int j=0;j<3;j++)split_mid[mids[3*i+j]]=1;
   for(size_t i=0;i<mesh.size();i++){
    const auto&t=mesh[i];int v[3]={t.a,t.b,t.c},mask=0;const int*m=t.mid;
    for(int j=0;j<3;j++)if(split_mid[m[j]])mask|=1<<j;
    next_index[i]=(int)next.size();if(!mask){next.push_back(t);continue;}splits[t.owner]++;
    auto append=[&](int a,int b,int c,double fraction){next.push_back({a,b,c,t.owner,t.area*fraction,false});};
    if(mask==7){child_count[i]=4;append(v[0],m[0],m[2],.25);append(m[0],v[1],m[1],.25);append(m[2],m[1],v[2],.25);append(m[0],m[1],m[2],.25);}
    else if(mask==1||mask==2||mask==4){int j=mask==1?0:mask==2?1:2;child_count[i]=2;
     append(v[j],m[j],v[(j+2)%3],.5);append(m[j],v[(j+1)%3],v[(j+2)%3],.5);}
    else{int j=0;while(!(mask&(1<<j))||!(mask&(1<<((j+1)%3))))j++;
     int a=v[j],b=v[(j+1)%3],c=v[(j+2)%3],ab=m[j],bc=m[(j+1)%3];child_count[i]=3;
     append(b,bc,ab,.25);append(a,ab,c,.5);append(ab,bc,c,.25);}
   }
  }else{
  for(int p=0;p<path_count;p++){
   size_t begin=cursor;while(cursor<mesh.size()&&mesh[cursor].owner==p)cursor++;
   splits[p]+=made[p];
   for(size_t i=begin;i<cursor;i++)if(chosen[i]<0){next_index[i]=(int)next.size();next.push_back(mesh[i]);}
   for(size_t i=begin;i<cursor;i++)if(chosen[i]>=0){
    const auto&t=mesh[i];const int*m=mids.data()+3*chosen[i];double a=t.area*.25;next_index[i]=(int)next.size();
    next.push_back({t.a,m[0],m[2],p,a,false});next.push_back({m[0],t.b,m[1],p,a,false});next.push_back({m[2],m[1],t.c,p,a,false});next.push_back({m[0],m[1],m[2],p,a,false});
   }
  }
  }
  if(rigorous)for(int p=0;p<path_count;p++)for(int w=0;w<witness_count;w++){
   int&leaf=witness_leaf[(size_t)p*witness_count+w];if(leaf<0)continue;
   int old=leaf;leaf=next_index[old];if(child_count[old]>1){int base=leaf;leaf=-1;
    for(int j=0;j<child_count[old];j++)if(contains(next[base+j],w)){leaf=base+j;break;}}
  }
  mesh.swap(next);
 }
 std::vector<double>unknown_area(path_count,0.),root_uncertainty(path_count,0.);std::vector<int>clipped(path_count,0),bisected(path_count,0);
 adaptive_phases[0]+=adaptive_phase_lap(phase_clock);
 if(production){
  // Classify every ray once: transmitted, resolved loss, unknown.
  auto classify=[&](size_t first,size_t n,std::vector<int>&state)->cudaError_t{
   cudaError_t error;if(!n)return cudaSuccess;if((error=c->reserve(c->path,c->pc,n))!=cudaSuccess)return error;
   adaptive_status_kernel<<<(unsigned)((n+127)/128),128,0,c->stream>>>(c->r+11*first,(int)n,c->path);
   if((error=cudaGetLastError())!=cudaSuccess)return error;state.resize(n);return c->download(state.data(),c->path,n*sizeof(int));
  };
  std::vector<int>state;AD_REQUIRE(classify(0,owner.size(),state));
  if(rigorous){
   std::vector<AdaptiveTriangle>integrated;integrated.reserve(mesh.size()*2);
   for(const auto&t:mesh){
    bool all=true,any=false,unknown=t.witness_unknown;
    int v[6]={t.a,t.b,t.c,t.mid[0],t.mid[1],t.mid[2]};
    for(int j=0;j<6;j++)if(v[j]>=0){all&=state[v[j]]==0;any|=state[v[j]]==0;unknown|=state[v[j]]==2;}
    if(unknown){unknown_area[t.owner]+=t.area;continue;}
    if(all&&t.mid[0]<0){cap[t.owner]++;integrated.push_back(t);continue;}
    if(!any)continue;
    // The tested midpoint rays are part of the retained geometry. Dropping them
    // can erase an admitted corner whose three original vertices are blocked.
    const int child[4][3]={{0,3,5},{3,1,4},{5,4,2},{3,4,5}};
    if(t.mid[0]>=0)for(int j=0;j<4;j++){
     AdaptiveTriangle sub={v[child[j][0]],v[child[j][1]],v[child[j][2]],t.owner,t.area*.25,true};
     if(all)std::copy(v,v+6,sub.quadratic_parent);integrated.push_back(sub);
    }
    else integrated.push_back(t);
   }
   mesh.swap(integrated);
  }
  // Triangles touching an unknown outcome are excluded; their measure is reported.
  // Mixed triangles (transmitted and resolved-loss vertices) are clipped below.
  std::vector<AdaptiveTriangle>kept;kept.reserve(mesh.size());std::vector<AdaptiveTriangle>mixed_list;
  for(const auto&t:mesh){int sa=state[t.a],sb=state[t.b],sc=state[t.c];
   if(sa==2||sb==2||sc==2){unknown_area[t.owner]+=t.area;continue;}
   int nv=(sa==0)+(sb==0)+(sc==0);if(nv==3)kept.push_back(t);else if(nv)mixed_list.push_back(t);}
  if(crossing_fraction>0&&!mixed_list.empty()){
   // Unique mixed edges, bisected on the device until the bracket is below crossing_fraction
   // of the edge. The vertex's launch point is the bracket midpoint (unbiased root estimate);
   // its ray is the transmitting end's.
   std::vector<uint64_t>keys;for(const auto&t:mixed_list){int v[3]={t.a,t.b,t.c};
    for(int j=0;j<3;j++){int a=v[j],b=v[(j+1)%3];if((state[a]==0)!=(state[b]==0))keys.push_back(edge_key(a,b));}}
   std::sort(keys.begin(),keys.end());keys.erase(std::unique(keys.begin(),keys.end()),keys.end());
   size_t n=keys.size();std::vector<int>good(n),bad(n),good_ray(n),edge_unknown(n,0);std::vector<double>g(2*n),b(2*n),length(n);
   for(size_t e=0;e<n;e++){int u=(int)(keys[e]>>32),v=(int)(unsigned)keys[e];int gi=state[u]==0?u:v,bi=state[u]==0?v:u;
    good[e]=gi;bad[e]=bi;good_ray[e]=gi;for(int k=0;k<2;k++){g[2*e+k]=points[3*(size_t)gi+k];b[2*e+k]=points[3*(size_t)bi+k];}
    length[e]=hypot(g[2*e]-b[2*e],g[2*e+1]-b[2*e+1]);}
   int iterations=(int)ceil(log2(1/crossing_fraction));std::vector<int>active,mid_state;
   double z=points[2];
   bool resident=false;
   const size_t base=owner.size();
   if(rigorous&&iterations>0&&iterations<=24&&n*(iterations+1)<=maximum-base){
    // One upload and one readback for the whole chain. Reserve the state
    // array once, avoiding a growing device-to-device copy at every step.
    std::vector<double>brackets(6*n);
    std::vector<int>edge_owner(n);
    for(size_t i=0;i<n;i++){
     double*row=brackets.data()+6*i;
     row[0]=g[2*i];row[1]=g[2*i+1];row[2]=b[2*i];row[3]=b[2*i+1];
     row[4]=crossing_fraction*length[i];row[5]=good[i];
     edge_owner[i]=owner[good[i]];
    }
    AD_REQUIRE(grow_rays(base+n*(iterations+1),base));
    AD_REQUIRE(c->reserve(c->d,c->dc,brackets.size()));
    AD_REQUIRE(c->reserve(c->o,c->oc,3*n));
    AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,n));
    AD_REQUIRE(c->cached(c->flare_nodes,c->flare_nc,c->flare_paths,paths,(size_t)path_count*9));
    AD_REQUIRE(cudaMemcpyAsync(c->d,brackets.data(),brackets.size()*sizeof(double),cudaMemcpyHostToDevice,c->stream));
    AD_REQUIRE(cudaMemcpyAsync(c->aim_index,edge_owner.data(),n*sizeof(int),cudaMemcpyHostToDevice,c->stream));
    AD_REQUIRE(cudaMemsetAsync(c->path,0,sizeof(int),c->stream));
    unsigned blocks=(unsigned)((n+127)/128);
    adaptive_bracket_kernel<<<blocks,128,0,c->stream>>>(c->d,c->o,(int)n,z,nullptr,0,c->path,false);
    AD_REQUIRE(cudaGetLastError());
    for(int it=0;it<iterations;it++){
     AD_CANCEL();
     int first=(int)(base+n*it);
     adaptive_trace_kernel<<<blocks,128,0,c->stream>>>(c->s,count,c->o,(int)n,c->aim_index,c->flare_nodes,
      light,plane,c->barrel,c->barrel_count,c->models,c->model_layers,c->model_flags,c->wavelength,
      c->r+11*first,device_maps.p,map_stride);
     AD_REQUIRE(cudaGetLastError());
     adaptive_bracket_kernel<<<blocks,128,0,c->stream>>>(c->d,c->o,(int)n,z,c->r,first,c->path,it+1==iterations);
     AD_REQUIRE(cudaGetLastError());
    }
    int replay=0;
    AD_REQUIRE(c->download(&replay,c->path,sizeof(int)));
    if(!replay){
     AD_REQUIRE(c->download(brackets.data(),c->d,brackets.size()*sizeof(double)));
     // Only the final crossing vertices participate in the launch mesh.
     // Intermediate rays need IDs and owners for summaries, but no host xyz.
     points.resize(3*(base+n*iterations));
     for(int it=0;it<iterations;it++)owner.insert(owner.end(),edge_owner.begin(),edge_owner.end());
     for(size_t i=0;i<n;i++){
      const double*row=brackets.data()+6*i;
      g[2*i]=row[0];g[2*i+1]=row[1];b[2*i]=row[2];b[2*i+1]=row[3];good_ray[i]=(int)row[5];
      int p=edge_owner[i];traced[p]+=iterations;bisected[p]+=iterations;
      retained.push_back(-p-1);
     }
     for(int it=1;it<iterations;it++)for(int p:edge_owner)retained.push_back(-p-1);
     resident=true;
    }
   }
   for(int it=0;!resident&&it<iterations;it++){
    AD_CANCEL();active.clear();
    for(size_t e=0;e<n;e++)if(!edge_unknown[e]&&hypot(g[2*e]-b[2*e],g[2*e+1]-b[2*e+1])>crossing_fraction*length[e])active.push_back((int)e);
    if(active.empty())break;size_t first=owner.size();if(first+active.size()>maximum)return cudaErrorNotSupported;
    for(int e:active){int pth=owner[good[e]];points.push_back((g[2*e]+b[2*e])*.5);points.push_back((g[2*e+1]+b[2*e+1])*.5);points.push_back(z);
     owner.push_back(pth);retained.push_back(-pth-1);traced[pth]++;bisected[pth]++;}
    AD_REQUIRE(trace_new(first));AD_REQUIRE(classify(first,active.size(),mid_state));
    for(size_t k=0;k<active.size();k++){int e=active[k];double mx=points[3*(first+k)],my=points[3*(first+k)+1];
     if(mid_state[k]==0){g[2*e]=mx;g[2*e+1]=my;good_ray[e]=(int)(first+k);}else if(mid_state[k]==1){b[2*e]=mx;b[2*e+1]=my;}else edge_unknown[e]=1;}
   }
   // Crossing vertices: launch point at the bracket midpoint, ray copied from the transmitting end.
   size_t first=owner.size();if(first+n>maximum)return cudaErrorNotSupported;std::vector<int>pairs(2*n);
   for(size_t e=0;e<n;e++){int pth=owner[good[e]];points.push_back((g[2*e]+b[2*e])*.5);points.push_back((g[2*e+1]+b[2*e+1])*.5);points.push_back(z);
    owner.push_back(pth);retained.push_back(pth+1);pairs[2*e]=0;pairs[2*e+1]=good_ray[e];}
   AD_REQUIRE(grow_rays(owner.size(),first));
   AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,pairs.size()));
   AD_REQUIRE(cudaMemcpyAsync(c->aim_index,pairs.data(),pairs.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
   adaptive_gather_kernel<<<(unsigned)((n+127)/128),128,0,c->stream>>>(c->r,1,c->aim_index,(int)n,c->r+11*first);AD_REQUIRE(cudaGetLastError());
   auto crossing=[&](int a,int b)->int{size_t e=std::lower_bound(keys.begin(),keys.end(),edge_key(a,b))-keys.begin();return edge_unknown[e]?-1:(int)(first+e);};
   auto launch_area=[&](int a,int b,int q)->double{const double*pa=points.data()+3*(size_t)a,*pb=points.data()+3*(size_t)b,*pq=points.data()+3*(size_t)q;
    return fabs((pb[0]-pa[0])*(pq[1]-pa[1])-(pb[1]-pa[1])*(pq[0]-pa[0]))*.5/disk_area;};
   struct Chord {int a,b,anchor,owner;double edge;};std::vector<Chord>chords;
   for(const auto&t:mixed_list){int v[3]={t.a,t.b,t.c},r=-1,nv=0;for(int j=0;j<3;j++)nv+=state[v[j]]==0;
    double edge=0;for(int j=0;j<3;j++){const double*a=points.data()+3*(size_t)v[j],*b=points.data()+3*(size_t)v[(j+1)%3];edge=fmax(edge,hypot(a[0]-b[0],a[1]-b[1]));}
    if(nv==1){for(int j=0;j<3;j++)if(state[v[j]]==0)r=j;int a=v[r],b=v[(r+1)%3],q=v[(r+2)%3];int xab=crossing(a,b),xca=crossing(q,a);
     if(xab<0||xca<0){unknown_area[t.owner]+=t.area;continue;}
     if(rigorous)chords.push_back({xab,xca,a,t.owner,edge});else kept.push_back({a,xab,xca,t.owner,launch_area(a,xab,xca),true});clipped[t.owner]++;}
    else{for(int j=0;j<3;j++)if(state[v[j]]!=0)r=j;int q=v[r],a=v[(r+1)%3],b=v[(r+2)%3];int xbc=crossing(b,q),xca=crossing(q,a);
     if(xbc<0||xca<0){unknown_area[t.owner]+=t.area;continue;}
     kept.push_back({a,b,xbc,t.owner,launch_area(a,b,xbc),true});
     if(rigorous)chords.push_back({xbc,xca,a,t.owner,edge});else kept.push_back({a,xbc,xca,t.owner,launch_area(a,xbc,xca),true});clipped[t.owner]+=2;}
   }
   if(rigorous&&!chords.empty()){
    // Independent normal probes bound each boundary chord's sagitta. Most smooth
    // arcs settle with two rays; corners acquire extra root vertices instead of
    // losing their admitted area. The depth cap is checked, never silently accepted.
    auto read=[&](size_t first,size_t n,std::vector<double>&r)->cudaError_t{r.resize(n*11);return c->download(r.data(),c->r+11*first,n*11*sizeof(double));};
    auto status=[](const double*q)->int{bool finite=true;for(int j=0;j<11;j++)finite&=isfinite(q[j]);int s=(int)q[9];
     return finite&&q[8]>0&&s==0&&q[7]>=0?0:finite&&q[8]==0&&(s==1||s==2||s==7||s==11)?1:2;};
    auto add=[&](double x,double y,int p){points.push_back(x);points.push_back(y);points.push_back(z);owner.push_back(p);retained.push_back(-p-1);traced[p]++;};
    auto finish=[&](const Chord&q){kept.push_back({q.anchor,q.a,q.b,q.owner,launch_area(q.anchor,q.a,q.b),true});};
    int debug_lines=0;
    // The curvature solver needs its own margin beyond mesh refinement: a
    // mapped boundary can require additional root segments at 640/1280 even
    // after the source triangles satisfy their stopping criteria. Keep a
    // finite checked cap and the same position/sagitta tolerances.
    const int curvature_levels=std::min(14,std::max(12,levels+2));
    for(int depth=0;!chords.empty()&&depth<=curvature_levels;depth++){
     AD_CANCEL();size_t n=chords.size();std::vector<double>geometry(n*8),ends(n*22),probe;
     // Download only boundary endpoints, not the whole resident state array.
     std::vector<int>ep(n*4);for(size_t i=0;i<n;i++){ep[4*i]=0;ep[4*i+1]=chords[i].a;ep[4*i+2]=0;ep[4*i+3]=chords[i].b;}
     AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,ep.size()));AD_REQUIRE(cudaMemcpyAsync(c->aim_index,ep.data(),ep.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
     AD_REQUIRE(c->reserve(c->transport,c->transport_capacity,22*n));
     adaptive_gather_kernel<<<(unsigned)((2*n+127)/128),128,0,c->stream>>>(c->r,1,c->aim_index,(int)(2*n),c->transport);
     AD_REQUIRE(cudaGetLastError());AD_REQUIRE(c->download(ends.data(),c->transport,ends.size()*sizeof(double)));
     size_t first=owner.size();if(first+2*n>maximum)return cudaErrorNotSupported;
     for(size_t i=0;i<n;i++){
      const auto&q=chords[i];const double*a=points.data()+3*(size_t)q.a,*b=points.data()+3*(size_t)q.b,*anchor=points.data()+3*(size_t)q.anchor;
      double dx=b[0]-a[0],dy=b[1]-a[1],length=hypot(dx,dy),mx=(a[0]+b[0])*.5,my=(a[1]+b[1])*.5;
      double nx=length?-dy/length:0,ny=length?dx/length:0;if(nx*(anchor[0]-mx)+ny*(anchor[1]-my)<0){nx=-nx;ny=-ny;}
      double limit=fmax(settings[10]*length,2*crossing_fraction*q.edge),reach=fmin(limit,.5*length);
      double inner=INFINITY;
      for(int j=0;j<2;j++){const double*v=j?a:b;double ex=anchor[0]-v[0],ey=anchor[1]-v[1],d=nx*ey-ny*ex;
       if(fabs(d)>1e-300){double t=((v[0]-mx)*ey-(v[1]-my)*ex)/d;if(t>0)inner=fmin(inner,t*.5);}}
      double*g=geometry.data()+8*i;g[0]=mx;g[1]=my;g[2]=nx;g[3]=ny;g[4]=length;g[5]=limit;g[6]=reach;g[7]=inner;
      add(mx+nx*reach,my+ny*reach,q.owner);add(mx-nx*reach,my-ny*reach,q.owner);
     }
     AD_REQUIRE(trace_new(first));AD_REQUIRE(read(first,2*n,probe));
     std::vector<int>pending,active;std::vector<double>good_xy(2*n),bad_xy(2*n);std::vector<int>good_r(n,-1),bad_state(n,1);
     for(size_t i=0;i<n;i++){
      const double*g=geometry.data()+8*i,*a=probe.data()+22*i,*b=a+11,*ea=ends.data()+22*i,*eb=ea+11;
      double slack=2*g[6]*hypot((eb[0]-ea[0])*sx,(eb[1]-ea[1])*sy)/fmax(g[4],1e-300);
      bool settled=status(a)==0&&status(b)==1&&hypot((a[0]-(ea[0]+eb[0])*.5)*sx,(a[1]-(ea[1]+eb[1])*.5)*sy)+slack<=settings[11];
      // A chord shorter than its endpoint root brackets carries no resolvable
      // curvature information. In particular, an isolated transmitting boundary
      // point produces two tiny root estimates outside the valid set. Retain
      // the finite root estimate and account for its placement uncertainty;
      // do not demand a transmitting normal bracket below that resolution.
      bool root_limited=g[4]<=2*crossing_fraction*chords[i].edge&&hypot((ea[0]-eb[0])*sx,(ea[1]-eb[1])*sy)<=settings[11];
      if(root_limited)root_uncertainty[chords[i].owner]+=crossing_fraction*chords[i].edge*chords[i].edge/disk_area;
      if(g[4]==0||settled||root_limited){finish(chords[i]);continue;}
      // Keep a tested valid/lost normal bracket even when its mapped-position
      // bound still needs bisection. The later fan-constrained probe may be
      // closer to the blocked midpoint than this known transmitting endpoint;
      // replacing it can lose the bracket and select a different boundary root.
      if(status(a)==0&&status(b)==1){
       good_xy[2*i]=g[0]+g[2]*g[6];good_xy[2*i+1]=g[1]+g[3]*g[6];
       bad_xy[2*i]=g[0]-g[2]*g[6];bad_xy[2*i+1]=g[1]-g[3]*g[6];
       good_r[i]=(int)(first+2*i);active.push_back((int)i);
      }else pending.push_back((int)i);
     }
     if(pending.empty()&&active.empty())break;
     // A wider normal bracket exposes a curved edge or an aperture corner.
     first=owner.size();if(first+2*pending.size()>maximum)return cudaErrorNotSupported;
     for(int i:pending){const double*g=geometry.data()+8*i;double reach=fmax(g[4],g[5]),inner=fmin(reach,g[7]);
      good_xy[2*i]=g[0]+g[2]*inner;good_xy[2*i+1]=g[1]+g[3]*inner;bad_xy[2*i]=g[0]-g[2]*reach;bad_xy[2*i+1]=g[1]-g[3]*reach;
      add(good_xy[2*i],good_xy[2*i+1],chords[i].owner);add(bad_xy[2*i],bad_xy[2*i+1],chords[i].owner);}
     if(!pending.empty()){AD_REQUIRE(trace_new(first));AD_REQUIRE(read(first,2*pending.size(),probe));}
     std::vector<int>failed_normal;
     for(size_t k=0;k<pending.size();k++){int i=pending[k];int a=status(probe.data()+22*k),b=status(probe.data()+22*k+11);
      if(a==0&&b==1){good_r[i]=(int)(first+2*k);active.push_back(i);}
      else if(a!=2&&b!=2){bad_state[i]=b;failed_normal.push_back(i);}
      else {cap[chords[i].owner]++;bracket_cap[chords[i].owner]++;finish(chords[i]);
       unknown_area[chords[i].owner]+=chords[i].edge*chords[i].edge/disk_area;}}
     // A concave visible region can be narrower than the normal's available
     // distance inside this triangle. Its known transmitting anchor is still
     // a valid bracket endpoint. If the chord midpoint is truly blocked, use
     // the anchor-to-midpoint fan ray; it stays between the two boundary rays
     // and retains the same sagitta/mapped-position checks below. Merely failing
     // to find a normal bracket is never grounds to discard this admitted fan.
     if(!failed_normal.empty()){
      // A short chord at a clipped corner may have two transmitting
      // normal probes. Test out to the parent edge scale in that case.
      // The midpoint itself is a tested inner endpoint even when the
      // fan-constrained probe overshot a narrow transmitting sliver.
      first=owner.size();if(first+2*failed_normal.size()>maximum)return cudaErrorNotSupported;
      for(int i:failed_normal){const double*g=geometry.data()+8*i;
       double reach=bad_state[i]==1?fmax(g[4],g[5]):chords[i].edge;
       add(g[0],g[1],chords[i].owner);
       add(g[0]-g[2]*reach,g[1]-g[3]*reach,chords[i].owner);}
      AD_REQUIRE(trace_new(first));AD_REQUIRE(read(first,2*failed_normal.size(),probe));
      for(size_t k=0;k<failed_normal.size();k++){int i=failed_normal[k],s=status(probe.data()+22*k);
       const double*g=geometry.data()+8*i;
       if(s==0){
        s=status(probe.data()+22*k+11);
        if(s==1){
         good_xy[2*i]=g[0];good_xy[2*i+1]=g[1];good_r[i]=(int)(first+2*k);
         bad_xy[2*i]=points[3*(first+2*k+1)];bad_xy[2*i+1]=points[3*(first+2*k+1)+1];
         active.push_back(i);continue;}
       }
       if(s==1){const double*a=points.data()+3*(size_t)chords[i].anchor;
        good_xy[2*i]=a[0];good_xy[2*i+1]=a[1];good_r[i]=chords[i].anchor;
        bad_xy[2*i]=g[0];bad_xy[2*i+1]=g[1];active.push_back(i);continue;}
       if(std::getenv("LENSSTUDIO_AREA_DEBUG")&&debug_lines++<16){const auto&q=chords[i];const double*g=geometry.data()+8*i;
        std::fprintf(stderr,"AREA_BRACKET depth=%d midpoint_state=%d chord=%.17g edge=%.17g inner=%.17g area=%.17g a=%.17g,%.17g b=%.17g,%.17g anchor=%.17g,%.17g\n",depth,s,g[4],q.edge,g[7],launch_area(q.anchor,q.a,q.b),points[3*(size_t)q.a],points[3*(size_t)q.a+1],points[3*(size_t)q.b],points[3*(size_t)q.b+1],points[3*(size_t)q.anchor],points[3*(size_t)q.anchor+1]);}
       cap[chords[i].owner]++;bracket_cap[chords[i].owner]++;finish(chords[i]);
       if(s==2)unknown_area[chords[i].owner]+=chords[i].edge*chords[i].edge/disk_area;
      }
     }
     int iterations=(int)ceil(log2(2/crossing_fraction));
     for(int it=0;it<iterations&&!active.empty();it++){
      AD_CANCEL();first=owner.size();if(first+active.size()>maximum)return cudaErrorNotSupported;
      for(int i:active)add((good_xy[2*i]+bad_xy[2*i])*.5,(good_xy[2*i+1]+bad_xy[2*i+1])*.5,chords[i].owner);
      AD_REQUIRE(trace_new(first));AD_REQUIRE(read(first,active.size(),probe));
      for(size_t k=0;k<active.size();k++){int i=active[k],s=status(probe.data()+11*k);double x=points[3*(first+k)],y=points[3*(first+k)+1];
       if(s==0){good_xy[2*i]=x;good_xy[2*i+1]=y;good_r[i]=(int)(first+k);}else {bad_xy[2*i]=x;bad_xy[2*i+1]=y;if(s==2)bad_state[i]=2;}}
     }
     // Gather transmitting root rays in one transfer; per-chord synchronous
     // downloads would erase the benefit of resident transport.
     std::vector<int>root_pairs;root_pairs.reserve(active.size()*2);
     for(int i:active){root_pairs.push_back(0);root_pairs.push_back(good_r[i]);}
     std::vector<double>root_rays(active.size()*11);
     if(!active.empty()){
      AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,root_pairs.size()));AD_REQUIRE(cudaMemcpyAsync(c->aim_index,root_pairs.data(),root_pairs.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
      AD_REQUIRE(c->reserve(c->transport,c->transport_capacity,root_rays.size()));
      adaptive_gather_kernel<<<(unsigned)((active.size()+127)/128),128,0,c->stream>>>(c->r,1,c->aim_index,(int)active.size(),c->transport);
      AD_REQUIRE(cudaGetLastError());AD_REQUIRE(c->download(root_rays.data(),c->transport,root_rays.size()*sizeof(double)));
     }
     std::vector<Chord>next;std::vector<int>copies;size_t root_first=owner.size();size_t active_index=0;
     if(root_first+active.size()>maximum)return cudaErrorNotSupported;
     for(int i:active){const double*root_ray=root_rays.data()+11*active_index++;const double*g=geometry.data()+8*i;double x=(good_xy[2*i]+bad_xy[2*i])*.5,y=(good_xy[2*i+1]+bad_xy[2*i+1])*.5;
      double sag=fabs((x-g[0])*g[2]+(y-g[1])*g[3]);
      if(bad_state[i]==2){unknown_area[chords[i].owner]+=chords[i].edge*chords[i].edge/disk_area;cap[chords[i].owner]++;finish(chords[i]);continue;}
      bool need=sag>g[5]&&sag*g[4]>crossing_fraction*chords[i].edge*chords[i].edge;
      // Position of the root's transmitting ray must also agree with the chord.
      const double*ea=ends.data()+22*i,*eb=ea+11;
      double mapped_error=hypot((root_ray[0]-(ea[0]+eb[0])*.5)*sx,(root_ray[1]-(ea[1]+eb[1])*.5)*sy);
      need|=mapped_error>settings[11];
      if(!need||depth==curvature_levels){if(need){
       if(std::getenv("LENSSTUDIO_AREA_DEBUG")&&debug_lines++<16)
        std::fprintf(stderr,"AREA_CURVE depth=%d sag=%.17g limit=%.17g mapped=%.17g tolerance=%.17g length=%.17g edge=%.17g root=%.17g,%.17g a=%.17g,%.17g b=%.17g,%.17g\n",depth,sag,g[5],mapped_error,settings[11],g[4],chords[i].edge,x,y,points[3*(size_t)chords[i].a],points[3*(size_t)chords[i].a+1],points[3*(size_t)chords[i].b],points[3*(size_t)chords[i].b+1]);
       cap[chords[i].owner]++;curve_cap[chords[i].owner]++;}finish(chords[i]);continue;}
      int point=(int)owner.size();add(x,y,chords[i].owner);traced[chords[i].owner]--;retained.back()=chords[i].owner+1;copies.push_back(0);copies.push_back(good_r[i]);
      next.push_back({chords[i].a,point,chords[i].anchor,chords[i].owner,chords[i].edge});next.push_back({point,chords[i].b,chords[i].anchor,chords[i].owner,chords[i].edge});
     }
     if(!copies.empty()){
      AD_REQUIRE(grow_rays(owner.size(),root_first));AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,copies.size()));AD_REQUIRE(cudaMemcpyAsync(c->aim_index,copies.data(),copies.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
      adaptive_gather_kernel<<<(unsigned)((copies.size()/2+127)/128),128,0,c->stream>>>(c->r,1,c->aim_index,(int)copies.size()/2,c->r+11*root_first);AD_REQUIRE(cudaGetLastError());
     }
     chords.swap(next);
    }
   }
  }
  if(rim_count>0&&rim_radius>0){
   // Exact circular segments between the rim polygon and the launch disk, added to the
   // triangle whose edge lies on that rim chord (as studio.beam.BeamMesh.segment_fraction).
   double chord=rim_radius*(1-1e-9)*cos(3.141592653589793/rim_count),R=rim_radius;
   auto primitive=[&](double y){y=fmin(fmax(y,-R),R);return (y*sqrt(fmax(R*R-y*y,0.))+R*R*asin(y/R))/2-chord*y;};
   for(auto&t:kept){int v[3]={t.a,t.b,t.c};double extra=0;
    for(int j=0;j<3;j++){const double*pa=points.data()+3*(size_t)v[j],*pb=points.data()+3*(size_t)v[(j+1)%3];
     if(hypot(pa[0],pa[1])<chord*(1-1e-12)||hypot(pb[0],pb[1])<chord*(1-1e-12))continue;
     double mx=(pa[0]+pb[0])/2,my=(pa[1]+pb[1])/2,angle=atan2(my,mx);if(angle<0)angle+=2*3.141592653589793;
     double index=floor(angle/(2*3.141592653589793/rim_count)),centre=(index+.5)*2*3.141592653589793/rim_count,nx=cos(centre),ny=sin(centre);
     if(fabs(pa[0]*nx+pa[1]*ny-chord)>1e-9*R||fabs(pb[0]*nx+pb[1]*ny-chord)>1e-9*R)continue;
     extra+=fabs(primitive(-pb[0]*ny+pb[1]*nx)-primitive(-pa[0]*ny+pa[1]*nx));}
    t.area+=extra/disk_area;}
  }
  // The summary reads each path's triangles as one contiguous range; clipped fans were
  // appended after every path's kept triangles, so restore the per-path grouping.
  std::stable_sort(kept.begin(),kept.end(),[](const AdaptiveTriangle&x,const AdaptiveTriangle&y){return x.owner<y.owner;});
  mesh.swap(kept);
 }
 AD_CANCEL();std::vector<int>indices,quadratic_mids,ranges(2*((size_t)path_count+1),0),ray_indices(owner.size());std::vector<double>flux;
 indices.reserve(mesh.size()*3);flux.reserve(mesh.size());
 for(int p:owner)ranges[p+1]++;
 for(int p=1;p<=path_count;p++)ranges[p]+=ranges[p-1];
 std::vector<int>cursor(ranges.begin(),ranges.begin()+path_count);
 for(size_t i=0;i<owner.size();i++)ray_indices[cursor[owner[i]]++]=(int)i;
 for(const auto&t:mesh){indices.push_back(t.a);indices.push_back(t.b);indices.push_back(t.c);
  if(rigorous){retained[t.a]=t.owner+1;retained[t.b]=t.owner+1;retained[t.c]=t.owner+1;}
  for(int j=0;j<6;j++)quadratic_mids.push_back(t.quadratic_parent[j]);flux.push_back(t.area);ranges[path_count+2+t.owner]++;}
 for(int p=1;p<=path_count;p++)ranges[path_count+1+p]+=ranges[path_count+p];
 AD_REQUIRE(c->reserve(c->triangles,c->triangle_capacity,indices.size()));AD_REQUIRE(c->reserve(c->d,c->dc,flux.size()));
 AD_REQUIRE(c->reserve(c->aim_index,c->aim_ic,ranges.size()));AD_REQUIRE(c->reserve(c->cal_valid,c->cal_vc,retained.size()));AD_REQUIRE(c->reserve(c->path,c->pc,ray_indices.size()));
 AD_REQUIRE(cudaMemcpyAsync(c->triangles,indices.data(),indices.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
 AD_REQUIRE(cudaMemcpyAsync(c->d,flux.data(),flux.size()*sizeof(double),cudaMemcpyHostToDevice,c->stream));
 if(rigorous&&!mesh.empty()){
  AD_REQUIRE(c->reserve(c->flare_tri,c->flare_tc,quadratic_mids.size()));AD_REQUIRE(cudaMemcpyAsync(c->flare_tri,quadratic_mids.data(),quadratic_mids.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
  adaptive_quadratic_flux_kernel<<<(unsigned)((mesh.size()+127)/128),128,0,c->stream>>>(c->r,c->triangles,c->flare_tri,c->d,(int)mesh.size());AD_REQUIRE(cudaGetLastError());
 }
 adaptive_phases[1]+=adaptive_phase_lap(phase_clock);
 AD_REQUIRE(cudaMemcpyAsync(c->aim_index,ranges.data(),ranges.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
 AD_REQUIRE(cudaMemcpyAsync(c->path,ray_indices.data(),ray_indices.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
 AD_REQUIRE(cudaMemcpyAsync(c->cal_valid,retained.data(),retained.size()*sizeof(int),cudaMemcpyHostToDevice,c->stream));
 AD_REQUIRE(c->reserve(c->transport,c->transport_capacity,(size_t)path_count*29));
 adaptive_summary_kernel<<<path_count,FLARE_SUMMARY_THREADS,0,c->stream>>>(c->r,c->cal_valid,c->path,c->aim_index,c->triangles,c->d,path_count,sw,sh,c->transport,production);
 AD_REQUIRE(cudaGetLastError());std::vector<double>summary((size_t)path_count*29);
 AD_REQUIRE(c->download(summary.data(),c->transport,(size_t)path_count*29*sizeof(double)));
 for(int p=0;p<path_count;p++){double*row=out+(size_t)p*stride;std::copy(summary.begin()+(size_t)p*29,summary.begin()+(size_t)(p+1)*29,row);
  row[26]=traced[p];row[27]=splits[p];if(stride>=32){row[29]=unknown_area[p];row[30]=clipped[p];row[31]=bisected[p];}
  if(stride>=40){for(int k=32;k<40;k++)row[k]=0;row[32]=cap[p];row[33]=witness_unresolved[p];
   row[24]=root_uncertainty[p]; // extension v2: local boundary-root uncertainty measure
   for(int w=0;w<witness_count;w++)row[34]+=witness_leaf[(size_t)p*witness_count+w]<0;row[35]=witness_count;
   row[36]=level_cap[p];row[37]=bracket_cap[p];row[38]=curve_cap[p];row[39]=cap_reasons[p];}
  if(row[28])return cudaErrorInvalidValue;}
 if(stride>=44){
  AD_REQUIRE(c->reserve(c->transport,c->transport_capacity,(size_t)path_count*4));
  adaptive_extent_kernel<<<path_count,128,0,c->stream>>>(c->r,c->path,c->aim_index,c->transport);AD_REQUIRE(cudaGetLastError());
  std::vector<double>extent((size_t)path_count*4);AD_REQUIRE(c->download(extent.data(),c->transport,extent.size()*sizeof(double)));
  for(int p=0;p<path_count;p++)for(int k=0;k<4;k++)out[(size_t)p*stride+40+k]=extent[4*p+k];
 }
 if(integral_only){AD_REQUIRE(cudaStreamSynchronize(c->stream));adaptive_phases[2]+=adaptive_phase_lap(phase_clock);adaptive_phases[5]+=1;return cudaSuccess;}
 adaptive_phases[2]+=adaptive_phase_lap(phase_clock);
 AD_CANCEL();if(!c->trace_event)AD_REQUIRE(cudaEventCreate(&c->trace_event));if(!c->raster_event)AD_REQUIRE(cudaEventCreate(&c->raster_event));
 AD_REQUIRE(cudaEventRecord(c->trace_event,c->stream));
 if(reset){AD_REQUIRE(cudaMemsetAsync(c->precise.data,0,(size_t)width*height*3*sizeof(double),c->stream));
  c->frame_width=width;c->frame_height=height;c->precise.active=true;}
 if(rigorous&&texture){
  // Textured radiance: launch coordinates of every point and the texel table on the device.
  struct Buffer{double*p=nullptr;~Buffer(){if(p)cudaFree(p);}}device_launch;
  if(cudaMalloc(&device_launch.p,points.size()*sizeof(double))!=cudaSuccess)return cudaErrorMemoryAllocation;
  AD_REQUIRE(cudaMemcpyAsync(device_launch.p,points.data(),points.size()*sizeof(double),cudaMemcpyHostToDevice,c->stream));
  size_t texels=(size_t)texture->w*texture->h*3,prefix=(size_t)texture->h*(texture->w+1)*6;
  if(c->texture_w!=texture->w||c->texture_h!=texture->h||c->texture_data.size()!=texels||memcmp(c->texture_data.data(),texture->rgb,texels*sizeof(double))){
   c->texture_w=0;c->texture_h=0;c->texture_data.clear();
   AD_REQUIRE(c->reserve(c->texture_rgb,c->texture_rgb_capacity,texels));AD_REQUIRE(c->reserve(c->texture_prefix,c->texture_prefix_capacity,prefix));
   std::vector<double>table(prefix);launch_texture_prefix(texture->rgb,texture->w,texture->h,table.data());
   AD_REQUIRE(cudaMemcpyAsync(c->texture_rgb,texture->rgb,texels*sizeof(double),cudaMemcpyHostToDevice,c->stream));
   AD_REQUIRE(cudaMemcpyAsync(c->texture_prefix,table.data(),prefix*sizeof(double),cudaMemcpyHostToDevice,c->stream));
   AD_REQUIRE(cudaStreamSynchronize(c->stream));
   c->texture_data.assign(texture->rgb,texture->rgb+texels);c->texture_w=texture->w;c->texture_h=texture->h;}
  LaunchTexture tex=*texture;tex.rgb=c->texture_rgb;tex.prefix=c->texture_prefix;
  if(!mesh.empty()){
   footprint_texture_kernel<true><<<(unsigned)((mesh.size()+127)/128),128,0,c->stream>>>(c->r,device_launch.p,c->triangles,c->d,(int)mesh.size(),
    c->precise.data,width,height,sw,sh,color[0],color[1],color[2],tex);AD_REQUIRE(cudaGetLastError());
   footprint_texture_kernel<false><<<(unsigned)mesh.size(),64,0,c->stream>>>(c->r,device_launch.p,c->triangles,c->d,(int)mesh.size(),
    c->precise.data,width,height,sw,sh,color[0],color[1],color[2],tex);}
  AD_REQUIRE(cudaGetLastError());AD_REQUIRE(cudaStreamSynchronize(c->stream));
 }
 else AD_REQUIRE(c->raster_precise(c->r,(int)owner.size(),c->triangles,c->d,(int)mesh.size(),width,height,sw,sh,color,map_stride==35?device_maps.p:nullptr));
 AD_REQUIRE(cudaGetLastError());AD_REQUIRE(cudaEventRecord(c->raster_event,c->stream));AD_REQUIRE(cudaStreamSynchronize(c->stream));
 if(cudaEventElapsedTime(&c->last_trace_ms,c->begin_event,c->trace_event)!=cudaSuccess)c->last_trace_ms=0;
 if(cudaEventElapsedTime(&c->last_raster_ms,c->trace_event,c->raster_event)!=cudaSuccess)c->last_raster_ms=0;
adaptive_phases[3]+=adaptive_phase_lap(phase_clock);
 c->last_download_ms=0;return cudaSuccess;
 #undef AD_REQUIRE
 #undef AD_CANCEL
}
