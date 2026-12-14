#pragma once
#include "optics.h"
#include "physical.h"
// Incremental physical state shares interface equations with the event-based
// scientific reference. No per-ray event tape is needed for realtime paths.
struct FlarePhysical {
 CX J[4];V B[2];int direction,error;double attenuation,optical,last_alpha,exit_index;bool reverse_launch;
 HD void initialize(V d,bool reverse=false){J[0]=J[3]={1,0};J[1]=J[2]={0,0};transverse(d,B);direction=reverse?-1:1;reverse_launch=reverse;error=0;attenuation=1;optical=0;last_alpha=0;exit_index=1;}
 HD void event(const double*e,const double*meta,const double*layers,int flags,double wavelength){
  if(error)return;const double*m=meta+6*(int)e[0];V incoming={e[2],e[3],e[4]},normal={e[5],e[6],e[7]},outgoing={e[8],e[9],e[10]};bool reflection=e[13]!=0;
  double alpha=direction==1?m[2]:m[3];optical+=fmax(0.,e[1])*e[11];if(flags&4)attenuation*=exp(-alpha*fmax(0.,e[1]));
  if((flags&3)&&!m[5]){
   V axis=cross(incoming,normal);axis=dot(axis,axis)<1e-18?B[0]:unit(axis);V second=cross(axis,incoming);
   CX U[4]={{dot(axis,B[0]),0},{dot(axis,B[1]),0},{dot(second,B[0]),0},{dot(second,B[1]),0}};matrix_multiply(U,J,J);
   CX coefficients[2];int statuses[2],n=(flags&1)?(int)m[1]:0;film_amplitudes(e[11],e[12],layers+3*(int)m[0],n,direction==-1,wavelength,fabs(dot(incoming,normal)),reflection,coefficients,statuses);
   for(int pol=0;pol<2;pol++){
    error=statuses[pol];if(error)return;CX coefficient=coefficients[pol];
    if(m[4]>=0&&!n){double magnitude=sqrt(power(coefficient)),scale=sqrt(reflection?m[4]:1-m[4]);coefficient=magnitude?coefficient*(scale/magnitude):CX{scale,0};}
    J[pol*2]=J[pol*2]*coefficient;J[pol*2+1]=J[pol*2+1]*coefficient;
   }B[0]=axis;B[1]=cross(axis,outgoing);
  }
  if(reflection){direction=-direction;last_alpha=alpha;}else last_alpha=direction==1?m[3]:m[2];exit_index=reflection?e[11]:e[12];
 }
 HD int finish(double*ray,const double*source,int flags){
  if(!ray[8])return 0;if(error)return error;
  double a=attenuation;if(flags&4)a*=exp(-last_alpha*fmax(0.,(ray[6]-optical)/exit_index));
  if(flags&3){
   V end[2];transverse({ray[3],ray[4],ray[5]},end);CX U[4]={{dot(end[0],B[0]),0},{dot(end[0],B[1]),0},{dot(end[1],B[0]),0},{dot(end[1],B[1]),0}},F[4];matrix_multiply(U,J,F);
   // Camera endpoint source (flag 8) on a stream launched in reverse: contract the
   // source with the forward matrix Z F^T Z, as physical_transport does. The launch
   // direction is recorded because ghost reflections flip the current direction.
   if(reverse_launch&&(flags&8)){CX t=F[1];F[1]=F[2]*-1.;F[2]=t*-1.;}
   CX S[4]={{source[0]*.5+source[1]*.5,0},{source[2]*.5,-source[3]*.5},{source[2]*.5,source[3]*.5},{source[0]*.5-source[1]*.5,0}},C[4],adjoint[4]={conjugate(F[0]),conjugate(F[2]),conjugate(F[1]),conjugate(F[3])};matrix_multiply(F,S,C);matrix_multiply(C,adjoint,C);ray[7]=(C[0].r+C[3].r)*a;
  }else ray[7]*=a;
  return isfinite(ray[7])&&ray[7]>=0?0:3;
 }
};
struct FlareGeometry {
 V o,d;double opl,weight,last_n;int status,failed;
 HD void initialize(V origin,V direction){o=origin;d=unit(direction);opl=0;weight=1;last_n=1;status=0;failed=-1;}
 template<bool Aligned=false>
 HD bool step(const double*s,int index,int dir,bool reflection,const double*barrel,int bcount,double*event){
  if(status)return false;const double*a=s+SURFACE_STRIDE*index;V p,n,next;double dist,r;
  status=hit_status<Aligned>(a,o,d,p,n,dist,true);if(status){failed=index;return false;}
  if(bcount&&barrel_blocked(barrel,bcount,o,p)){status=11;failed=index;return false;}
  double n1=dir==1?a[10]:a[11],n2=dir==1?a[11]:a[10];opl+=fmax(0.,dist)*n1;next=d;
  if(a[8]!=4){if(!interact(d,n,n1,n2,reflection,next,r)){status=7;failed=index;return false;}if(a[12]>=0)r=a[12];weight*=reflection?r:1-r;}
  if(event){event[0]=index;event[1]=dist;event[2]=d.x;event[3]=d.y;event[4]=d.z;event[5]=n.x;event[6]=n.y;event[7]=n.z;event[8]=next.x;event[9]=next.y;event[10]=next.z;event[11]=n1;event[12]=n2;event[13]=reflection?1:0;}
  last_n=reflection?n1:n2;o=p;d=next;return true;
 }
 HD void finish(double plane,const double*barrel,int bcount,double*out)const{
  FlareGeometry q=*this;
  if(!q.status&&isfinite(plane)){double t=(plane-q.o.z)/q.d.z;if(t<0||!isfinite(t))q.status=8;else if(bcount&&barrel_blocked(barrel,bcount,q.o,q.o+q.d*t))q.status=11;else{q.opl+=t*q.last_n;q.o=q.o+q.d*t;}}
  else if(!q.status&&isnan(plane)&&bcount&&fabs(q.d.z)>1e-14){double t=0;for(int k=0;k<bcount;k++)t=fmax(t,fmax((barrel[4*k]-q.o.z)/q.d.z,(barrel[4*k+1]-q.o.z)/q.d.z));if(barrel_blocked(barrel,bcount,q.o,q.o+q.d*t))q.status=11;}
  out[0]=q.o.x;out[1]=q.o.y;out[2]=q.o.z;out[3]=q.d.x;out[4]=q.d.y;out[5]=q.d.z;out[6]=q.opl;out[7]=q.weight;out[8]=q.status?0:1;out[9]=q.status;out[10]=q.failed;
 }
};
template<bool Weighted>struct FlareState;
template<>struct FlareState<false>{FlareGeometry geometry;};
template<>struct FlareState<true>{FlareGeometry geometry;FlarePhysical physical;};

template<bool Weighted,bool Aligned=false>HD inline void flare_stream(const double*s,int count,V origin,V direction,double plane,const int*path,const double*barrel,int bcount,const double*models,int layers,int flags,double wavelength,double*out,bool reverse=false){
 FlareState<Weighted>state;state.geometry.initialize(origin,direction);if constexpr(Weighted)state.physical.initialize(state.geometry.d,reverse);
 int i=reverse?count-1:0,dir=reverse?-1:1,stage=0,order=path?path[0]:0;double event[14];
 for(int step=0;step<count*(order+2)+4&&i>=0&&i<count;step++){
  bool reflection=!reverse&&stage<order&&i==path[stage+1];if(!state.geometry.template step<Aligned>(s,i,dir,reflection,barrel,bcount,Weighted?event:nullptr))break;
  if constexpr(Weighted)state.physical.event(event,models,models+count*6,flags,wavelength);
  if(reflection){dir=-dir;stage++;}i+=dir;
 }
 if(stage!=order&&!state.geometry.status)state.geometry.status=9;
 state.geometry.finish(plane,barrel,bcount,out);
 if constexpr(Weighted){int error=state.physical.finish(out,models+count*6+layers*3,flags);if(error){out[8]=0;out[9]=3;out[10]=-1000-error;}}
}
