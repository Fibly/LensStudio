#pragma once
#include <cmath>
#ifdef __CUDACC__
#include <math_constants.h>
#include <limits>
// Avoid MSVC's overflowing double-to-float INFINITY expression in CUDA code.
// Host and device compilation must each use their own exact infinity constant.
#undef INFINITY
#ifdef __CUDA_ARCH__
#define INFINITY CUDART_INF
#else
#define INFINITY std::numeric_limits<double>::infinity()
#endif
#endif
#include "optical_layout.generated.h"
#ifdef __CUDACC__
#define HD __host__ __device__
#else
#define HD
#endif
struct V { double x,y,z; HD V operator+(V b)const{return {x+b.x,y+b.y,z+b.z};} HD V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};} HD V operator*(double t)const{return {x*t,y*t,z*t};} };
HD inline double dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
HD inline V unit(V a){return a*(1./sqrt(dot(a,a)));}
// z, radius, semi-aperture, conic, A4..A10, type, angle radians, n_before, n_after, reflectance (-1=Fresnel)
HD inline double sag(const double*s,double x,double y){
 if(s[8]==1 || s[8]==4)return 0.;
 double q;if(s[8]==3){double u=x*cos(s[9])+y*sin(s[9]);q=u*u;}else q=x*x+y*y;
 double c=s[1]==0?0:1./s[1], disc=1-(1+s[3])*c*c*q;
 if(disc<0)return NAN;
 double z=c*q/(1+sqrt(disc));
 if(s[8]==2){double power=q*q;for(int k=0;k<ASPHERE_TERMS;k++){z+=s[coefficient_slot(k)]*power;power*=q;}}
 return z;
}
HD inline V rotate(const double*s,V v){return {s[13]*v.x+s[14]*v.y+s[15]*v.z,s[16]*v.x+s[17]*v.y+s[18]*v.z,s[19]*v.x+s[20]*v.y+s[21]*v.z};}
HD inline V inverse_rotate(const double*s,V v){return {s[13]*v.x+s[16]*v.y+s[19]*v.z,s[14]*v.x+s[17]*v.y+s[20]*v.z,s[15]*v.x+s[18]*v.y+s[21]*v.z};}
HD inline V vertex(const double*s){return {s[22],s[23],s[24]};}
HD inline bool sag_gradient(const double*s,double x,double y,double&gx,double&gy){
 if(s[8]==1||s[8]==4){gx=gy=0;return true;}
 double ca=0,sa=0,u=0,q;if(s[8]==3){ca=cos(s[9]);sa=sin(s[9]);u=x*ca+y*sa;q=u*u;}else q=x*x+y*y;double c=s[1]==0?0:1/s[1];
 double disc=1-(1+s[3])*c*c*q;if(disc<=0)return false;
 double derivative=c/(2*sqrt(disc));
 if(s[8]==2){double power=q;for(int k=0;k<ASPHERE_TERMS;k++){derivative+=(k+2)*s[coefficient_slot(k)]*power;power*=q;}}
 gx=2*derivative*(s[8]==3?u*ca:x);gy=2*derivative*(s[8]==3?u*sa:y);return isfinite(gx)&&isfinite(gy);
}
#include "intersections.h"
// 0 success, 1 clipped, 2 no intersection, 3 invalid sag domain,
// 4 backward intersection, 5 tangent/singular, 6 nonconvergence, 7 TIR, 8 invalid image, 9 path.
// Aligned is selected only for a whole prescription of unrotated spheres,
// stops and planes. Keep the general branch tests and tolerances identical.
template<bool Aligned=false>
HD inline int hit_status(const double*s,V world_o,V world_d,V& p,V& normal,double& distance,bool clip=true){
 // An aperture whose square underflows admits nothing; the tests below square it.
 if(clip&&!(s[2]*s[2]>=2.2250738585072014e-308))return 1;
 V o=world_o-vertex(s),d=world_d;double t=0,gx=0,gy=0;
 if constexpr(!Aligned){o=inverse_rotate(s,o);d=inverse_rotate(s,d);}
 if(s[8]==1||s[8]==4||(s[1]==0&&s[8]!=2)){if(fabs(d.z)<1e-14)return 5;t=-o.z/d.z;}
 else if(Aligned||(s[8]==0&&s[3]==0&&s[1]!=0)){
  V v=o-V{0,0,s[1]};double b=dot(v,d),c=dot(v,v)-s[1]*s[1],disc=b*b-c;
  if(disc<0){I vz=minus(point(o.z),point(s[1])),bi=plus(plus(times(point(v.x),point(d.x)),times(point(v.y),point(d.y))),times(vz,point(d.z)));
   I ci=minus(plus(plus(square(point(v.x)),square(point(v.y))),square(vz)),square(point(s[1])));return minus(square(bi),ci).hi<0?2:5;}
  double root=sqrt(disc),q=-b-copysign(root,b),t1=q,t2=fabs(q)>1e-30?c/q:-b;
  t=INFINITY;double candidates[2]={t1,t2};bool clipped=false,backward=false;
  for(int j=0;j<2;j++){double candidate=candidates[j];V h=o+d*candidate;
   // Same residual test as the sag, cheaper. A point beyond the centre plane
   // z=R is at least |z-R| from the vertex branch, so it is rejected. On the
   // vertex side, F=q+z(z-2R) is (z-z_vertex)(z-z_far) with |z-z_far|>=|z-R|,
   // so |F|/|z-R| bounds the distance to the vertex branch. With F's rounding
   // bound added, a point whose bound is clearly inside the tolerance is
   // accepted without a square root or division. Near the rim (R^2-q<1e-4 R^2)
   // the sag's own radicand rounds, so there, and for every point not
   // accepted, the sag decides as before.
   bool branch=false,decided=false;
   if(fabs(h.z-s[1])>1e-6){
    if(s[1]>0?h.z>=s[1]:h.z<=s[1])decided=true;
    else if(fabs(h.z)<1e6){double q=h.x*h.x+h.y*h.y,f=q+h.z*(h.z-2*s[1]),scale=q+fabs(h.z)*(fabs(h.z)+2*fabs(s[1]));
     if(s[1]*s[1]-q>1e-4*s[1]*s[1]&&fabs(f)+1e-15*scale<.25e-7*fabs(h.z-s[1]))decided=branch=true;}
   }
   if(!decided){
    double z;
    if constexpr(Aligned){
     double c=1./s[1],r2=h.x*h.x+h.y*h.y;
     z=c*r2/(1+sqrt(1-c*c*r2));
    }else z=sag(s,h.x,h.y);
    branch=isfinite(z)&&fabs(h.z-z)<1e-7;
   }
   if(branch){bool admitted=!clip||h.x*h.x+h.y*h.y<=s[2]*s[2]*(1+1e-12);
    if(candidate>=-1e-7){if(admitted)t=fmin(t,candidate);else clipped=true;}else if(admitted)backward=true;
   }
  }
  if(!isfinite(t))return clipped?1:backward?4:2;
 }else{
  bool polynomial=false;if(s[8]==2)for(int k=0;k<ASPHERE_TERMS;k++)polynomial|=s[coefficient_slot(k)]!=0;
  int status=polynomial?isolate_asphere(s,o,d,clip,t):analytic_conic(s,o,d,t,clip);
  if(status){double c=s[1]==0?0:1/s[1];if(status==2&&(1+s[3])*c*c*s[2]*s[2]>1+1e-12)return 3;return status;}
 }
 V h=o+d*t;if(t< -1e-7)return 4;
 if(s[8]==0&&s[3]==0&&s[1]!=0){
  // Sphere: the unit normal of {-gx,-gy,1} is (-cx,-cy,sqrt(1-c^2 q)) exactly.
  double c=1/s[1],disc=1-c*c*(h.x*h.x+h.y*h.y);if(disc<=0)return 3;
  V local={-c*h.x,-c*h.y,sqrt(disc)};if(!isfinite(local.x)||!isfinite(local.y))return 3;normal=Aligned?local:rotate(s,local);
 }else if constexpr(Aligned){
  normal={0,0,1};
 }else{
  if(!sag_gradient(s,h.x,h.y,gx,gy))return 3;
  normal=rotate(s,unit({-gx,-gy,1}));
 }
 p=world_o+world_d*t;distance=t;
 if(clip&&h.x*h.x+h.y*h.y>s[2]*s[2]*(1+1e-12))return 1;
 return 0;
}
HD inline bool hit(const double*s,V o,V d,V&p,V&n,double&t){return hit_status(s,o,d,p,n,t)==0;}
HD inline bool interact(V d,V n,double n1,double n2,bool reflect,V& out,double& reflectivity){
 if(dot(d,n)>0)n=n*(-1);double ci=-dot(d,n),eta=n1/n2,k=1-eta*eta*(1-ci*ci);
 if(k<0){reflectivity=1;out=d+n*(2*ci);return reflect;}
 double ct=sqrt(k),rs=(n1*ci-n2*ct)/(n1*ci+n2*ct),rp=(n1*ct-n2*ci)/(n1*ct+n2*ci);
 reflectivity=(rs*rs+rp*rp)*.5;out=reflect?d+n*(2*ci):unit(d*eta+n*(eta*ci-ct));return true;
}
HD inline bool barrel_blocked(const double*b,int count,V a,V endpoint){
 V delta=endpoint-a;
 for(int i=0;i<count;i++){
  const double*s=b+4*i;double lo=0,hi=1;
  if(fabs(delta.z)<1e-14){if(a.z<s[0]||a.z>s[1])continue;}
  else{double t0=(s[0]-a.z)/delta.z,t1=(s[1]-a.z)/delta.z;lo=fmax(0.,fmin(t0,t1));hi=fmin(1.,fmax(t0,t1));if(lo>hi)continue;}
  double aa=delta.x*delta.x+delta.y*delta.y,t=aa>0?fmax(lo,fmin(hi,-(a.x*delta.x+a.y*delta.y)/aa)):lo;
  V p=a+delta*lo,q=a+delta*hi,m=a+delta*t;
  double minimum=m.x*m.x+m.y*m.y,maximum=fmax(p.x*p.x+p.y*p.y,q.x*q.x+q.y*q.y);
  if(maximum>=s[2]*s[2] && minimum<=s[3]*s[3])return true;
 }return false;
}
HD inline void raytrace_path(const double*s,int count,V o,V d,double image,const int* path,int order,bool reverse,double*out,double*segments=nullptr,double*diagnostic=nullptr,bool clip=true,const double*barrel=nullptr,int barrel_count=0,double*events=nullptr,int*event_count=nullptr){
 if(segments){segments[0]=o.x;segments[1]=o.y;segments[2]=o.z;}
 double opl=0,weight=1,last_n=1;int status=0,failed=-1; int dir=reverse?-1:1,i=reverse?count-1:0,stage=0;bool valid=true;
 for(int step=0;step<count*(order+2)+4 && i>=0 && i<count;step++){
  const double* a=s+SURFACE_STRIDE*i;V p,n,next;double dist,r;
  status=hit_status(a,o,d,p,n,dist,clip);if(status){failed=i;valid=false;break;}
  if(barrel_count && barrel_blocked(barrel,barrel_count,o,p)){status=11;failed=i;valid=false;break;}
  if(segments){segments[3*(i+1)]=p.x;segments[3*(i+1)+1]=p.y;segments[3*(i+1)+2]=p.z;}
  double n1=dir==1?a[10]:a[11],n2=dir==1?a[11]:a[10];opl+=fmax(0.,dist)*n1;
  bool reflection=!reverse && stage<order && i==path[stage];
  next=d;
  if(a[8]!=4){if(!interact(d,n,n1,n2,reflection,next,r)){status=7;failed=i;valid=false;break;}if(a[12]>=0)r=a[12];weight*=reflection?r:1-r;}
  if(events && event_count){double*e=events+14*(*event_count)++;e[0]=i;e[1]=dist;e[2]=d.x;e[3]=d.y;e[4]=d.z;e[5]=n.x;e[6]=n.y;e[7]=n.z;e[8]=next.x;e[9]=next.y;e[10]=next.z;e[11]=n1;e[12]=n2;e[13]=reflection?1:0;}
  d=next;
  last_n=reflection?n1:n2;o=p;if(reflection){dir=-dir;stage++;}i+=dir;
 }
 if(stage!=order){valid=false;if(!status)status=9;}
 if(valid && isfinite(image)){double t=(image-o.z)/d.z;if(t<0 || !isfinite(t)){valid=false;status=8;}else if(barrel_count && barrel_blocked(barrel,barrel_count,o,o+d*t)){valid=false;status=11;}else{opl+=t*last_n;o=o+d*t;}}
 else if(valid && isnan(image) && barrel_count && fabs(d.z)>1e-14){double t=0;for(int k=0;k<barrel_count;k++)t=fmax(t,fmax((barrel[4*k]-o.z)/d.z,(barrel[4*k+1]-o.z)/d.z));if(barrel_blocked(barrel,barrel_count,o,o+d*t)){valid=false;status=11;}}
 if(segments && valid && isfinite(image)){segments[3*(count+1)]=o.x;segments[3*(count+1)+1]=o.y;segments[3*(count+1)+2]=o.z;}
 if(diagnostic){diagnostic[0]=status;diagnostic[1]=failed;}
 out[0]=o.x;out[1]=o.y;out[2]=o.z;out[3]=d.x;out[4]=d.y;out[5]=d.z;out[6]=opl;out[7]=weight;out[8]=valid?1:0;
}
// Propagation from a cached exit is specific to the observation plane. Never
// apply downstream clipping at cache creation or lose the outgoing medium.
HD inline void project_exit(const double*ray,double z,double index,double alpha,const double*barrel,int count,double*out){
 for(int k=0;k<9;k++)out[k]=ray[k];out[9]=out[10]=0;
 if(!ray[8])return;
 V o={ray[0],ray[1],ray[2]},d={ray[3],ray[4],ray[5]};double t=(z-o.z)/d.z;
 if(t<0||!isfinite(t)){out[8]=0;out[9]=8;return;}
 V end=o+d*t;
 if(count&&barrel_blocked(barrel,count,o,end)){out[8]=0;out[9]=11;return;}
 out[0]=end.x;out[1]=end.y;out[2]=end.z;out[6]+=t*index;out[7]*=exp(-alpha*t);
}
HD inline void raytrace(const double*s,int count,V o,V d,double image,int gi,int gj,bool reverse,double*out){
 int path[2]={gj,gi};raytrace_path(s,count,o,d,image,path,(!reverse && gi>=0 && gj>=0)?2:0,reverse,out);
}
#include "differential.h"
// Recheck the actual clear-cap path independently of the unclipped solver.
// Clipping may choose a later root and therefore a different refracting normal.
HD inline bool physical_stop_residual(const double*s,int count,int stop,V o,V d,bool reverse,V target,V&res){
 double ray[9];raytrace_path(reverse?s+stop*SURFACE_STRIDE:s,reverse?count-stop:stop+1,o,unit(d),NAN,nullptr,0,reverse,ray);
 if(!ray[8])return false;
 const double*a=s+stop*SURFACE_STRIDE;V local=inverse_rotate(a,V{ray[0],ray[1],ray[2]}-vertex(a));
 res={local.x-target.x,local.y-target.y,0};return true;
}
// Solve launch-plane coordinates for a specified point on the physical stop.
// The stop is included as its actual interface; clipping is assessed separately.
HD inline bool aim_residual(const double*s,int stop,V o,V source,bool infinite,V target,V&res,bool clip=false){
 double r[9];V d=unit(infinite?source:o-source);
 raytrace_path(s,stop+1,o,d,NAN,nullptr,0,false,r,nullptr,nullptr,clip);
 if(!r[8])return false;
 V local=inverse_rotate(s+SURFACE_STRIDE*stop,V{r[0],r[1],r[2]}-vertex(s+SURFACE_STRIDE*stop));
 res={local.x-target.x,local.y-target.y,0};return true;
}
HD inline void aim_ray(const double*s,int stop,double x,double y,V source,bool infinite,double launch,double*out){
 const double*a=s+SURFACE_STRIDE*stop;V target={x,y,0},world=vertex(a)+rotate(a,{x,y,sag(a,x,y)});
 V initial=infinite?source:world-source;V o=world+initial*((launch-world.z)/initial.z),res;int status=6;double error=INFINITY;
 for(int iteration=0;iteration<30;iteration++){
  double J[4];if(!forward_jacobian(s,stop,o,source,infinite,target,res,J)){status=10;break;}
  error=sqrt(dot(res,res));if(error<1e-8){status=0;break;}
  V step=damped_step(res,J,1e-8,10.);bool accepted=false;
  for(int k=0;k<20;k++){V candidate=o-step,next;if(aim_residual(s,stop,candidate,source,infinite,target,next)&&dot(next,next)<dot(res,res)){o=candidate;accepted=true;break;}step=step*.5;}
  if(!accepted)break;
 }
 V d=unit(infinite?source:o-source),physical;
 if(status==0&&physical_stop_residual(s,stop+1,stop,o,d,false,target,physical)&&dot(physical,physical)>=1e-16)status=10;
 out[0]=o.x;out[1]=o.y;out[2]=o.z;out[3]=d.x;out[4]=d.y;out[5]=d.z;
 out[6]=infinite?dot(o,d):sqrt(dot(o-source,o-source));out[7]=status;out[8]=error;
}

HD inline bool reverse_residual(const double*s,int count,int stop,V source,V direction,V target,V&res,int*failure=nullptr,bool clip=false){
 double ray[9],diagnostic[2];raytrace_path(s+stop*SURFACE_STRIDE,count-stop,source,unit(direction),NAN,nullptr,0,true,ray,nullptr,diagnostic,clip);
 if(!ray[8]){if(failure)*failure=(int)diagnostic[0];return false;}V local=inverse_rotate(s+stop*SURFACE_STRIDE,V{ray[0],ray[1],ray[2]}-vertex(s+stop*SURFACE_STRIDE));res={local.x-target.x,local.y-target.y,0};return true;
}
HD inline int reverse_aim_seed(const double*s,int count,int stop,V source,V target,V d,V&direction){
 V res;direction=unit(d);int failure=6;
 for(int iteration=0;iteration<30;iteration++){
  if(!reverse_residual(s,count,stop,source,d,target,res,&failure))return failure;
  if(dot(res,res)<1e-16){direction=unit(d);return 0;}
  double h=1e-6;V rx,ry;
  if(!reverse_residual(s,count,stop,source,d+V{h,0,0},target,rx,&failure)||!reverse_residual(s,count,stop,source,d+V{0,h,0},target,ry,&failure))return failure;
  double a=(rx.x-res.x)/h,b=(ry.x-res.x)/h,c=(rx.y-res.y)/h,e=(ry.y-res.y)/h,det=a*e-b*c;if(fabs(det)<1e-14)return 5;
  V step={(e*res.x-b*res.y)/det,(-c*res.x+a*res.y)/det,0};bool accepted=false;
  for(int k=0;k<20;k++){V next=d-step,r;if(reverse_residual(s,count,stop,source,next,target,r)&&dot(r,r)<dot(res,res)){d=next;accepted=true;break;}step=step*.5;}
  if(!accepted)return 6;
 }return 6;
}
HD inline int reverse_aim_initial(const double*s,int count,int stop,V source,double x,double y,V&direction){
 const double*a=s+stop*SURFACE_STRIDE;V target={x,y,0},world=vertex(a)+rotate(a,{x,y,sag(a,x,y)}),delta=world-source;
 if(fabs(delta.z)<1e-14||!isfinite(dot(delta,delta)))return 10;
 int status=reverse_aim_seed(s,count,stop,source,target,delta*(-1/delta.z),direction);
 if(status==0)return 0;
 // A direct stop guess can miss a curved rear surface despite a valid optical
 // path. Use its vertex as a second Newton seed without changing the target,
 // convergence tolerance, pupil sampling or physical aperture decisions.
 delta=vertex(s+(count-1)*SURFACE_STRIDE)-source;
 if(fabs(delta.z)>=1e-14&&isfinite(dot(delta,delta)))status=reverse_aim_seed(s,count,stop,source,target,delta*(-1/delta.z),direction);
 // Failure of a guessed direction is not proof of physical clipping or TIR.
 return status==0?0:10;
}
#ifdef __CUDACC__
#define AIM_COLD __noinline__
#elif defined(_MSC_VER)
#define AIM_COLD __declspec(noinline)
#else
#define AIM_COLD __attribute__((noinline))
#endif
HD AIM_COLD inline int reverse_aim_continuation(const double*s,int count,int stop,V source,double x,double y,V&direction){
 // Continue a known solution in stop-local target coordinates. A failed guess
 // never establishes physical blockage; only the subsequent clipped trace can.
 if(!isfinite(x)||!isfinite(y)||(x==0&&y==0))return 10;
 V previous;
 if(reverse_aim_initial(s,count,stop,source,0,0,previous)!=0)return 10;
 double fraction=0,step=1./64;
 for(int trial=0;trial<128 && fraction<1;trial++){
  double next=fmin(1.,fraction+step);V candidate;
  if(fabs(previous.z)<1e-14)return 10;
  V seed=previous*(-1/previous.z),target={x*next,y*next,0},res;
  int result=reverse_aim_seed(s,count,stop,source,target,seed,candidate);
  if(result==0 && reverse_residual(s,count,stop,source,candidate,target,res) && dot(res,res)<1e-16){
   previous=candidate;fraction=next;step=fmin(1./16,step*2);
  }else{step*=.5;if(step<1./4096)return 10;}
 }
 V residual;
 if(fraction==1 && reverse_residual(s,count,stop,source,previous,{x,y,0},residual) && dot(residual,residual)<1e-16){direction=previous;return 0;}
 return 10;
}
HD inline int reverse_aim_status(const double*s,int count,int stop,V source,double x,double y,V&direction){
 if(reverse_aim_initial(s,count,stop,source,x,y,direction)==0)return 0;
 return reverse_aim_continuation(s,count,stop,source,x,y,direction);
}
#undef AIM_COLD
HD inline bool reverse_aim(const double*s,int count,int stop,V source,double x,double y,V&direction){return reverse_aim_status(s,count,stop,source,x,y,direction)==0;}
