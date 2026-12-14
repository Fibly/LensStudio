#pragma once
// FP64 complex amplitudes shared by the CPU and CUDA transport kernels.
struct CX {
 double r,i;
 HD CX operator+(CX b)const{return {r+b.r,i+b.i};}
 HD CX operator-(CX b)const{return {r-b.r,i-b.i};}
 HD CX operator*(CX b)const{return {r*b.r-i*b.i,r*b.i+i*b.r};}
 HD CX operator*(double x)const{return {r*x,i*x};}
 HD CX operator/(CX b)const{double q=b.r*b.r+b.i*b.i;return {(r*b.r+i*b.i)/q,(i*b.r-r*b.i)/q};}
};
HD inline CX conjugate(CX a){return {a.r,-a.i};}
HD inline double power(CX a){return a.r*a.r+a.i*a.i;}
HD inline CX complex_root(CX a){
 double h=hypot(a.r,a.i);if(h==0)return {0,0};
 // Compute the small component by division, avoiding cancellation for a
 // weakly absorbing layer near normal incidence.
 if(a.r>=0){double r=sqrt((h+a.r)*.5);return {r,a.i/(2*r)};}
 double i=copysign(sqrt((h-a.r)*.5),a.i);return {fabs(a.i)/(2*fabs(i)),i};
}
HD inline V cross(V a,V b){return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
HD inline void transverse(V d,V*b){d=unit(d);V x=V{1,0,0}-d*d.x;if(dot(x,x)<1e-16)x=V{0,1,0}-d*d.y;b[0]=unit(x);b[1]=cross(d,b[0]);}
HD inline void matrix_multiply(const CX*a,const CX*b,CX*out){CX v[4];for(int i=0;i<2;i++)for(int j=0;j<2;j++)v[2*i+j]=a[2*i]*b[j]+a[2*i+1]*b[2+j];for(int k=0;k<4;k++)out[k]=v[k];}
HD inline CX film_cosine(CX n,double invariant){CX ratio=CX{invariant,0}/n;CX c=complex_root(CX{1,0}-ratio*ratio),q=n*c;if(q.i<0||(fabs(q.i)<1e-14&&q.r<0))c=c*(-1);return c;}
HD inline int film_amplitude(double n1,double n2,const double*layers,int count,bool reverse,double wavelength,double cosine,bool pol,bool reflected,CX&amplitude){
 cosine=fmax(1e-14,fmin(1.,cosine));double invariant=n1*sqrt(fmax(0.,1-cosine*cosine));CX a={n1,0},ca=film_cosine(a,invariant),M[4]={{1,0},{0,0},{0,0},{1,0}};
 for(int k=0;k<=count;k++){
  const double*layer=k<count?layers+3*(reverse?count-1-k:k):nullptr;CX b=layer?CX{layer[0],layer[1]}:CX{n2,0},cb=film_cosine(b,invariant);
  CX denominator=pol?b*ca+a*cb:a*ca+b*cb,r=pol?(b*ca-a*cb)/denominator:(a*ca-b*cb)/denominator,t=(a*ca*2)/denominator;
  CX I[4]={CX{1,0}/t,r/t,r/t,CX{1,0}/t};matrix_multiply(M,I,M);
  if(layer){CX phase=b*cb*(6.2831853071795864769*layer[2]/wavelength);if(fabs(phase.i)>35)return 1;
   CX left={exp(phase.i)*cos(phase.r),-exp(phase.i)*sin(phase.r)},right={exp(-phase.i)*cos(phase.r),exp(-phase.i)*sin(phase.r)};
   M[0]=M[0]*left;M[2]=M[2]*left;M[1]=M[1]*right;M[3]=M[3]*right;
  }a=b;ca=cb;
 }
 CX r=M[2]/M[0],t=CX{1,0}/M[0];double flux=fmax(0.,(a*ca).r/(n1*cosine)),R=power(r),T=power(t)*flux;
 if(!isfinite(R)||!isfinite(T)||1-R-T < -1e-8)return 2;amplitude=reflected?r:t*sqrt(flux);return 0;
}
// Both polarizations (s, then p) of film_amplitude in one pass: the film
// cosines and phase factors do not depend on polarization and are computed once;
// each polarization's own arithmetic is unchanged. status[pol] is what
// film_amplitude returns for it.
HD inline void film_amplitudes(double n1,double n2,const double*layers,int count,bool reverse,double wavelength,double cosine,bool reflected,CX*amplitude,int*status){
 amplitude[0]=amplitude[1]=CX{0,0};
 cosine=fmax(1e-14,fmin(1.,cosine));double invariant=n1*sqrt(fmax(0.,1-cosine*cosine));CX a={n1,0},ca=film_cosine(a,invariant),M[2][4]={{{1,0},{0,0},{0,0},{1,0}},{{1,0},{0,0},{0,0},{1,0}}};
 for(int k=0;k<=count;k++){
  const double*layer=k<count?layers+3*(reverse?count-1-k:k):nullptr;CX b=layer?CX{layer[0],layer[1]}:CX{n2,0},cb=film_cosine(b,invariant);
  for(int pol=0;pol<2;pol++){
   CX denominator=pol?b*ca+a*cb:a*ca+b*cb,r=pol?(b*ca-a*cb)/denominator:(a*ca-b*cb)/denominator,t=(a*ca*2)/denominator;
   CX I[4]={CX{1,0}/t,r/t,r/t,CX{1,0}/t};matrix_multiply(M[pol],I,M[pol]);
  }
  if(layer){CX phase=b*cb*(6.2831853071795864769*layer[2]/wavelength);if(fabs(phase.i)>35){status[0]=status[1]=1;return;}
   CX left={exp(phase.i)*cos(phase.r),-exp(phase.i)*sin(phase.r)},right={exp(-phase.i)*cos(phase.r),exp(-phase.i)*sin(phase.r)};
   for(int pol=0;pol<2;pol++){M[pol][0]=M[pol][0]*left;M[pol][2]=M[pol][2]*left;M[pol][1]=M[pol][1]*right;M[pol][3]=M[pol][3]*right;}
  }a=b;ca=cb;
 }
 for(int pol=0;pol<2;pol++){
  CX r=M[pol][2]/M[pol][0],t=CX{1,0}/M[pol][0];double flux=fmax(0.,(a*ca).r/(n1*cosine)),R=power(r),T=power(t)*flux;
  if(!isfinite(R)||!isfinite(T)||1-R-T < -1e-8){status[pol]=2;continue;}status[pol]=0;amplitude[pol]=reflected?r:t*sqrt(flux);
 }
}
// metadata: layer offset/count, alpha before/after [1/mm], override R, stop.
// events: the reference tracer's 14-column event layout. Jones output is four
// row-major complex doubles stored as eight doubles, without precision loss.
HD inline int physical_transport(double*ray,const double*events,int count,const double*meta,const double*layers,int flags,const double*source,double wavelength,bool reverse,double*jones,double*stokes){
 for(int k=0;k<8;k++)jones[k]=0;for(int k=0;k<4;k++)stokes[k]=0;if(!ray[8])return 0;
 bool polarized=flags&3,absorb=flags&4;CX J[4]={{1,0},{0,0},{0,0},{1,0}};V B[2];
 transverse(count?V{events[2],events[3],events[4]}:V{ray[3],ray[4],ray[5]},B);int direction=reverse?-1:1;double attenuation=1,optical=0,last_alpha=0,exit_index=1;
 for(int k=0;k<count;k++){
  const double*e=events+14*k,*m=meta+6*(int)e[0];V incoming={e[2],e[3],e[4]},normal={e[5],e[6],e[7]},outgoing={e[8],e[9],e[10]};bool reflection=e[13]!=0;
  double alpha=direction==1?m[2]:m[3];optical+=fmax(0.,e[1])*e[11];if(absorb)attenuation*=exp(-alpha*fmax(0.,e[1]));
  if(polarized&&!m[5]){
   V axis=cross(incoming,normal);axis=dot(axis,axis)<1e-18?B[0]:unit(axis);V second=cross(axis,incoming);CX U[4]={{dot(axis,B[0]),0},{dot(axis,B[1]),0},{dot(second,B[0]),0},{dot(second,B[1]),0}};matrix_multiply(U,J,J);
   CX coefficients[2];int statuses[2],n=(flags&1)?(int)m[1]:0;film_amplitudes(e[11],e[12],layers+3*(int)m[0],n,direction==-1,wavelength,fabs(dot(incoming,normal)),reflection,coefficients,statuses);
   for(int pol=0;pol<2;pol++){
    int status=statuses[pol];if(status)return status;CX coefficient=coefficients[pol];
    if(m[4]>=0&&!n){double magnitude=sqrt(power(coefficient)),scale=sqrt(reflection?m[4]:1-m[4]);coefficient=magnitude?coefficient*(scale/magnitude):CX{scale,0};}
    J[pol*2]=J[pol*2]*coefficient;J[pol*2+1]=J[pol*2+1]*coefficient;
   }B[0]=axis;B[1]=cross(axis,outgoing);
  }
  if(reflection){direction=-direction;last_alpha=alpha;}else last_alpha=direction==1?m[3]:m[2];exit_index=reflection?e[11]:e[12];
 }
 if(absorb&&count)attenuation*=exp(-last_alpha*fmax(0.,(ray[6]-optical)/exit_index));
 if(polarized){
  V end[2];transverse({ray[3],ray[4],ray[5]},end);CX U[4]={{dot(end[0],B[0]),0},{dot(end[0],B[1]),0},{dot(end[1],B[0]),0},{dot(end[1],B[1]),0}};matrix_multiply(U,J,J);for(int k=0;k<4;k++)J[k]=J[k]*sqrt(attenuation);
  // Raw transport contracts the launch-side source coherency with J. Flag 8 (camera
  // endpoint source, reverse traces only): J runs from the sensor to the object side,
  // and the source sits at that far end; the forward Jones matrix of the same path,
  // in the forward bases (B0,-B1), is Z J^T Z with Z=diag(1,-1), and the source is
  // contracted with it. The jones output is J in both modes.
  CX F[4]={J[0],J[1],J[2],J[3]};if(reverse&&(flags&8)){F[1]=J[2]*-1.;F[2]=J[1]*-1.;}
  CX S[4]={{source[0]*.5+source[1]*.5,0},{source[2]*.5,-source[3]*.5},{source[2]*.5,source[3]*.5},{source[0]*.5-source[1]*.5,0}},C[4],adjoint[4]={conjugate(F[0]),conjugate(F[2]),conjugate(F[1]),conjugate(F[3])};matrix_multiply(F,S,C);matrix_multiply(C,adjoint,C);
  stokes[0]=C[0].r+C[3].r;stokes[1]=C[0].r-C[3].r;stokes[2]=2*C[1].r;stokes[3]=-2*C[1].i;ray[7]=stokes[0];
 }else{ray[7]*=attenuation;J[0]=J[3]={sqrt(ray[7]),0};stokes[0]=ray[7];}
 for(int k=0;k<4;k++){jones[2*k]=J[k].r;jones[2*k+1]=J[k].i;if(!isfinite(J[k].r)||!isfinite(J[k].i))return 3;}return 0;
}
