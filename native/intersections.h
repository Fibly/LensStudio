// Shared host/device interval operations. Each arithmetic result is rounded
// outwards; an exhausted subdivision is uncertainty, never a physical miss.
#ifndef __CUDA_ARCH__
#include <cstdint>
#include <cstring>
#endif
struct I { double lo,hi; };
#ifdef __CUDA_ARCH__
// The adjacent double, as nextafter(x,-inf) and nextafter(x,+inf) return it,
// stepped on the integer bit pattern so the interval arithmetic does not load
// the FP64 pipe: NaN is returned unchanged, a zero of either sign steps to the
// smallest subnormal, and an infinity already at the target stays.
__device__ inline double down(double x){
 unsigned long long u=__double_as_longlong(x),m=u&0x7FFFFFFFFFFFFFFFull;
 if(m>0x7FF0000000000000ull||u==0xFFF0000000000000ull)return x;if(!m)return __longlong_as_double(0x8000000000000001ull);
 return __longlong_as_double(u>>63?u+1:u-1);
}
__device__ inline double up(double x){
 unsigned long long u=__double_as_longlong(x),m=u&0x7FFFFFFFFFFFFFFFull;
 if(m>0x7FF0000000000000ull||u==0x7FF0000000000000ull)return x;if(!m)return __longlong_as_double(1ull);
 return __longlong_as_double(u>>63?u-1:u+1);
}
#else
// IEEE-754 adjacency is exact integer stepping on the host as well. memcpy
// preserves strict aliasing; NaNs retain the standard library's behavior.
inline double down(double x){
 uint64_t u;std::memcpy(&u,&x,sizeof(u));uint64_t m=u&0x7FFFFFFFFFFFFFFFull;
 if(m>0x7FF0000000000000ull)return nextafter(x,-HUGE_VAL);
 if(u==0xFFF0000000000000ull)return x;
 if(!m)u=0x8000000000000001ull;else u=u>>63?u+1:u-1;
 std::memcpy(&x,&u,sizeof(x));return x;
}
inline double up(double x){
 uint64_t u;std::memcpy(&u,&x,sizeof(u));uint64_t m=u&0x7FFFFFFFFFFFFFFFull;
 if(m>0x7FF0000000000000ull)return nextafter(x,HUGE_VAL);
 if(u==0x7FF0000000000000ull)return x;
 if(!m)u=1ull;else u=u>>63?u-1:u+1;
 std::memcpy(&x,&u,sizeof(x));return x;
}
#endif
HD inline I point(double x){return {x,x};}
HD inline I plus(I a,I b){return {down(a.lo+b.lo),up(a.hi+b.hi)};}
HD inline I minus(I a,I b){return {down(a.lo-b.hi),up(a.hi-b.lo)};}
HD inline I times(I a,I b){
 // Finite operands: the endpoint products that bound the result follow from
 // the signs. Rounding is monotone, so this selects exactly the minimum and
 // maximum of the four rounded products, with at most two multiplications in
 // eight of nine cases. Infinite or NaN endpoints keep the four-product form.
 if(isfinite(a.lo)&&isfinite(a.hi)&&isfinite(b.lo)&&isfinite(b.hi)){
  double lo,hi;
  if(a.lo>=0){if(b.lo>=0){lo=a.lo*b.lo;hi=a.hi*b.hi;}else if(b.hi<=0){lo=a.hi*b.lo;hi=a.lo*b.hi;}else{lo=a.hi*b.lo;hi=a.hi*b.hi;}}
  else if(a.hi<=0){if(b.lo>=0){lo=a.lo*b.hi;hi=a.hi*b.lo;}else if(b.hi<=0){lo=a.hi*b.hi;hi=a.lo*b.lo;}else{lo=a.lo*b.hi;hi=a.lo*b.lo;}}
  else{if(b.lo>=0){lo=a.lo*b.hi;hi=a.hi*b.hi;}else if(b.hi<=0){lo=a.hi*b.lo;hi=a.lo*b.lo;}else{lo=fmin(a.lo*b.hi,a.hi*b.lo);hi=fmax(a.lo*b.lo,a.hi*b.hi);}}
  return {down(lo),up(hi)};
 }
 double p[4]={a.lo*b.lo,a.lo*b.hi,a.hi*b.lo,a.hi*b.hi};return {down(fmin(fmin(p[0],p[1]),fmin(p[2],p[3]))),up(fmax(fmax(p[0],p[1]),fmax(p[2],p[3])))};}
HD inline I square(I a){return {a.lo<=0&&a.hi>=0?0:down(fmin(a.lo*a.lo,a.hi*a.hi)),up(fmax(a.lo*a.lo,a.hi*a.hi))};}
HD inline I divide(I a,I b){if(b.lo<=0&&b.hi>=0)return {-INFINITY,INFINITY};return times(a,{down(1/b.hi),up(1/b.lo)});}
HD inline bool excludes_zero(I a){return a.lo>0||a.hi<0;}
HD inline I curvature_interval(const double*s){return s[1]==0?point(0):divide(point(1),point(s[1]));}
HD inline I conic_domain_interval(const double*s){return times(plus(point(1),point(s[3])),square(curvature_interval(s)));}
HD inline I line(double o,double d,I t){return plus(point(o),times(point(d),t));}
HD inline I radial_interval(const double*s,I x,I y){
 if(s[8]==3)return square(plus(times(x,point(cos(s[9]))),times(y,point(sin(s[9])))));
 return plus(square(x),square(y));
}
// terms cuts the polynomial at the highest nonzero coefficient: leading zero
// terms only add outward-rounding slack, so the enclosure stays rigorous.
HD inline I sag_interval(const double*s,I q,int terms=ASPHERE_TERMS){
 I c=curvature_interval(s),disc=minus(point(1),times(conic_domain_interval(s),q));
 if(disc.hi<0)return {NAN,NAN};
 I root={down(sqrt(fmax(0.,disc.lo))),up(sqrt(fmax(0.,disc.hi)))};
 I z=divide(times(c,q),plus(point(1),root));
 if(s[8]==2&&terms>0){I polynomial=point(s[coefficient_slot(terms-1)]);
  for(int k=terms-2;k>=0;k--)polynomial=plus(times(polynomial,q),point(s[coefficient_slot(k)]));
  z=plus(z,times(polynomial,square(q)));
 }return z;
}
HD inline I sag_derivative_interval(const double*s,I q,int terms=ASPHERE_TERMS){
 I c=curvature_interval(s),disc=minus(point(1),times(conic_domain_interval(s),q));
 I root={down(sqrt(fmax(0.,disc.lo))),up(sqrt(fmax(0.,disc.hi)))};
 I derivative=s[1]==0?point(0):divide(c,times(point(2),root));
 if(s[8]==2&&terms>0){I polynomial=times(point(terms+1),point(s[coefficient_slot(terms-1)]));
  for(int k=terms-2;k>=0;k--)polynomial=plus(times(polynomial,q),times(point(k+2),point(s[coefficient_slot(k)])));
  derivative=plus(derivative,times(polynomial,q));
 }return derivative;
}
HD inline I residual_interval(const double*s,V o,V d,I t,I*derivative=nullptr,int terms=ASPHERE_TERMS){
 I x=line(o.x,d.x,t),y=line(o.y,d.y,t),q=radial_interval(s,x,y);
 if(derivative){I dq;
  if(s[8]==3){double ca=cos(s[9]),sa=sin(s[9]);dq=times(plus(times(x,point(ca)),times(y,point(sa))),point(2*(d.x*ca+d.y*sa)));}
  else dq=times(plus(times(x,point(d.x)),times(y,point(d.y))),point(2));
  *derivative=minus(point(d.z),times(sag_derivative_interval(s,q,terms),dq));
 }return minus(line(o.z,d.z,t),sag_interval(s,q,terms));
}
HD inline bool slab(double o,double d,double lo,double hi,I& t){
 if(d==0)return o>=lo&&o<=hi;
 I a=divide(minus({lo,hi},point(o)),point(d));t.lo=fmax(t.lo,a.lo);t.hi=fmin(t.hi,a.hi);return t.lo<=t.hi;
}
HD inline int analytic_conic(const double*s,V o,V d,double&t,bool clip){
 double c=s[1]==0?0:1/s[1],k=1+s[3],ca=s[8]==3?cos(s[9]):1.,sa=s[8]==3?sin(s[9]):0.;
 double ox=s[8]==3?o.x*ca+o.y*sa:o.x,dx=s[8]==3?d.x*ca+d.y*sa:d.x;
 double oy=s[8]==3?0:o.y,dy=s[8]==3?0:d.y;
 double A=c*(dx*dx+dy*dy+k*d.z*d.z),B=2*(c*(ox*dx+oy*dy+k*o.z*d.z)-d.z),C=c*(ox*ox+oy*oy+k*o.z*o.z)-2*o.z;
 double candidates[2];int n=0;
 if(A==0){if(B==0)return C==0?5:2;candidates[n++]=-C/B;}
 else{double disc=B*B-4*A*C;if(disc<0){
   // Enclose the coefficient construction as well as the discriminant. A
   // rounding-uncertain near-tangency cannot be labelled a physical miss.
   I ic=s[1]==0?point(0):divide(point(1),point(s[1])),ik=plus(point(1),point(s[3]));
   I ax=s[8]==3?plus(times(point(o.x),point(ca)),times(point(o.y),point(sa))):point(o.x),bx=s[8]==3?plus(times(point(d.x),point(ca)),times(point(d.y),point(sa))):point(d.x);
   I ay=point(oy),by=point(dy),oz=point(o.z),dz=point(d.z);
   I ai=times(ic,plus(plus(square(bx),square(by)),times(ik,square(dz))));
   I bi=times(point(2),minus(times(ic,plus(plus(times(ax,bx),times(ay,by)),times(ik,times(oz,dz)))),dz));
   I ci=minus(times(ic,plus(plus(square(ax),square(ay)),times(ik,square(oz)))),times(point(2),oz));
   return minus(square(bi),times(point(4),times(ai,ci))).hi<0?2:5;
  }double q=-.5*(B+copysign(sqrt(disc),B));candidates[n++]=q/A;candidates[n++]=q==0?-B/(2*A):C/q;}
 t=INFINITY;bool backward=false,clipped=false;
 for(int i=0;i<n;i++){double v=candidates[i];V h=o+d*v;double z=sag(s,h.x,h.y);
  if(isfinite(z)&&fabs(h.z-z)<=1e-9*(1+fabs(z))){if(v>=-1e-7){if(!clip||h.x*h.x+h.y*h.y<=s[2]*s[2]*(1+1e-12))t=fmin(t,v);else clipped=true;}else backward=true;}
 }return isfinite(t)?0:clipped?1:backward?4:2;
}
#ifdef __CUDACC__
__host__ __device__ __noinline__
#elif defined(_MSC_VER)
__declspec(noinline)
#endif
inline int isolate_asphere(const double*s,V o,V d,bool clip,double&t){
 // The fast path evaluates the polynomial up to its highest nonzero coefficient;
 // the isolation below keeps every term, exactly as before.
 int terms=0;for(int k=0;k<ASPHERE_TERMS;k++)if(s[coefficient_slot(k)]!=0)terms=k+1;
 // An aperture whose square underflows admits nothing.
 if(clip&&!(s[2]*s[2]>=2.2250738585072014e-308))return 2;
 // The conic domain bounds the radial coordinate, or for a cylinder only the
 // profile coordinate across its axis.
 double radius=clip?s[2]:INFINITY,profile=INFINITY;I domain=conic_domain_interval(s);
 if(domain.lo>0){double r=up(sqrt(up(1/domain.lo)));if(s[8]==3)profile=r;else radius=fmin(radius,r);}
 // A cylinder with a bounded profile has a bounded sag, so its profile and sag
 // slabs bound the search without limiting the coordinate along its axis.
 bool bounded=(isfinite(radius)&&radius<1e8)||(s[8]==3&&profile<1e8);
 // Unbounded polynomial surfaces cannot be certified absent by a finite search.
 if(!bounded){radius=fmax(8*s[2],fmax(fabs(o.x),fabs(o.y))+100);if(!isfinite(radius)||radius>1e8)return 6;}
 // Admissible points lie inside the aperture or conic domain; in an unbounded
 // search they lie anywhere in the square box, whose corners reach twice the
 // squared radius. The sag bound covers every radial value they can take.
 double qmax=!isfinite(radius)?INFINITY:bounded?up(radius*radius):up(2*up(radius*radius));
 if(s[8]==3)qmax=fmin(qmax,up(profile*profile));
 I zs=sag_interval(s,{0,qmax},terms),range={-1e-7,INFINITY};
 if(!isfinite(zs.lo)||!isfinite(zs.hi))return 6;
 if(!slab(o.x,d.x,-radius,radius,range)||!slab(o.y,d.y,-radius,radius,range)||!slab(o.z,d.z,zs.lo,zs.hi,range))return bounded?2:6;
 if(s[8]==3&&isfinite(profile)){
  // The profile coordinate along the line, with the axis direction widened by
  // two ulps for the rounding of cos and sin, encloses the exact projection
  // even where the origin's terms cancel.
  double ca=cos(s[9]),sa=sin(s[9]);I c={down(down(ca)),up(up(ca))},sn={down(down(sa)),up(up(sa))};
  I ou=plus(times(point(o.x),c),times(point(o.y),sn)),du=plus(times(point(d.x),c),times(point(d.y),sn));
  I a=divide(minus({-profile,profile},ou),du);range.lo=fmax(range.lo,a.lo);range.hi=fmin(range.hi,a.hi);
  if(!(range.lo<=range.hi))return bounded?2:6;
 }
 if(!isfinite(range.hi))return 5;
 // Fast path. One enclosure of the residual over the whole admissible range
 // settles many rays. If it excludes zero there is no root, and the isolation
 // below could not certify one either: its enclosures bound the same function,
 // whose zero coefficients only add rounding slack. Otherwise, when the
 // residual changes sign across the range, a safeguarded Newton iteration in
 // plain FP64 finds a root x. It is the first root if the derivative excludes
 // zero on [range.lo, x+eps]: the residual is then strictly monotone there
 // with exactly one root, and outward-rounded enclosures of
 // opposite sign at x-eps and x+eps (eps 1e-11 relative) certify where. The
 // root is accepted only well inside the clear aperture and the conic domain
 // and with the same residual test as below. Anything else (grazing rays, roots
 // near the rim, non-monotone residuals) is isolated below, unchanged.
 {bool clipped_out=clip&&plus(square(line(o.x,d.x,range)),square(line(o.y,d.y,range))).lo>up(s[2]*s[2]*(1+1e-12));
  if(clipped_out||minus(point(1),times(domain,radial_interval(s,line(o.x,d.x,range),line(o.y,d.y,range)))).hi<0)return bounded?2:6;
  I f=residual_interval(s,o,d,range,nullptr,terms);if(excludes_zero(f))return bounded?2:6;
  // The plain residual and its slope only steer the iteration (the enclosures
  // certify), so they share one curvature, square root and power series, cut
  // at the highest nonzero coefficient.
  double curvature=s[1]==0?0:1/s[1],kappa=(1+s[3])*curvature*curvature,ca=s[8]==3?cos(s[9]):1.,sa=s[8]==3?sin(s[9]):0.;
  auto value=[&](double x,double*slope){
   V h=o+d*x;double u=s[8]==3?h.x*ca+h.y*sa:0,q=s[8]==3?u*u:h.x*h.x+h.y*h.y,disc=1-kappa*q;if(!(disc>=0))return (double)NAN;
   double root=sqrt(disc),z=curvature*q/(1+root),dz=root>0?curvature/(2*root):(double)NAN,power=q;
   if(s[8]==2)for(int k=0;k<terms;k++){double coefficient=s[coefficient_slot(k)];z+=coefficient*power*q;dz+=(k+2)*coefficient*power;power*=q;}
   if(slope){double dq=s[8]==3?2*u*(d.x*ca+d.y*sa):2*(h.x*d.x+h.y*d.y);*slope=d.z-dz*dq;}
   return h.z-z;
  };
  double a=range.lo,b=range.hi,fa=value(a,nullptr),fb=value(b,nullptr);
  // A curved surface can cross the line twice inside the range, leaving the same
  // sign at both ends. The base conic's turning point then separates the two
  // crossings, so the first root is bracketed on its near side.
  if(isfinite(fa)&&isfinite(fb)&&(fa<0)==(fb<0)&&s[1]!=0){
   double c=1/s[1],k=1+s[3],ca=s[8]==3?cos(s[9]):1.,sa=s[8]==3?sin(s[9]):0.;
   double ox=s[8]==3?o.x*ca+o.y*sa:o.x,dx=s[8]==3?d.x*ca+d.y*sa:d.x,oy=s[8]==3?0:o.y,dy=s[8]==3?0:d.y;
   double A=c*(dx*dx+dy*dy+k*d.z*d.z),B=2*(c*(ox*dx+oy*dy+k*o.z*d.z)-d.z),m=A!=0?-B/(2*A):NAN;
   if(m>a&&m<b){double fm=value(m,nullptr);if(isfinite(fm)&&(fm<0)!=(fa<0)){b=m;fb=fm;}}
  }
  if(isfinite(fa)&&isfinite(fb)&&((fa<0&&fb>0)||(fa>0&&fb<0))){
   bool rising=fa<0;double x=a-fa*(b-a)/(fb-fa);if(!(x>a&&x<b))x=a+(b-a)*.5;
   for(int k=0;k<60&&b-a>1e-13*(1+fabs(x));k++){
    // Without a usable slope (the gradient is undefined at the conic domain
    // edge), the step bisects the bracket instead.
    double slope=NAN,fx=value(x,&slope);if(!isfinite(fx)){slope=NAN;fx=value(x,nullptr);}
    if(!isfinite(fx))break;
    if(fx<0){if(rising)a=x;else b=x;}else if(fx>0){if(rising)b=x;else a=x;}else break;
    double next=isfinite(slope)&&slope!=0?x-fx/slope:NAN;
    // Rounding back to x is common at convergence. Try the interval
    // certificate now instead of bisecting the remaining wide bracket.
    if(next==x)break;
    bool newton=next>a&&next<b;double step=newton?fabs(next-x):INFINITY;
    x=newton?next:a+(b-a)*.5;if(step<1e-14*(1+fabs(x)))break;
   }
   double eps=1e-11*(1+fabs(x));
   if(x-eps>=range.lo&&x+eps<=range.hi){
    I prefix;residual_interval(s,o,d,{range.lo,x+eps},&prefix,terms);
    if(rising?prefix.lo>0:prefix.hi<0){
     I below=residual_interval(s,o,d,point(x-eps),nullptr,terms),above=residual_interval(s,o,d,point(x+eps),nullptr,terms);
     if(rising?(below.hi<0&&above.lo>0):(below.lo>0&&above.hi<0)){
      V h=o+d*x;double r2=h.x*h.x+h.y*h.y,q=s[8]==3?(h.x*cos(s[9])+h.y*sin(s[9]))*(h.x*cos(s[9])+h.y*sin(s[9])):r2;
      double error=h.z-sag(s,h.x,h.y);
      if((!clip||r2<s[2]*s[2]*(1-1e-9))&&1-domain.hi*q>1e-9&&isfinite(error)&&fabs(error)<1e-9){t=x;return 0;}
     }
    }
   }
  }
 }
 // Endpoint residuals are deterministic, so a child reuses its parent's
 // midpoint residual instead of evaluating it again (identical results).
 struct Node {I range;bool existence;bool has_lo,has_hi;I flo,fhi;};Node stack[64];int size=1;stack[0]={range,false,false,false,{0,0},{0,0}};
 for(int work=0;work<512&&size;work++){
  Node node=stack[--size];I a=node.range,df;I f=residual_interval(s,o,d,a,&df);
  I x=line(o.x,d.x,a),y=line(o.y,d.y,a),q=radial_interval(s,x,y);
  if(clip&&plus(square(x),square(y)).lo>up(s[2]*s[2]*(1+1e-12)))continue;
  if(minus(point(1),times(domain,q)).hi<0)continue;
  if(excludes_zero(f))continue;
  double mid=a.lo+(a.hi-a.lo)*.5;
  I fl=node.has_lo?node.flo:residual_interval(s,o,d,point(a.lo)),fr=node.has_hi?node.fhi:residual_interval(s,o,d,point(a.hi));
  bool lo_known=true,hi_known=true;
  bool exists=node.existence||(fl.hi<0&&fr.lo>0)||(fl.lo>0&&fr.hi<0);
  if(excludes_zero(df)){
   if((fl.lo>0&&fr.lo>0)||(fl.hi<0&&fr.hi<0))continue;
   // Interval Newton contracts only this interval; it cannot skip earlier roots.
   I fm=residual_interval(s,o,d,point(mid)),ni=minus(point(mid),divide(fm,df));
   double lo=fmax(a.lo,ni.lo),hi=fmin(a.hi,ni.hi);
   if(lo>hi)continue;
   exists|=ni.lo>a.lo&&ni.hi<a.hi;
   if(hi-lo<(a.hi-a.lo)*.75&&hi-lo>=1e-10*(1+fabs(mid))){stack[size++]={{lo,hi},exists,lo==a.lo,hi==a.hi,fl,fr};continue;}
   lo_known=lo==a.lo;hi_known=hi==a.hi;
   a={lo,hi};mid=lo+(hi-lo)*.5;
  }
  if(a.hi-a.lo<1e-10*(1+fabs(mid))){
   V h=o+d*mid;double error=h.z-sag(s,h.x,h.y);
   // The root must lie certainly inside the conic domain, not on rounding.
   I at=point(mid);bool inside=minus(point(1),times(domain,radial_interval(s,line(o.x,d.x,at),line(o.y,d.y,at)))).lo>0;
   if(exists&&inside&&isfinite(error)&&fabs(error)<1e-9){t=mid;return 0;}
   return excludes_zero(df)?6:5;
  }
  if(size+2>64)return 6;
  I fm=residual_interval(s,o,d,point(mid));
  stack[size++]={{mid,a.hi},false,true,hi_known,fm,fr};stack[size++]={{a.lo,mid},false,lo_known,true,fl,fm};
 }
 return size?6:bounded?2:6;
}
