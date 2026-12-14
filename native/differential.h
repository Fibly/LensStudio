// Implicit surface differentials: no differentiation through root-solver history.
struct DV { V v,a,b; };
HD inline bool reverse_residual(const double*s,int count,int stop,V source,V direction,V target,V&res,int*failure,bool clip);
HD inline bool aim_residual(const double*s,int stop,V o,V source,bool infinite,V target,V&res,bool clip);
HD inline V unit_derivative(V v,V dv){double length=sqrt(dot(v,v));V u=v*(1/length);return (dv-u*dot(u,dv))*(1/length);}
HD inline bool sag_hessian(const double*s,V h,double&xx,double&xy,double&yy){
 if(s[8]==1||s[8]==4){xx=xy=yy=0;return true;}
 double ca=cos(s[9]),sa=sin(s[9]),u=h.x*ca+h.y*sa,q=s[8]==3?u*u:h.x*h.x+h.y*h.y,c=s[1]==0?0:1/s[1],D=(1+s[3])*c*c,disc=1-D*q;
 if(disc<=0)return false;
 double first=c/(2*sqrt(disc)),second=c*D/(4*pow(disc,1.5)),power=1;
 if(s[8]==2)for(int k=0;k<ASPHERE_TERMS;k++){second+=(k+2)*(k+1)*s[coefficient_slot(k)]*power;first+=(k+2)*s[coefficient_slot(k)]*power*q;power*=q;}
 if(s[8]==3){double a=2*first+4*u*u*second;xx=a*ca*ca;xy=a*ca*sa;yy=a*sa*sa;}
 else{xx=2*first+4*h.x*h.x*second;xy=4*h.x*h.y*second;yy=2*first+4*h.y*h.y*second;}
 return isfinite(xx)&&isfinite(xy)&&isfinite(yy);
}
HD inline bool differential_trace(const double*s,int first,int end,int increment,DV o,DV d,DV&point_out,bool clip=false){
 for(int i=first;i!=end;i+=increment){
  const double*a=s+SURFACE_STRIDE*i;V point_world,n;double t;
  if(hit_status(a,o.v,d.v,point_world,n,t,clip))return false;
  V h=inverse_rotate(a,point_world-vertex(a)),ld=inverse_rotate(a,d.v);double gx,gy,xx,xy,yy;
  if(!sag_gradient(a,h.x,h.y,gx,gy)||!sag_hessian(a,h,xx,xy,yy))return false;
  V g={-gx,-gy,1};double denominator=dot(g,ld);if(fabs(denominator)<1e-13)return false;
  DV p={point_world,{0,0,0},{0,0,0}},normal={n,{0,0,0},{0,0,0}};
  V os[2]={o.a,o.b},ds[2]={d.a,d.b};V*ps[2]={&p.a,&p.b},*ns[2]={&normal.a,&normal.b};
  for(int j=0;j<2;j++){
   V dh=inverse_rotate(a,os[j]+ds[j]*t);double dt=-dot(g,dh)/denominator;
   *ps[j]=os[j]+ds[j]*t+d.v*dt;V dp=inverse_rotate(a,*ps[j]);
   *ns[j]=rotate(a,unit_derivative(g,{-xx*dp.x-xy*dp.y,-xy*dp.x-yy*dp.y,0}));
  }
  if(a[8]!=4){
   if(dot(d.v,normal.v)>0){normal.v=normal.v*(-1);normal.a=normal.a*(-1);normal.b=normal.b*(-1);}
   double eta=(increment>0?a[10]/a[11]:a[11]/a[10]),ci=-dot(d.v,normal.v),k=1-eta*eta*(1-ci*ci);
   if(k<=1e-15)return false;double ct=sqrt(k),f=eta*ci-ct;V next=d.v*eta+normal.v*f;
   V nd[2]={normal.a,normal.b};V*dd[2]={&d.a,&d.b};
   for(int j=0;j<2;j++){double dc=-dot(ds[j],normal.v)-dot(d.v,nd[j]);V dv=ds[j]*eta+nd[j]*f+normal.v*(eta*dc-eta*eta*ci*dc/ct);*dd[j]=unit_derivative(next,dv);}
   d.v=unit(next);
  }o=p;
 }point_out=o;return true;
}
HD inline bool reverse_jacobian(const double*s,int count,int stop,V source,V slopes,V target,V&res,double*J,bool clip=false){
 DV d={unit(slopes),unit_derivative(slopes,{1,0,0}),unit_derivative(slopes,{0,1,0})},o={source,{0,0,0},{0,0,0}},p;
 if(!differential_trace(s,count-1,stop-1,-1,o,d,p,clip))return false;
 const double*a=s+stop*SURFACE_STRIDE;V local=inverse_rotate(a,p.v-vertex(a)),dx=inverse_rotate(a,p.a),dy=inverse_rotate(a,p.b);
 res={local.x-target.x,local.y-target.y,0};J[0]=dx.x;J[1]=dy.x;J[2]=dx.y;J[3]=dy.y;return true;
}
HD inline bool forward_jacobian(const double*s,int stop,V origin,V source,bool infinite,V target,V&res,double*J,bool clip=false){
 DV o={origin,{1,0,0},{0,1,0}},d;
 if(infinite)d={unit(source),{0,0,0},{0,0,0}};
 else{V v=origin-source;d={unit(v),unit_derivative(v,{1,0,0}),unit_derivative(v,{0,1,0})};}
 DV p;if(!differential_trace(s,0,stop+1,1,o,d,p,clip))return false;
 const double*a=s+stop*SURFACE_STRIDE;V local=inverse_rotate(a,p.v-vertex(a)),dx=inverse_rotate(a,p.a),dy=inverse_rotate(a,p.b);
 res={local.x-target.x,local.y-target.y,0};J[0]=dx.x;J[1]=dy.x;J[2]=dx.y;J[3]=dy.y;return true;
}
HD inline V damped_step(V r,const double*J,double damping,double radius){
 double sx=fmax(hypot(J[0],J[2]),1e-12),sy=fmax(hypot(J[1],J[3]),1e-12);
 double a=J[0]/sx,c=J[2]/sx,b=J[1]/sy,d=J[3]/sy;
 double aa=a*a+c*c+damping,bb=a*b+c*d,dd=b*b+d*d+damping,det=aa*dd-bb*bb;
 if(det<=1e-30)return {0,0,0};double rx=a*r.x+c*r.y,ry=b*r.x+d*r.y;
 V step={(dd*rx-bb*ry)/det/sx,(aa*ry-bb*rx)/det/sy,0};double length=sqrt(dot(step,step));return step*(length>radius?radius/length:1);
}
HD inline int reverse_trust_seed(const double*s,int count,int stop,V source,V target,V seed,V&direction,bool clip=false){
 if(fabs(seed.z)<1e-14)return 10;V slopes=seed*(-1/seed.z),res;double damping=1e-6,radius=.25;
 for(int iteration=0;iteration<48;iteration++){
  double J[4];if(!reverse_jacobian(s,count,stop,source,slopes,target,res,J,clip))return 10;
  if(dot(res,res)<1e-16){V check;if(!reverse_residual(s,count,stop,source,slopes,target,check,nullptr,clip)||dot(check,check)>=1e-16)return 10;direction=unit(slopes);return 0;}
  bool accepted=false;
  for(int trial=0;trial<12;trial++){V step=damped_step(res,J,damping,radius),next=slopes-step,r;
   if(reverse_residual(s,count,stop,source,next,target,r,nullptr,clip)&&dot(r,r)<dot(res,res)){slopes=next;damping=fmax(1e-12,damping*.2);radius=fmin(2.,radius*1.5);accepted=true;break;}
   damping*=10;radius*=.5;
  }if(!accepted)return 10;
}return 10;
}
HD inline int forward_trust_seed(const double*s,int stop,V source,bool infinite,V target,V seed,V&origin,bool clip=false){
 origin=seed;V res;double damping=1e-6,radius=10.;
 for(int iteration=0;iteration<48;iteration++){
  double J[4];if(!forward_jacobian(s,stop,origin,source,infinite,target,res,J,clip))return 10;
  if(dot(res,res)<1e-16){V check;if(!aim_residual(s,stop,origin,source,infinite,target,check,clip)||dot(check,check)>=1e-16)return 10;return 0;}
  bool accepted=false;
  for(int trial=0;trial<12;trial++){V step=damped_step(res,J,damping,radius),next=origin-step,r;
   if(aim_residual(s,stop,next,source,infinite,target,r,clip)&&dot(r,r)<dot(res,res)){origin=next;damping=fmax(1e-12,damping*.2);radius=fmin(100.,radius*1.5);accepted=true;break;}
   damping*=10;radius*=.5;
  }if(!accepted)return 10;
 }return 10;
}
