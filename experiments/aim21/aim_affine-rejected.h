// Two retained launch-coordinate symbols plus an outward interval remainder.
// Keeping the shared symbols avoids treating correlated position/direction
// errors as independent at every surface. Nonlinear Taylor remainders and
// singular fallbacks still enclose every value in the launch rectangle.
struct CA {I c,x,y,r,b;};
inline I ca_symmetric(I a){double m=fmax(fabs(a.lo),fabs(a.hi));return {-m,m};}
inline CA ca_make(I c,I x,I y,I r){
 if(cert_zero(x)&&cert_zero(y)&&cert_zero(r))return {c,x,y,r,c};
 r=ca_symmetric(r);I linear=cert_add(cert_mul(x,{-1,1}),cert_mul(y,{-1,1}));
 return {c,x,y,r,cert_add(c,cert_add(linear,r))};
}
inline CA ca_point(double v){return {point(v),point(0),point(0),point(0),point(v)};}
inline CA ca_interval(I b){
 if(b.lo==b.hi)return {b,point(0),point(0),point(0),b};
 if(!isfinite(b.lo)||!isfinite(b.hi))return ca_make(point(0),point(0),point(0),cert_whole());
 double mid=b.lo+(b.hi-b.lo)*.5;return ca_make(point(mid),point(0),point(0),cert_sub(b,point(mid)));
}
inline CA ca_launch(I b,int axis){
 double mid=b.lo+(b.hi-b.lo)*.5,width=up(fmax(mid-b.lo,b.hi-mid));
 return ca_make(point(mid),axis==0?point(width):point(0),axis==1?point(width):point(0),point(0));
}
inline CA ca_add(const CA&a,const CA&b){return ca_make(cert_add(a.c,b.c),cert_add(a.x,b.x),cert_add(a.y,b.y),cert_add(a.r,b.r));}
inline CA ca_neg(const CA&a){return ca_make({-a.c.hi,-a.c.lo},{-a.x.hi,-a.x.lo},{-a.y.hi,-a.y.lo},{-a.r.hi,-a.r.lo});}
inline CA ca_sub(const CA&a,const CA&b){return ca_add(a,ca_neg(b));}
inline I ca_linear(const CA&a){return cert_add(cert_mul(a.x,{-1,1}),cert_mul(a.y,{-1,1}));}
inline CA ca_mul(const CA&a,const CA&b){
 if(cert_zero(a.x)&&cert_zero(a.y)&&cert_zero(a.r))return ca_make(cert_mul(a.c,b.c),cert_mul(a.c,b.x),cert_mul(a.c,b.y),cert_mul(a.c,b.r));
 if(cert_zero(b.x)&&cert_zero(b.y)&&cert_zero(b.r))return ca_make(cert_mul(b.c,a.c),cert_mul(b.c,a.x),cert_mul(b.c,a.y),cert_mul(b.c,a.r));
 I u=cert_add(ca_linear(a),a.r),v=cert_add(ca_linear(b),b.r);
 I r=cert_add(cert_add(cert_mul(a.c,b.r),cert_mul(b.c,a.r)),cert_mul(u,v));
 return ca_make(cert_mul(a.c,b.c),cert_add(cert_mul(a.c,b.x),cert_mul(b.c,a.x)),cert_add(cert_mul(a.c,b.y),cert_mul(b.c,a.y)),r);
}
inline CA ca_inverse(const CA&a){
 if(cert_zero(a.x)&&cert_zero(a.y)&&cert_zero(a.r))return ca_interval(cert_div(point(1),a.c));
 if(!excludes_zero(a.b)||!excludes_zero(a.c))return ca_interval(cert_div(point(1),a.b));
 I derivative=cert_div(point(-1),square(a.c)),whole_derivative=cert_div(point(-1),square(a.b));
 I second=cert_div(point(2),cert_mul(square(a.b),a.b));
 I r=cert_add(cert_mul(whole_derivative,a.r),cert_mul(cert_mul(point(.5),second),square(ca_linear(a))));
 return ca_make(cert_div(point(1),a.c),cert_mul(derivative,a.x),cert_mul(derivative,a.y),r);
}
inline CA ca_div(const CA&a,const CA&b){return ca_mul(a,ca_inverse(b));}
inline CA ca_sqrt(const CA&a){
 if(cert_zero(a.x)&&cert_zero(a.y)&&cert_zero(a.r))return ca_interval(cert_sqrt(a.c));
 if(a.b.lo<=0||a.c.lo<=0)return ca_interval(cert_sqrt(a.b));
 I root=cert_sqrt(a.c),derivative=cert_div(point(.5),root),whole_derivative=cert_div(point(.5),cert_sqrt(a.b));
 I second=cert_div(point(-.25),cert_mul(a.b,cert_sqrt(a.b)));
 I r=cert_add(cert_mul(whole_derivative,a.r),cert_mul(cert_mul(point(.5),second),square(ca_linear(a))));
 return ca_make(root,cert_mul(derivative,a.x),cert_mul(derivative,a.y),r);
}
struct CAV {CA x,y,z;};
inline CV ca_bounds(const CAV&a){return {a.x.b,a.y.b,a.z.b};}
inline CAV ca_interval(CV a){return {ca_interval(a.x),ca_interval(a.y),ca_interval(a.z)};}
inline CAV ca_point(V a){return {ca_point(a.x),ca_point(a.y),ca_point(a.z)};}
inline CAV ca_add(const CAV&a,const CAV&b){return {ca_add(a.x,b.x),ca_add(a.y,b.y),ca_add(a.z,b.z)};}
inline CAV ca_sub(const CAV&a,const CAV&b){return {ca_sub(a.x,b.x),ca_sub(a.y,b.y),ca_sub(a.z,b.z)};}
inline CAV ca_scale(const CAV&a,const CA&b){return {ca_mul(a.x,b),ca_mul(a.y,b),ca_mul(a.z,b)};}
inline CA ca_dot(const CAV&a,const CAV&b){return ca_add(ca_add(ca_mul(a.x,b.x),ca_mul(a.y,b.y)),ca_mul(a.z,b.z));}
inline CAV ca_unit(const CAV&a){return ca_scale(a,ca_inverse(ca_sqrt(ca_dot(a,a))));}
inline CA ca_q(const CertCap&a,const CAV&h){return a.s[8]==3?ca_mul(h.x,h.x):ca_add(ca_mul(h.x,h.x),ca_mul(h.y,h.y));}
inline CA ca_sag(const CertCap&a,const CA&q){
 if(a.s[8]==1||a.s[8]==4)return ca_point(0);
 CA c=ca_interval(curvature_interval(a.s)),D=ca_interval(conic_domain_interval(a.s));
 CA z=ca_div(ca_mul(c,q),ca_add(ca_point(1),ca_sqrt(ca_sub(ca_point(1),ca_mul(D,q)))));
 if(a.polynomial){int terms=ASPHERE_TERMS;while(terms>1&&a.s[coefficient_slot(terms-1)]==0)terms--;
  CA p=ca_point(a.s[coefficient_slot(terms-1)]);
  for(int k=terms-2;k>=0;k--)p=ca_add(ca_mul(p,q),ca_point(a.s[coefficient_slot(k)]));
  z=ca_add(z,ca_mul(p,ca_mul(q,q)));
 }return z;
}
inline bool ca_possible(const CertCap&a,const CAV&h,CA t){
 if(t.b.hi< -1e-7)return false;CV b=ca_bounds(h);return cert_tighten(a,b);
}
inline bool ca_hit(const CertCap&a,const CAV&o,const CAV&d,CAV&h,int&face){
 face=0;
 if(a.s[8]==1||a.s[8]==4||(!a.polynomial&&a.s[1]==0)){
  CA t=ca_div(ca_sub(ca_point(a.z),o.z),d.z);h=ca_add(o,ca_scale(d,t));h.z=ca_point(a.z);return ca_possible(a,h,t);
 }
 if(a.polynomial){CV b;if(!cert_hit(a,ca_bounds(o),ca_bounds(d),b,true,&face))return false;h=ca_interval(b);return true;}
 CAV v=o;v.z=ca_sub(v.z,ca_point(a.z));CA c=ca_interval(curvature_interval(a.s)),k=ca_add(ca_point(1),ca_point(a.s[3]));
 CA oy=a.s[8]==3?ca_point(0):v.y,dy=a.s[8]==3?ca_point(0):d.y;
 CA A=a.sphere?c:ca_mul(c,ca_add(ca_add(ca_mul(d.x,d.x),ca_mul(dy,dy)),ca_mul(k,ca_mul(d.z,d.z))));
 CA B=ca_mul(ca_point(2),ca_sub(ca_mul(c,ca_add(ca_add(ca_mul(v.x,d.x),ca_mul(oy,dy)),ca_mul(k,ca_mul(v.z,d.z)))),d.z));
 CA C=ca_sub(ca_mul(c,ca_add(ca_add(ca_mul(v.x,v.x),ca_mul(oy,oy)),ca_mul(k,ca_mul(v.z,v.z)))),ca_mul(ca_point(2),v.z));
 CA disc=ca_sub(ca_mul(B,B),ca_mul(ca_point(4),ca_mul(A,C)));if(disc.b.hi<0)return false;
 if(!excludes_zero(A.b)){CV b;if(!cert_hit(a,ca_bounds(o),ca_bounds(d),b,true,&face))return false;h=ca_interval(b);return true;}
 CA r=ca_sqrt(disc),den=ca_mul(ca_point(2),A);
 CA first=ca_div(ca_sub(ca_neg(B),r),den),second=ca_div(ca_add(ca_neg(B),r),den);
 CAV one=ca_add(o,ca_scale(d,first)),two=ca_add(o,ca_scale(d,second));
 bool va=ca_possible(a,one,first),vb=ca_possible(a,two,second);
 if(disc.b.lo>0){
  if(first.b.hi<second.b.lo&&cert_root_admitted_everywhere(a,ca_bounds(o),ca_bounds(d),first.b))vb=false;
  if(second.b.hi<first.b.lo&&cert_root_admitted_everywhere(a,ca_bounds(o),ca_bounds(d),second.b))va=false;
 }
 if(!va&&!vb)return false;
 if(!va){h=two;face=1;}else if(!vb){h=one;face=-1;}
 else{CV x=ca_bounds(one),y=ca_bounds(two);h=ca_interval(CV{cert_hull(x.x,y.x),cert_hull(x.y,y.y),cert_hull(x.z,y.z)});}
 return true;
}
inline bool ca_refract(const CertCap&a,const CAV&h,CAV&d,int face){
 if(a.s[8]==4)return true;
 CA q=ca_q(a,h),c=ca_interval(curvature_interval(a.s)),D=ca_interval(conic_domain_interval(a.s));
 CA disc=ca_sub(ca_point(1),ca_mul(D,q));if(disc.b.hi<0)return false;
 CAV n;
 if(a.sphere)n={ca_neg(ca_mul(c,h.x)),ca_neg(ca_mul(c,h.y)),ca_sqrt(disc)};
 else{
  CA g=ca_div(c,ca_mul(ca_point(2),ca_sqrt(disc)));
  if(a.polynomial){int terms=ASPHERE_TERMS;while(terms>1&&a.s[coefficient_slot(terms-1)]==0)terms--;
   CA p=ca_point((terms+1.)*a.s[coefficient_slot(terms-1)]);
   for(int k=terms-2;k>=0;k--)p=ca_add(ca_mul(p,q),ca_point((k+2.)*a.s[coefficient_slot(k)]));
   g=ca_add(g,ca_mul(p,q));
  }
  if(a.s[8]==1)g=ca_point(0);
  n=ca_unit({ca_mul(ca_point(-2),ca_mul(g,h.x)),a.s[8]==3?ca_point(0):ca_mul(ca_point(-2),ca_mul(g,h.y)),ca_point(1)});
 }
 CA dn=ca_dot(d,n);
 if(face>0){if(dn.b.lo>0)return false;}
 else if(face<0){if(dn.b.hi<0)return false;n=ca_scale(n,ca_point(-1));}
 else if(dn.b.lo>=0)n=ca_scale(n,ca_point(-1));
 else if(dn.b.hi>0){CV b=ca_bounds(n);n=ca_interval(cert_scale(b,{-1,1}));}
 CA ci=ca_neg(ca_dot(d,n)),eta=ca_interval(divide(point(a.s[11]),point(a.s[10])));
 CA k=ca_sub(ca_point(1),ca_mul(ca_mul(eta,eta),ca_sub(ca_point(1),ca_mul(ci,ci))));if(k.b.hi<0)return false;
 d=ca_add(ca_scale(d,eta),ca_scale(n,ca_sub(ca_mul(eta,ci),ca_sqrt(k))));
 CV b=ca_bounds(d);return !cert_empty(cert_meet(b.x,{-1,1}))&&!cert_empty(cert_meet(b.y,{-1,1}))&&!cert_empty(cert_meet(b.z,{-1,1}));
}
inline bool cert_maybe_affine(const std::vector<CertCap>&caps,V source,V target,CertBox&box){
 const auto&rear=caps.back();CAV h={ca_launch(box.x,0),ca_launch(box.y,1),ca_point(0)};
 CA launch_x=h.x,launch_y=h.y;
 CA q=ca_q(rear,h);if(cert_empty(cert_meet(q.b,rear.q)))return false;
 h.z=ca_add(ca_point(rear.z),ca_sag(rear,q));CV hb=ca_bounds(h);if(!cert_tighten(rear,hb))return false;
 CAV delta=ca_sub(h,ca_point(source));if(ca_dot(delta,delta).b.lo<=1e-14)return true;
 CAV d=ca_unit(delta);if(d.z.b.lo>0)return false;
 for(int i=(int)caps.size()-1;i>=0;i--){
  const auto&a=caps[i];CV incoming=i==(int)caps.size()-1?cert_point(source):ca_bounds(h);int face=0;
  if(a.sphere){if(a.s[1]<0&&incoming.z.lo>a.z&&d.z.b.hi<=0)face=1;if(a.s[1]>0&&incoming.z.hi<a.z&&d.z.b.lo>=0)face=-1;}
  if(i==(int)caps.size()-1&&a.sphere&&a.s[1]>0&&source.z>=up(a.z+a.s[1]))face=1;
  if(i!=(int)caps.size()-1){int selected=0;if(!ca_hit(a,h,d,h,selected))return false;if(selected)face=selected;}
  if(!i)break;if(!ca_refract(a,h,d,face))return false;
 }
 I tx={down(target.x-1e-8),up(target.x+1e-8)},ty={down(target.y-1e-8),up(target.y+1e-8)};
 if(cert_empty(cert_meet(h.x.b,tx))||cert_empty(cert_meet(h.y.b,ty)))return false;
 // Necessary simultaneous affine constraints on the SAME two launch symbols.
 // Component-wise range tests alone lose this relation. Interval inversion
 // includes the entire nonlinear remainder, so contraction cannot discard a
 // solution even when the coefficients are only rounded enclosures.
 I a=h.x.x,b=h.x.y,c=h.y.x,e=h.y.y,det=cert_sub(cert_mul(a,e),cert_mul(b,c));
 if(excludes_zero(det)){
  I rx=cert_sub(cert_sub(tx,h.x.c),h.x.r),ry=cert_sub(cert_sub(ty,h.y.c),h.y.r);
  I u=cert_meet(cert_div(cert_sub(cert_mul(rx,e),cert_mul(b,ry)),det),{-1,1});
  I v=cert_meet(cert_div(cert_sub(cert_mul(a,ry),cert_mul(c,rx)),det),{-1,1});
  if(cert_empty(u)||cert_empty(v))return false;
  box.x=cert_meet(box.x,cert_add(launch_x.c,cert_mul(launch_x.x,u)));
  box.y=cert_meet(box.y,cert_add(launch_y.c,cert_mul(launch_y.y,v)));
  if(cert_empty(box.x)||cert_empty(box.y))return false;
 }
 return true;
}
