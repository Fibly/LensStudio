// Host-side exclusion of every physical rear-cap launch. Interval enclosures
// include every possible first admitted cap intersection; only an empty cover
// proves absence. A budget, unsupported geometry or surviving box is unknown.
#include <chrono>
#include <cstdint>
#include <vector>
struct CV {I x,y,z;};
inline I cert_whole(){return {-INFINITY,INFINITY};}
inline bool cert_zero(I a){return a.lo==0&&a.hi==0;}
inline I cert_add(I a,I b){if(cert_zero(a))return b;if(cert_zero(b))return a;I r=plus(a,b);return std::isnan(r.lo)||std::isnan(r.hi)?cert_whole():r;}
inline I cert_sub(I a,I b){return cert_add(a,{-b.hi,-b.lo});}
inline I cert_mul(I a,I b){
 if((a.lo==0&&a.hi==0)||(b.lo==0&&b.hi==0))return point(0);
 if(a.lo==1&&a.hi==1)return b;if(b.lo==1&&b.hi==1)return a;
 if(a.lo==-1&&a.hi==-1)return {-b.hi,-b.lo};if(b.lo==-1&&b.hi==-1)return {-a.hi,-a.lo};
 if(!isfinite(a.lo)||!isfinite(a.hi)||!isfinite(b.lo)||!isfinite(b.hi))return cert_whole();
 I r=times(a,b);return std::isnan(r.lo)||std::isnan(r.hi)?cert_whole():r;
}
inline I cert_div(I a,I b){return b.lo<=0&&b.hi>=0?cert_whole():cert_mul(a,{down(1/b.hi),up(1/b.lo)});}
inline I cert_sqrt(I a){return {fmax(0.,down(sqrt(fmax(0.,a.lo)))),up(sqrt(fmax(0.,a.hi)))};}
inline I cert_meet(I a,I b){return {fmax(a.lo,b.lo),fmin(a.hi,b.hi)};}
inline I cert_hull(I a,I b){return {fmin(a.lo,b.lo),fmax(a.hi,b.hi)};}
inline bool cert_empty(I a){return a.lo>a.hi;}
inline bool cert_empty(CV a){return cert_empty(a.x)||cert_empty(a.y)||cert_empty(a.z);}
inline CV cert_add(CV a,CV b){return {cert_add(a.x,b.x),cert_add(a.y,b.y),cert_add(a.z,b.z)};}
inline CV cert_sub(CV a,CV b){return {cert_sub(a.x,b.x),cert_sub(a.y,b.y),cert_sub(a.z,b.z)};}
inline CV cert_scale(CV a,I b){return {cert_mul(a.x,b),cert_mul(a.y,b),cert_mul(a.z,b)};}
inline I cert_dot(CV a,CV b){return cert_add(cert_add(cert_mul(a.x,b.x),cert_mul(a.y,b.y)),cert_mul(a.z,b.z));}
inline CV cert_point(V a){return {point(a.x),point(a.y),point(a.z)};}
inline CV cert_unit(CV a){
 I length=cert_sqrt(cert_add(cert_add(square(a.x),square(a.y)),square(a.z)));
 return {cert_meet(cert_div(a.x,length),{-1,1}),cert_meet(cert_div(a.y,length),{-1,1}),cert_meet(cert_div(a.z,length),{-1,1})};
}
struct CertCap {const double*s;double z;I q;CV bounds;bool sphere,polynomial;};
inline I cert_radial(const CertCap&a,CV h){
 if(a.s[8]==3){I u=cert_add(cert_mul(h.x,point(cos(a.s[9]))),cert_mul(h.y,point(sin(a.s[9]))));return square(u);}
 return cert_add(square(h.x),square(h.y));
}
inline I cert_sag(const CertCap&a,I q){
 if(a.s[8]==1||a.s[8]==4)return point(0);
 I r=sag_interval(a.s,q);return std::isnan(r.lo)||std::isnan(r.hi)?cert_whole():r;
}
inline bool cert_cap(const double*s,CertCap&a){
 a.s=s;a.z=s[24];a.sphere=s[8]==0&&s[3]==0&&s[1]!=0;a.polynomial=false;
 if(s[8]==2)for(int k=0;k<ASPHERE_TERMS;k++)a.polynomial|=s[coefficient_slot(k)]!=0;
 // Exact packed axis/pose checks, not a tolerance-based geometry conversion.
 for(int j=0;j<9;j++)if(s[13+j]!=(j%4==0?1.:0.))return false;
 if(s[22]!=0||s[23]!=0||s[2]<=0||s[10]<=0||s[11]<=0)return false;
 if(s[8]<0||s[8]>4||floor(s[8])!=s[8])return false;
 // The cylinder's profile axes are the exact packed tracer coefficients.
 // Other angles need independently enclosed trigonometric evaluation first.
 if(s[8]==3&&s[9]!=0)return false;
 I aperture=times(square(point(s[2])),plus(point(1),point(1e-12)));
 a.q={0,aperture.hi};I domain=conic_domain_interval(s);
 if(s[8]!=1&&s[8]!=4&&domain.lo>0)a.q.hi=fmin(a.q.hi,up(1/domain.lo));
 double radius=up(sqrt(aperture.hi)),profile=up(sqrt(a.q.hi));
 a.bounds={{-radius,radius},{-radius,radius},cert_add(point(a.z),cert_sag(a,a.q))};
 if(s[8]==3)a.bounds.x={-profile,profile};
 else if(s[8]!=1&&s[8]!=4)a.bounds.x=a.bounds.y={-profile,profile};
 return isfinite(a.bounds.z.lo)&&isfinite(a.bounds.z.hi)&&isfinite(profile);
}
inline bool cert_tighten(const CertCap&a,CV&h){
 h.x=cert_meet(h.x,a.bounds.x);h.y=cert_meet(h.y,a.bounds.y);h.z=cert_meet(h.z,a.bounds.z);
 if(cert_empty(h))return false;I q=cert_meet(cert_radial(a,h),a.q);if(cert_empty(q))return false;
 h.z=cert_meet(h.z,cert_add(point(a.z),cert_sag(a,q)));return !cert_empty(h);
}
inline I cert_slab(CV o,CV d,CV h){
 I t={-1e-7,INFINITY};
 t=cert_meet(t,cert_div(cert_sub(h.x,o.x),d.x));t=cert_meet(t,cert_div(cert_sub(h.y,o.y),d.y));
 return cert_meet(t,cert_div(cert_sub(h.z,o.z),d.z));
}
inline bool cert_candidate(const CertCap&a,CV o,CV d,I t,CV&h){
 if(cert_empty(t))return false;
 for(int k=0;k<6;k++){
  h=cert_add(o,cert_scale(d,t));if(!cert_tighten(a,h))return false;
  I next=cert_meet(t,cert_slab(o,d,h));if(cert_empty(next))return false;
  if(next.lo==t.lo&&next.hi==t.hi)break;t=next;
 }h=cert_add(o,cert_scale(d,t));return cert_tighten(a,h);
}
inline bool cert_root_admitted_everywhere(const CertCap&a,CV o,CV d,I t){
 if(t.lo< -1e-7||!isfinite(t.hi))return false;
 CV h=cert_add(o,cert_scale(d,t));I radius=cert_add(square(h.x),square(h.y));
 I aperture=times(square(point(a.s[2])),plus(point(1),point(1e-12)));
 if(radius.hi>aperture.lo)return false;
 // On the vertex sag branch, 1-(1+k)c*z is the nonnegative conic
 // square root. Real, separated quadratic roots supply existence for every
 // ray in the box; this test supplies complete clear-cap admission.
 I branch=cert_sub(point(1),cert_mul(cert_mul(plus(point(1),point(a.s[3])),curvature_interval(a.s)),cert_sub(h.z,point(a.z))));
 return branch.lo>=0;
}
inline bool cert_hit(const CertCap&a,CV o,CV d,CV&h,bool first_only=true,int*face=nullptr){
 if(face)*face=0;
 I range=cert_slab(o,d,a.bounds);if(cert_empty(range))return false;
 // The slab/fixed-point enclosure also supports nonmonotone polynomial sags.
 // Analytic root intervals narrow pure conics without deleting any root.
 if(!a.polynomial&&a.s[1]!=0&&a.s[8]!=1&&a.s[8]!=4){
  CV v=o;v.z=cert_sub(v.z,point(a.z));I c=curvature_interval(a.s),k=plus(point(1),point(a.s[3]));
  I oy=a.s[8]==3?point(0):v.y,dy=a.s[8]==3?point(0):d.y;
  // The ray is unit length. Expanding dx^2+dy^2+dz^2 independently loses
  // that exact constraint and magnifies wrapping at every following surface.
  I angular=cert_add(point(1),cert_mul(point(a.s[3]),square(d.z)));
  if(a.s[8]==3)angular=cert_sub(angular,square(d.y));
  I A=cert_mul(c,angular);
  I B=cert_mul(point(2),cert_sub(cert_mul(c,cert_add(cert_add(cert_mul(v.x,d.x),cert_mul(oy,dy)),cert_mul(k,cert_mul(v.z,d.z)))),d.z));
  I C=cert_sub(cert_mul(c,cert_add(cert_add(square(v.x),square(oy)),cert_mul(k,square(v.z)))),cert_mul(point(2),v.z));
  I disc=cert_sub(square(B),cert_mul(point(4),cert_mul(A,C)));if(disc.hi<0)return false;
  if(excludes_zero(A)){
   I r=cert_sqrt(disc),minusB={-B.hi,-B.lo},den=cert_mul(point(2),A);CV one,two;
   I first=cert_div(cert_sub(minusB,r),den),second=cert_div(cert_add(minusB,r),den);
   bool va=cert_candidate(a,o,d,cert_meet(range,first),one);
   bool vb=cert_candidate(a,o,d,cert_meet(range,second),two);
   if(first_only){
    // Formula order is known from A's sign even when interval root ranges
    // overlap. Non-real members of a box contribute no path. Any real member
    // has the earlier root whenever its entire enclosure is cap-admitted.
    if(A.lo>0&&cert_root_admitted_everywhere(a,o,d,first))vb=false;
    if(A.hi<0&&cert_root_admitted_everywhere(a,o,d,second))va=false;
   }
   if(!va&&!vb)return false;
   // At a double root, dot(d,n)=0 and the native orientation chooses +n.
   // Keep both normal branches whenever the discriminant encloses tangency.
   if(face&&va!=vb&&disc.lo>0)*face=va?-1:1;
   h=!va?two:!vb?one:CV{cert_hull(one.x,two.x),cert_hull(one.y,two.y),cert_hull(one.z,two.z)};return true;
  }
 }return cert_candidate(a,o,d,range,h);
}
inline bool cert_refract(const CertCap&a,CV h,CV&d,int first_face,bool reverse=true){
 if(a.s[8]==4||a.s[10]==a.s[11])return true;
 I q=cert_meet(cert_radial(a,h),a.q);if(cert_empty(q))return false;CV n;
 if(a.sphere){I c=curvature_interval(a.s),disc=cert_sub(point(1),cert_mul(square(c),q));
  if(disc.hi<0)return false;n={cert_mul({-c.hi,-c.lo},h.x),cert_mul({-c.hi,-c.lo},h.y),cert_sqrt(disc)};
 }else{
  I g=a.s[8]==1?point(0):sag_derivative_interval(a.s,q);
  if(std::isnan(g.lo)||std::isnan(g.hi))g=cert_whole();
  I gx=cert_mul(point(-2),cert_mul(g,h.x)),gy=a.s[8]==3?point(0):cert_mul(point(-2),cert_mul(g,h.y));
  n=cert_unit({gx,gy,point(1)});
 }
 I dn=cert_dot(d,n),sign;
 if(first_face>0){if(dn.lo>0)return false;sign=point(1);}
 else if(first_face<0){if(dn.hi<=0)return false;sign=point(-1);}
 else sign=dn.hi<=0?point(1):dn.lo>=0?point(-1):I{-1,1};
 n=cert_scale(n,sign);I nd=cert_dot(d,n),ci=cert_meet({-nd.hi,-nd.lo},{0,1});if(cert_empty(ci))return false;
 I eta=reverse?divide(point(a.s[11]),point(a.s[10])):divide(point(a.s[10]),point(a.s[11]));
 I k=cert_sub(point(1),cert_mul(square(eta),cert_sub(point(1),square(ci))));
 if(k.hi<0)return false;k=cert_meet(k,{0,1});
 d=cert_add(cert_scale(d,eta),cert_scale(n,cert_sub(cert_mul(eta,ci),cert_sqrt(k))));
 d.x=cert_meet(d.x,{-1,1});d.y=cert_meet(d.y,{-1,1});d.z=cert_meet(d.z,{-1,1});return !cert_empty(d);
}
struct CertBox {I x,y;int depth;};
inline bool cert_unit_constraint(CV&d){
 for(int pass=0;pass<2;pass++)for(int axis=0;axis<3;axis++){
  I*parts[3]={&d.x,&d.y,&d.z};I&v=*parts[axis];I a=*parts[(axis+1)%3],b=*parts[(axis+2)%3];
  I q=cert_sub(point(1),cert_add(square(a),square(b)));if(q.hi<0)return false;
  I r=cert_sqrt(q),bound=v.lo>=0?r:v.hi<=0?I{-r.hi,-r.lo}:I{-r.hi,r.hi};v=cert_meet(v,bound);
  if(cert_empty(v))return false;
 }return true;
}
inline bool cert_momentum_constraint(CV h,CV&d,I momentum,double index){
 I m=cert_div(momentum,point(index));
 for(int pass=0;pass<2;pass++){
  if(excludes_zero(h.x))d.y=cert_meet(d.y,cert_div(cert_add(m,cert_mul(h.y,d.x)),h.x));
  if(excludes_zero(h.y))d.x=cert_meet(d.x,cert_div(cert_sub(cert_mul(h.x,d.y),m),h.y));
  if(cert_empty(d))return false;
 }return cert_unit_constraint(d);
}
inline bool cert_maybe(const std::vector<CertCap>&caps,V source,V target,CertBox box,int target_index=0){
 const auto&rear=caps.back();CV h={box.x,box.y,point(0)};I q=cert_meet(cert_radial(rear,h),rear.q);
 if(cert_empty(q))return false;h.z=cert_add(point(rear.z),cert_sag(rear,q));if(!cert_tighten(rear,h))return false;
 CV delta=cert_sub(h,cert_point(source));
 if(cert_add(cert_add(square(delta.x),square(delta.y)),square(delta.z)).lo<=1e-14)return true;
 CV d=cert_unit(delta);
 bool radial=true;
 for(size_t i=0;i<caps.size();i++){
  const auto&a=caps[i];
  if((a.s[8]==3&&a.s[1]!=0)||(a.s[8]==4&&a.s[10]!=a.s[11])||(i&&caps[i-1].s[11]!=a.s[10]))radial=false;
 }
 I momentum=point(0);
 if(radial){
  I length=cert_sqrt(cert_add(cert_add(square(delta.x),square(delta.y)),square(delta.z)));
  momentum=cert_mul(point(rear.s[11]),cert_div(cert_sub(cert_mul(point(source.x),h.y),cert_mul(point(source.y),h.x)),length));
  I tx={down(target.x-1e-8),up(target.x+1e-8)},ty={down(target.y-1e-8),up(target.y+1e-8)};
  I limit=cert_mul(point(caps[target_index].s[11]),cert_sqrt(cert_add(square(tx),square(ty))));
  // Axial optical angular momentum is conserved by every centered rotational
  // interface and every straight segment, independently of intersection order.
  if(momentum.lo>limit.hi||momentum.hi< -limit.hi)return false;
 }
 // Reverse aiming's domain is directions with strictly negative world Z.
 d.z=cert_meet(d.z,{-1,0});if(cert_empty(d.z))return false;
 struct State {CV h,d;};std::vector<State>states{{h,d}},next;
 for(int i=(int)caps.size()-1;i>=0;i--){
  const auto&a=caps[i];next.clear();
  for(const auto&state:states){
   h=state.h;d=state.d;CV incoming=i==(int)caps.size()-1?cert_point(source):h;int face=0;
   if(a.sphere){
    if(a.s[1]<0&&incoming.z.lo>a.z&&d.z.hi<=0)face=1;
    // Only a source strictly inside the rear sphere, at or above its centre, meets the
    // cap as an exit. From outside it can enter through the side of the cap first.
    if(i==(int)caps.size()-1&&a.s[1]>0){
     I centre=cert_add(point(a.z),point(a.s[1]));
     I distance=cert_add(cert_add(square(point(source.x)),square(point(source.y))),square(cert_sub(point(source.z),centre)));
     if(source.z>=centre.hi&&distance.hi<square(point(a.s[1])).lo)face=1;
    }
   }
   if(i!=(int)caps.size()-1){int selected=0;if(!cert_hit(a,h,d,h,true,&selected))continue;if(selected)face=selected;}
   if(i==target_index&&target_index){
    // A complete transmitted path must also hit this internal target. This
    // contracts the possible stop point, never its incoming directions. Every
    // surviving Snell alternative still has to cross the remaining caps.
    h.x=cert_meet(h.x,{down(target.x-1e-8),up(target.x+1e-8)});
    h.y=cert_meet(h.y,{down(target.y-1e-8),up(target.y+1e-8)});
    if(cert_empty(h)||!cert_tighten(a,h))continue;
   }
   if(!i){
    if(target_index)return true; // a possible full chain is uncertainty
    if(h.x.lo<=up(target.x+1e-8)&&h.x.hi>=down(target.x-1e-8)&&h.y.lo<=up(target.y+1e-8)&&h.y.hi>=down(target.y-1e-8))return true;
    continue;
   }
   // Opposite normal orientations are separate alternatives. Their hull
   // contains directions that no Snell path can take, even for a point box.
   for(int branch=0;branch<(face?1:2);branch++){
    CV candidate=d;if(!cert_refract(a,h,candidate,face?face:branch? -1:1))continue;
    if(radial){if(!cert_momentum_constraint(h,candidate,momentum,a.s[10]))continue;}
    else if(!cert_unit_constraint(candidate))continue;
    next.push_back({h,candidate});
    if(next.size()>32)return true; // branch budget is uncertainty, not absence
   }
  }
  if(!i||next.empty())return false;states.swap(next);
 }
 return false;
}
struct CertResult {bool supported=false,complete=false;uint64_t boxes=0,remaining=0;int depth=0;int domain=-1;};
inline CertResult certify_reverse_cover(const double*s,int count,int stop,V source,V target,uint64_t budget,double seconds,bool transmitted=false){
 int first=transmitted?0:stop,target_index=transmitted?stop:0;
 CertResult result;std::vector<CertCap>caps(count-first);
 for(int i=first;i<count;i++)if(!cert_cap(s+i*SURFACE_STRIDE,caps[i-first]))return result;
 result.supported=true;const auto&rear=caps.back();
 std::vector<CertBox>pending{{rear.bounds.x,rear.bounds.y,0}};uint64_t terminal=0;
 auto start=std::chrono::steady_clock::now();
 while(!pending.empty()){
  if(result.boxes>=budget||(result.boxes%256==0&&std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count()>=seconds)){
   result.remaining=pending.size()+terminal;return result;
  }
  CertBox b=pending.back();pending.pop_back();result.boxes++;result.depth=std::max(result.depth,b.depth);
  if(!cert_maybe(caps,source,target,b,target_index))continue;
  I&axis=b.depth%2?b.y:b.x;double mid=axis.lo+(axis.hi-axis.lo)*.5;
  if(b.depth>=80||!(mid>axis.lo&&mid<axis.hi)){terminal++;continue;}
  CertBox next=b;I&other=b.depth%2?next.y:next.x;axis.hi=mid;other.lo=mid;b.depth++;next.depth++;
  pending.push_back(b);pending.push_back(next);
 }
 result.remaining=terminal;result.complete=terminal==0;if(result.complete)result.domain=0;return result;
}
