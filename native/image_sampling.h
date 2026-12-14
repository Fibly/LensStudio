#pragma once
#include <cfloat>
HD inline unsigned sample_hash(unsigned x){x^=x>>16;x*=0x7feb352d;x^=x>>15;x*=0x846ca68b;x^=x>>16;return x;}
struct ImageSample {V origin,direction;double weight;};
// For an unspecified rear aperture, sample the entire sensor-facing hemisphere.
// Map the uniform unit disk q to the rear vertex plane at scale*q/sqrt(1-|q|^2).
// Its area Jacobian is scale^2/(1-|q|^2)^2. Scaling delta by sqrt(1-|q|^2)
// cancels that denominator in cos(theta) dOmega = rise^2 dA / |delta|^4.
HD inline ImageSample hemisphere_sample(V origin,V vertex,double scale,double u,double v){
 double w=sqrt(fmax(0.,1-u*u-v*v));
 V delta=(vertex-origin)*w+V{scale*u,scale*v,0};
 double r2=dot(delta,delta),factor=scale*(origin.z-vertex.z)/r2;
 return {origin,delta*(1/sqrt(r2)),3.141592653589793*factor*factor};
}
// A pixel's cone toward the pupil is the same for every sample, so a render may
// compute it once per pixel (PIXEL_CONE_VALUES doubles) and draw samples from it.
struct PixelCone {V o,axis,ex;double cmin;};
constexpr int PIXEL_CONE_VALUES=9;
HD inline PixelCone pixel_cone(int index,int width,int height,double sw,double sh,double plane,V center,double radius){
 V o={(.5-(index%width+.5)/width)*sw,((index/width+.5)/height-.5)*sh,plane},delta=center-o;double length=sqrt(dot(delta,delta));
 V axis=length>0?delta*(1/length):V{0,0,-1};double rounding=64*DBL_EPSILON*(length+sqrt(dot(center,center))+sqrt(dot(o,o))),enclosing=nextafter(radius+rounding,INFINITY),cmin=0;
 if(isfinite(enclosing)&&length>enclosing&&enclosing>0)cmin=nextafter(sqrt(fmax(0.,1-(enclosing/length)*(enclosing/length))),0.);else axis={0,0,-1};
 // Image cones point toward -Z: a fixed Y helper avoids a circular frame
 // discontinuity. Keep the exact Y-pole fallback for standalone sample probes.
 V helper=axis.x==0&&axis.z==0?V{0,0,1}:V{0,1,0};V ex=unit({axis.y*helper.z-axis.z*helper.y,axis.z*helper.x-axis.x*helper.z,axis.x*helper.y-axis.y*helper.x});
 return {o,axis,ex,cmin};
}
// Values are stored by component (value k of pixel i at k*pixels+i).
HD inline void store_cone(const PixelCone&c,double*cones,size_t pixels,int index){
 const double values[PIXEL_CONE_VALUES]={c.o.x,c.o.y,c.axis.x,c.axis.y,c.axis.z,c.ex.x,c.ex.y,c.ex.z,c.cmin};
 for(int k=0;k<PIXEL_CONE_VALUES;k++)cones[k*pixels+index]=values[k];
}
HD inline PixelCone load_cone(const double*cones,size_t pixels,int index,double plane){
 const double*c=cones+index;
 return {{c[0],c[pixels],plane},{c[2*pixels],c[3*pixels],c[4*pixels]},{c[5*pixels],c[6*pixels],c[7*pixels]},c[8*pixels]};
}
HD inline double sample_cell_coordinate(int cell,int bins,double fraction){
 double low=(double)cell/bins,high=(double)(cell+1)/bins;
 // Clamp after the offset/division too: a fraction below one can still round
 // onto the following cell, whose proposal density may be different.
 return fmax(low,fmin(nextafter(high,low),(cell+fmax(0.,fmin(1.,fraction)))/bins));
}
HD inline ImageSample cone_sample(const PixelCone&cone,int index,double sw,double sh,unsigned sample,const double*proposal,int bins,int radial,int fields=1){
 V o=cone.o,axis=cone.axis,ex=cone.ex;double cmin=cone.cmin;
 V ey={axis.y*ex.z-axis.z*ex.y,axis.z*ex.x-axis.x*ex.z,axis.x*ex.y-axis.y*ex.x};
 // Per-pixel Cranley-Patterson scramble of the two-dimensional R2 sequence.
 unsigned h=sample_hash((unsigned)index);double u=fmod(((h&65535)+.5)/65536.+sample*.7548776662466927,1.),v=fmod(((h>>16)+.5)/65536.+sample*.5698402909980532,1.),density=1.;
 if(bins>0){if(fields==117){int fx=max(0,min(12,(int)floor((.5-o.x/sw)*12+.5))),fy=max(0,min(8,(int)floor((o.y/sh+.5)*8+.5)));proposal+=(fy*13+fx)*(size_t)bins*2;}int lo=0,hi=bins;while(lo<hi){int mid=(lo+hi)/2;if(u<proposal[mid])hi=mid;else lo=mid+1;}int bin=lo<bins?lo:bins-1,angular=bins/radial;
  double mass=proposal[bins+bin],low=bin?proposal[bin-1]:0.;u=sample_cell_coordinate(bin/angular,radial,(u-low)/mass);v=sample_cell_coordinate(bin%angular,angular,v);density=mass*bins;
 }
 double cosine=1-u*(1-cmin),sine=sqrt(fmax(0.,1-cosine*cosine)),phi=6.2831853071795864769*v;
 double sp,cp;
 #ifdef __CUDA_ARCH__
 sincos(phi,&sp,&cp);
 #else
 sp=sin(phi);cp=cos(phi);
 #endif
 V d=axis*cosine+(ex*cp+ey*sp)*sine;double omega=6.2831853071795864769*(1-cmin);
 return {o,d,fmax(0.,-d.z)*omega/density};
}
HD inline ImageSample image_sample(int index,int width,int height,double sw,double sh,double plane,V center,double radius,unsigned sample,const double*proposal,int bins,int radial,int fields=1){
 return cone_sample(pixel_cone(index,width,height,sw,sh,plane,center,radius),index,sw,sh,sample,proposal,bins,radial,fields);
}
