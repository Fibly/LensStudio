#pragma once
#include <cfloat>
HD inline unsigned sample_hash(unsigned x){x^=x>>16;x*=0x7feb352d;x^=x>>15;x*=0x846ca68b;x^=x>>16;return x;}
struct ImageSample {V origin,direction;double weight;};
HD inline double sample_cell_coordinate(double value,int cell,int cells){
 double lower=(double)cell/cells,upper=(cell+1.)/cells;
 value=fmax(lower,value);
 // Ordinary points need no endpoint operation. Power-of-two grids also have
 // exact cell boundaries; only general grids need scaled-coordinate guards.
 if(value>=upper)value=nextafter(upper,0.);
 if(cells&(cells-1)){
  if(floor(value*cells)>cell)value=nextafter(value,0.);
  if(floor(value*cells)<cell)value=nextafter(value,1.);
 }
 return value;
}
HD inline double conditional_coordinates(double&u,double&v,const double*proposal,int bins,int radial){
 int angular=bins/radial,lo=0,hi=radial;
 while(lo<hi){int mid=(lo+hi)/2;if(u<proposal[(mid+1)*angular-1])hi=mid;else lo=mid+1;}
 int row=min(lo,radial-1),first=row*angular;
 double lower=first?proposal[first-1]:0.,row_mass=proposal[first+angular-1]-lower;
 double target=lower+v*row_mass;lo=first;hi=first+angular;
 while(lo<hi){int mid=(lo+hi)/2;if(target<proposal[mid])hi=mid;else lo=mid+1;}
 int bin=min(lo,first+angular-1);double mass=proposal[bins+bin],low=bin?proposal[bin-1]:0.;
 u=sample_cell_coordinate((row+(u-lower)/row_mass)/radial,row,radial);
 v=sample_cell_coordinate((bin-first+(target-low)/mass)/angular,bin-first,angular);
 return mass*bins;
}
// A pixel's cone toward the pupil is the same for every sample, so a render may
// compute it once per pixel (PIXEL_CONE_VALUES doubles) and draw samples from it.
struct PixelCone {V o,axis,ex;double cmin;};
constexpr int PIXEL_CONE_VALUES=9;
HD inline PixelCone pixel_cone(int index,int width,int height,double sw,double sh,double plane,V center,double radius){
 V o={(.5-(index%width+.5)/width)*sw,((index/width+.5)/height-.5)*sh,plane},delta=center-o;double length=sqrt(dot(delta,delta));
 V axis=length>0?delta*(1/length):V{0,0,-1};double rounding=64*DBL_EPSILON*(length+sqrt(dot(center,center))+sqrt(dot(o,o))),enclosing=nextafter(radius+rounding,INFINITY),cmin=0;
 if(isfinite(enclosing)&&length>enclosing&&enclosing>0)cmin=nextafter(sqrt(fmax(0.,1-(enclosing/length)*(enclosing/length))),0.);else axis={0,0,-1};
 V helper=fabs(axis.z)>.9?V{0,1,0}:V{0,0,1};V ex=unit({axis.y*helper.z-axis.z*helper.y,axis.z*helper.x-axis.x*helper.z,axis.x*helper.y-axis.y*helper.x});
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
HD inline ImageSample cone_sample(const PixelCone&cone,int index,double sw,double sh,unsigned sample,const double*proposal,int bins,int radial,int fields=1){
 V o=cone.o,axis=cone.axis,ex=cone.ex;double cmin=cone.cmin;
 V ey={axis.y*ex.z-axis.z*ex.y,axis.z*ex.x-axis.x*ex.z,axis.x*ex.y-axis.y*ex.x};
 // Per-pixel Cranley-Patterson scramble of the two-dimensional R2 sequence.
 unsigned h=sample_hash((unsigned)index);double u=fmod(((h&65535)+.5)/65536.+sample*.7548776662466927,1.),v=fmod(((h>>16)+.5)/65536.+sample*.5698402909980532,1.),density=1.;
 if(bins>0){if(fields==117){int fx=max(0,min(12,(int)floor((.5-o.x/sw)*12+.5))),fy=max(0,min(8,(int)floor((o.y/sh+.5)*8+.5)));proposal+=(fy*13+fx)*(size_t)bins*2;}
  // Preserve the first 96 total samples, including all early progressive frames.
  // Proposal pilots use their own explicit uniform coordinates and stay unchanged.
  if(sample>=96){density=conditional_coordinates(u,v,proposal,bins,radial);}else{
  int lo=0,hi=bins;while(lo<hi){int mid=(lo+hi)/2;if(u<proposal[mid])hi=mid;else lo=mid+1;}int bin=lo<bins?lo:bins-1,angular=bins/radial;
  double mass=proposal[bins+bin],low=bin?proposal[bin-1]:0.;u=(bin/angular+(u-low)/mass)/radial;v=(bin%angular+v)/angular;density=mass*bins;
  }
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
