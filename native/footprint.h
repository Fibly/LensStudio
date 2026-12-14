#pragma once
#include <cmath>
#include <algorithm>

// Clip the launch barycentric simplex by a rectangle in its affine sensor map.
// Integrate the linear, nonnegative transport power over that preimage. The
// result is twice the simplex integral, hence mean power for an unclipped map.
// This remains defined for line and point images without an inverse Jacobian.
HD inline double triangle_box_launch_power(double ax,double ay,double bx,double by,double cx,double cy,
                                          double left,double right,double bottom,double top,
                                          double pa,double pb,double pc){
 double u[12]={0,1,0},v[12]={0,0,1},p[12]={pa,pb,pc},nu[12],nv[12],np[12];int count=3;
 for(int side=0;side<4&&count;side++){
  bool horizontal=side<2,upper=side%2;double origin=horizontal?ax:ay;
  double du=(horizontal?bx:by)-origin,dv=(horizontal?cx:cy)-origin;
  double bound=side==0?left:side==1?right:side==2?bottom:top;int output=0;
  for(int i=0;i<count;i++){int j=(i+1)%count;
   double a=origin+du*u[i]+dv*v[i],b=origin+du*u[j]+dv*v[j];
   bool ia=upper?a<=bound:a>=bound,ib=upper?b<=bound:b>=bound;
   if(ia){nu[output]=u[i];nv[output]=v[i];np[output++]=p[i];}
   if(ia!=ib){double t=(bound-a)/(b-a);nu[output]=u[i]+t*(u[j]-u[i]);nv[output]=v[i]+t*(v[j]-v[i]);np[output++]=(1-t)*p[i]+t*p[j];}
  }
  count=output;for(int i=0;i<count;i++){u[i]=nu[i];v[i]=nv[i];p[i]=np[i];}
 }
 double integral=0;for(int i=1;i+1<count;i++){
  double twice_area=fabs((u[i]-u[0])*(v[i+1]-v[0])-(u[i+1]-u[0])*(v[i]-v[0]));
  integral+=twice_area*(p[0]+p[i]+p[i+1])/3.;
 }
 return integral;
}
// Texture: bilinear RGB radiance on a texel grid (w x h texel centres, FP64), addressed by
// texel coordinates s = A * launch + b (affine in launch coordinates), and a constant radiance
// outside [0, w-1] x [0, h-1] (the chart surround). Nonnegative values.
// prefix (optional): per texel row r and column i in [0, w], six doubles: the compensated
// sums over k < i of T[r][k] and of k T[r][k] (RGB each); see launch_texture_prefix.
struct LaunchTexture{const double*rgb;int w,h;double a00,a01,a10,a11,b0,b1;double outside[3];const double*prefix=nullptr;};
inline void launch_texture_prefix(const double*rgb,int w,int h,double*prefix){
 for(int r=0;r<h;r++){double sum[6]={0,0,0,0,0,0},carry[6]={0,0,0,0,0,0};double*row=prefix+(size_t)r*(w+1)*6;
  for(int i=0;i<=w;i++){for(int k=0;k<6;k++)row[6*i+k]=sum[k]+carry[k];
   if(i==w)break;
   for(int k=0;k<6;k++){double v=rgb[3*((size_t)r*w+i)+k%3]*(k<3?1.:(double)i),next=sum[k]+v;
    carry[k]+=fabs(sum[k])>=fabs(v)?(sum[k]-next)+v:(v-next)+sum[k];sum[k]=next;}}}
}
// Exact RGB integral of L(s(launch)) times the linear power over the launch preimage of a
// pixel rectangle, with the same normalization as triangle_box_launch_power (twice the
// simplex integral). The simplex is clipped by the pixel preimage, then by each texel cell
// (and the texture rectangle) in texel coordinates; on each piece L is bilinear and P linear,
// a cubic integrated exactly by a degree-5 seven-point triangle rule.
HD inline void triangle_box_launch_texture(double ax,double ay,double bx,double by,double cx,double cy,
                                           double left,double right,double bottom,double top,
                                           double pa,double pb,double pc,const double*la,const double*lb,const double*lc,
                                           const LaunchTexture&t,double*out){
 out[0]=out[1]=out[2]=0;
 double u[16]={0,1,0},v[16]={0,0,1},p[16]={pa,pb,pc},nu[16],nv[16],np[16];int count=3;
 for(int side=0;side<4&&count;side++){
  bool horizontal=side<2,upper=side%2;double origin=horizontal?ax:ay;
  double du=(horizontal?bx:by)-origin,dv=(horizontal?cx:cy)-origin;
  double bound=side==0?left:side==1?right:side==2?bottom:top;int output=0;
  for(int i=0;i<count;i++){int j=(i+1)%count;
   double a=origin+du*u[i]+dv*v[i],b=origin+du*u[j]+dv*v[j];
   bool ia=upper?a<=bound:a>=bound,ib=upper?b<=bound:b>=bound;
   if(ia){nu[output]=u[i];nv[output]=v[i];np[output++]=p[i];}
   if(ia!=ib){double f=(bound-a)/(b-a);nu[output]=u[i]+f*(u[j]-u[i]);nv[output]=v[i]+f*(v[j]-v[i]);np[output++]=(1-f)*p[i]+f*p[j];}
  }
  count=output;for(int i=0;i<count;i++){u[i]=nu[i];v[i]=nv[i];p[i]=np[i];}
 }
 if(count<3)return;
 // Texel space: s = A launch + b is affine in the barycentric (u, v); P is linear there too.
 double sa[2]={t.a00*la[0]+t.a01*la[1]+t.b0,t.a10*la[0]+t.a11*la[1]+t.b1};
 double sb[2]={t.a00*lb[0]+t.a01*lb[1]+t.b0,t.a10*lb[0]+t.a11*lb[1]+t.b1};
 double sc[2]={t.a00*lc[0]+t.a01*lc[1]+t.b0,t.a10*lc[0]+t.a11*lc[1]+t.b1};
 double e1x=sb[0]-sa[0],e1y=sb[1]-sa[1],e2x=sc[0]-sa[0],e2y=sc[1]-sa[1],det=e1x*e2y-e1y*e2x;
 if(!(fabs(det)>0)||!isfinite(det))return;
 const double norm=1/fabs(det);  // twice the simplex integral = 2 int ds / |det|; fans carry the 2
 double X[24],Y[24],P[24];
 for(int i=0;i<count;i++){X[i]=sa[0]+e1x*u[i]+e2x*v[i];Y[i]=sa[1]+e1y*u[i]+e2y*v[i];P[i]=p[i];}
 // Degree-5 seven-point rule on the reference triangle (weights sum to 1).
 const double r1=(6-sqrt(15.))/21,r2=(6+sqrt(15.))/21,w1=(155-sqrt(15.))/1200,w2=(155+sqrt(15.))/1200;
 const double qa[7]={1./3,r1,1-2*r1,r1,r2,1-2*r2,r2},qb[7]={1./3,r1,r1,1-2*r1,r2,r2,1-2*r2},qw[7]={9./40,w1,w1,w1,w2,w2,w2};
 const double W=t.w-1,H=t.h-1,inf=1e300;
 // Clip (x, y, p) to lo <= coordinate k <= hi; new vertices take the bound exactly.
 auto clip=[](double*x,double*y,double*q,int n,int k,double lo,double hi)->int{
  double cx[24],cy[24],cq[24];
  for(int side=0;side<2&&n;side++){bool upper=side==1;double bound=upper?hi:lo;if(!isfinite(bound))continue;int m=0;
   for(int i=0;i<n;i++){int j=(i+1)%n;double a=k?y[i]:x[i],b=k?y[j]:x[j];
    bool ia=upper?a<=bound:a>=bound,ib=upper?b<=bound:b>=bound;
    if(ia){cx[m]=x[i];cy[m]=y[i];cq[m++]=q[i];}
    if(ia!=ib){double f=(bound-a)/(b-a);cx[m]=x[i]+f*(x[j]-x[i]);cy[m]=y[i]+f*(y[j]-y[i]);cq[m]=q[i]+f*(q[j]-q[i]);
     if(k)cy[m]=bound;else cx[m]=bound;m++;}}
   n=m;for(int i=0;i<n;i++){x[i]=cx[i];y[i]=cy[i];q[i]=cq[i];}}
  return n;};
 // Exact integral over a polygon of the bilinear cell (ci, cj) or the constant surround (ci < 0).
 auto integrate=[&](const double*x,const double*y,const double*q,int n,int ci,int cj){
  for(int f=1;f+1<n;f++){
   double twice=fabs((x[f]-x[0])*(y[f+1]-y[0])-(x[f+1]-x[0])*(y[f]-y[0]));if(!(twice>0))continue;
   for(int k=0;k<7;k++){double g0=1-qa[k]-qb[k];
    double xx=g0*x[0]+qa[k]*x[f]+qb[k]*x[f+1],yy=g0*y[0]+qa[k]*y[f]+qb[k]*y[f+1],pp=g0*q[0]+qa[k]*q[f]+qb[k]*q[f+1];
    double weight=qw[k]*twice*norm*pp;
    if(ci<0){for(int c=0;c<3;c++)out[c]+=weight*t.outside[c];continue;}
    double fx=xx-ci,fy=yy-cj;const double*t00=t.rgb+3*((size_t)cj*t.w+ci),*t10=t00+3,*t01=t00+3*(size_t)t.w,*t11=t01+3;
    for(int c=0;c<3;c++)out[c]+=weight*((t00[c]*(1-fx)+t10[c]*fx)*(1-fy)+(t01[c]*(1-fx)+t11[c]*fx)*fy);}}
 };
 auto region=[&](double x0,double x1,double y0,double y1,int ci,int cj,const double*x,const double*y,const double*q,int n){
  double cx[24],cy[24],cq[24];for(int i=0;i<n;i++){cx[i]=x[i];cy[i]=y[i];cq[i]=q[i];}
  n=clip(cx,cy,cq,n,0,x0,x1);n=clip(cx,cy,cq,n,1,y0,y1);if(n>=3)integrate(cx,cy,cq,n,ci,cj);};
 double lo[2]={inf,inf},hi[2]={-inf,-inf};
 for(int i=0;i<count;i++){lo[0]=fmin(lo[0],X[i]);hi[0]=fmax(hi[0],X[i]);lo[1]=fmin(lo[1],Y[i]);hi[1]=fmax(hi[1],Y[i]);}
 if(t.outside[0]>0||t.outside[1]>0||t.outside[2]>0){
  if(lo[0]<0)region(-inf,0,-inf,inf,-1,-1,X,Y,P,count);
  if(hi[0]>W)region(W,inf,-inf,inf,-1,-1,X,Y,P,count);
  if(lo[1]<0&&hi[0]>0&&lo[0]<W)region(0,W,-inf,0,-1,-1,X,Y,P,count);
  if(hi[1]>H&&hi[0]>0&&lo[0]<W)region(0,W,H,inf,-1,-1,X,Y,P,count);
 }
 // Inside the texel square, row by row: full cells of a row as one run from the prefix
 // moments, the cells at the run's ends clipped exactly.
 double QX[24],QY[24],QP[24];for(int i=0;i<count;i++){QX[i]=X[i];QY[i]=Y[i];QP[i]=P[i];}
 int nq=clip(QX,QY,QP,count,0,0.,W);nq=clip(QX,QY,QP,nq,1,0.,H);if(nq<3)return;
 // P = alpha + beta x + gamma y over the whole launch triangle.
 double dp1=pb-pa,dp2=pc-pa,beta=(dp1*e2y-dp2*e1y)/det,gamma=(e1x*dp2-e2x*dp1)/det,alpha=pa-beta*sa[0]-gamma*sa[1];
 double ylo=inf,yhi=-inf;for(int i=0;i<nq;i++){ylo=fmin(ylo,QY[i]);yhi=fmax(yhi,QY[i]);}
 int j0=(int)fmax(0.,floor(ylo)),j1=(int)fmin((double)t.h-2,ceil(yhi)-1);
 for(int j=j0;j<=j1;j++){
  double RX[24],RY[24],RP[24];for(int i=0;i<nq;i++){RX[i]=QX[i];RY[i]=QY[i];RP[i]=QP[i];}
  int nr=clip(RX,RY,RP,nq,1,(double)j,j+1.);if(nr<3)continue;
  double xlo=inf,xhi=-inf,b0lo=inf,b0hi=-inf,b1lo=inf,b1hi=-inf;
  for(int i=0;i<nr;i++){xlo=fmin(xlo,RX[i]);xhi=fmax(xhi,RX[i]);
   if(RY[i]==j){b0lo=fmin(b0lo,RX[i]);b0hi=fmax(b0hi,RX[i]);}
   if(RY[i]==j+1.){b1lo=fmin(b1lo,RX[i]);b1hi=fmax(b1hi,RX[i]);}}
  int c0=(int)fmax(0.,floor(xlo)),c1=(int)fmin((double)t.w-2,ceil(xhi)-1);
  int a=c1+1,b=c1+1;  // full run [a, b)
  if(t.prefix&&b0lo<=b0hi&&b1lo<=b1hi){a=(int)fmax((double)c0,ceil(fmax(b0lo,b1lo)));b=(int)fmin(c1+1.,floor(fmin(b0hi,b1hi)));
   if(b-a<4){a=c1+1;b=c1+1;}}
  for(int i=c0;i<=c1;i++){if(i==a){i=b-1;continue;}
   double CX[24],CY[24],CP[24];for(int k=0;k<nr;k++){CX[k]=RX[k];CY[k]=RY[k];CP[k]=RP[k];}
   int nc=clip(CX,CY,CP,nr,0,(double)i,i+1.);if(nc>=3)integrate(CX,CY,CP,nc,i,j);}
  if(b>a){
   const double*r0=t.prefix+(size_t)j*(t.w+1)*6,*r1=r0+(size_t)(t.w+1)*6;
   for(int c=0;c<3;c++){
    auto S=[&](const double*row,int from,int to){return row[6*to+c]-row[6*from+c];};
    auto Q=[&](const double*row,int from,int to){return row[6*to+3+c]-row[6*from+3+c];};
    double s0=S(r0,a,b),s0n=S(r0,a+1,b+1),s1=S(r1,a,b),s1n=S(r1,a+1,b+1);
    double m0=(s0+s0n+s1+s1n)/4,mx=(s0+s1)/12+(s0n+s1n)/6,my=(s0+s0n)/12+(s1+s1n)/6;
    double im0=(Q(r0,a,b)+Q(r0,a+1,b+1)-s0n+Q(r1,a,b)+Q(r1,a+1,b+1)-s1n)/4;
    out[c]+=2*norm*(alpha*m0+beta*(im0+mx)+gamma*(j*m0+my));}
  }
 }
}
HD inline double triangle_box_launch_fraction(double ax,double ay,double bx,double by,double cx,double cy,
                                              double left,double right,double bottom,double top){
 return fmin(1.,triangle_box_launch_power(ax,ay,bx,by,cx,cy,left,right,bottom,top,1.,1.,1.));
}

HD inline double triangle_boundary_area(double ax,double ay,double bx,double by,double cx,double cy,int x,int y){
 double polygon[16]={ax-x,ay-y,bx-x,by-y,cx-x,cy-y},next[16];int count=3;
 for(int side=0;side<4&&count;side++){
   int axis=side/2;double bound=(side%2)?1.:0.;int output=0;
   for(int i=0;i<count;i++){
     int j=(i+1)%count;double a=polygon[2*i+axis],b=polygon[2*j+axis];
     bool ia=(side%2)?a<=bound:a>=bound,ib=(side%2)?b<=bound:b>=bound;
     if(ia){next[2*output]=polygon[2*i];next[2*output+1]=polygon[2*i+1];output++;}
     if(ia!=ib){double t=(bound-a)/(b-a);next[2*output]=polygon[2*i]+t*(polygon[2*j]-polygon[2*i]);next[2*output+1]=polygon[2*i+1]+t*(polygon[2*j+1]-polygon[2*i+1]);output++;}
   }
   count=output;for(int i=0;i<2*count;i++)polygon[i]=next[i];
 }
 double area=0;for(int i=0;i<count;i++){int j=(i+1)%count;area+=polygon[2*i]*polygon[2*j+1]-polygon[2*i+1]*polygon[2*j];}
 return fmin(1.,fabs(area)*.5);
}

HD inline double triangle_pixel_area(double ax,double ay,double bx,double by,double cx,double cy,int x,int y){
 // Most covered pixels are wholly inside or outside. Clip only boundary pixels.
 double orientation=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax),sign=orientation<0?-1.:1.;
 double vx[3]={ax,bx,cx},vy[3]={ay,by,cy};bool inside=true;
 for(int i=0;i<3;i++){
   int j=(i+1)%3;double dx=sign*(vx[j]-vx[i]),dy=sign*(vy[j]-vy[i]);
   double value=dx*(y-vy[i])-dy*(x-vx[i]);
   double low=value+fmin(0.,dx)+fmin(0.,-dy),high=value+fmax(0.,dx)+fmax(0.,-dy);
   if(high<=0.)return 0.;if(low<0.)inside=false;
 }
 if(inside)return 1.;
 return triangle_boundary_area(ax,ay,bx,by,cx,cy,x,y);
}

HD inline float triangle_boundary_area_fast(float ax,float ay,float bx,float by,float cx,float cy,int x,int y){
 float polygon[16]={ax-x,ay-y,bx-x,by-y,cx-x,cy-y},next[16];int count=3;
 for(int side=0;side<4&&count;side++){
   int axis=side/2;float bound=(side%2)?1.f:0.f;int output=0;
   for(int i=0;i<count;i++){
     int j=(i+1)%count;float a=polygon[2*i+axis],b=polygon[2*j+axis];
     bool ia=(side%2)?a<=bound:a>=bound,ib=(side%2)?b<=bound:b>=bound;
     if(ia){next[2*output]=polygon[2*i];next[2*output+1]=polygon[2*i+1];output++;}
     if(ia!=ib){float t=(bound-a)/(b-a);next[2*output]=polygon[2*i]+t*(polygon[2*j]-polygon[2*i]);next[2*output+1]=polygon[2*i+1]+t*(polygon[2*j+1]-polygon[2*i+1]);output++;}
   }
   count=output;for(int i=0;i<2*count;i++)polygon[i]=next[i];
 }
 float area=0;for(int i=0;i<count;i++){int j=(i+1)%count;area+=polygon[2*i]*polygon[2*j+1]-polygon[2*i+1]*polygon[2*j];}
 return fminf(1.f,fabsf(area)*.5f);
}

template<class T>HD inline T clamped_edge_integral(T xa,T ya,T xb,T yb,T r){
 // Signed integral of clamp(y,0,1)-r dx along one edge, with x restricted to
 // [0,1]. By Green's theorem the area of a closed polygon inside the unit
 // square is minus the sum over its edges; the constant r integrates to zero
 // around a closed polygon, and a vertex height for r keeps the terms small.
 T lo=fmax(fmin(xa,xb),T(0)),hi=fmin(fmax(xa,xb),T(1));if(!(hi>lo))return T(0);
 T slope=(yb-ya)/(xb-xa),ylo=(ya-r)+(lo-xa)*slope,yhi=(ya-r)+(hi-xa)*slope;
 T a=fmin(ylo,yhi),b=fmax(ylo,yhi),low=-r,high=T(1)-r,mean;
 if(b>a){
  // Mean of clamp(t,low,high) for t uniform on [a,b], from the parts below,
  // inside and above the clamp; each is exact for an interval wholly in it.
  T ca=fmin(fmax(a,low),high),cb=fmin(fmax(b,low),high);
  mean=((fmin(b,low)-fmin(a,low))*low+(cb-ca)*(cb+ca)*T(.5)+(fmax(b,high)-fmax(a,high))*high)/(b-a);
 }else mean=fmin(fmax(a,low),high);
 T integral=(hi-lo)*mean;return xb>xa?integral:-integral;
}

template<class T>HD inline T triangle_square_area(T ax,T ay,T bx,T by,T cx,T cy){
 // Exact area of a triangle inside the unit square, in registers.
 T r=fmin(fmax(ay,T(0)),T(1));
 T area=clamped_edge_integral(ax,ay,bx,by,r)+clamped_edge_integral(bx,by,cx,cy,r)+clamped_edge_integral(cx,cy,ax,ay,r);
 return fmin(T(1),fabs(area));
}

HD inline float half_plane_square_area(float a,float b,float c){
 // Exact area of {c+a*u+b*v>=0} within the unit square, in registers. The
 // coefficients are normalized so the closed form keeps float precision; a
 // nearly axis-aligned edge uses the one-dimensional form.
 float scale=fmaxf(fabsf(a),fabsf(b));if(scale<=0.f)return c>=0.f?1.f:0.f;
 a/=scale;b/=scale;c/=scale;float small=fminf(fabsf(a),fabsf(b));
 if(small<1.f/64.f){
   if(fabsf(b)>=fabsf(a))return fminf(1.f,fmaxf(0.f,(c+.5f*a+fmaxf(b,0.f))/fabsf(b)));
   return fminf(1.f,fmaxf(0.f,(c+.5f*b+fmaxf(a,0.f))/fabsf(a)));
 }
 float g00=fmaxf(c,0.f),g10=fmaxf(c+a,0.f),g01=fmaxf(c+b,0.f),g11=fmaxf(c+a+b,0.f);
 return fminf(1.f,fmaxf(0.f,.5f*(g11*g11-g10*g10-g01*g01+g00*g00)/(a*b)));
}

HD inline float triangle_pixel_area_fast(float ax,float ay,float bx,float by,float cx,float cy,int x,int y){
 // Most covered pixels are wholly inside or outside. A pixel crossed by one
 // edge uses the closed-form half-plane area; a pixel at a vertex or with
 // several crossing edges uses the closed-form edge integrals.
 float orientation=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax),sign=orientation<0?-1.f:1.f;
 // A thin sliver's coverage is a small difference of large terms that float32
 // cannot resolve, in the edge tests as well as the area: those triangles use
 // FP64 on the same vertices.
 float longest=fmaxf(fmaxf((bx-ax)*(bx-ax)+(by-ay)*(by-ay),(cx-ax)*(cx-ax)+(cy-ay)*(cy-ay)),(cx-bx)*(cx-bx)+(cy-by)*(cy-by));
 if(fabsf(orientation)<longest*(1.f/64.f))
   return (float)triangle_square_area<double>((double)ax-x,(double)ay-y,(double)bx-x,(double)by-y,(double)cx-x,(double)cy-y);
 float vx[3]={ax,bx,cx},vy[3]={ay,by,cy};int crossing=0;float ea=0.f,eb=0.f,ec=0.f;
 #ifdef __CUDACC__
 #pragma unroll
 #endif
 for(int i=0;i<3;i++){
   int j=(i+1)%3;float dx=sign*(vx[j]-vx[i]),dy=sign*(vy[j]-vy[i]);
   float value=dx*(y-vy[i])-dy*(x-vx[i]);
   float low=value+fminf(0.f,dx)+fminf(0.f,-dy),high=value+fmaxf(0.f,dx)+fmaxf(0.f,-dy);
   if(high<=0.f)return 0.f;if(low<0.f){crossing++;ea=-dy;eb=dx;ec=value;}
 }
 if(!crossing)return 1.f;
 if(crossing==1)return half_plane_square_area(ea,eb,ec);
 return triangle_square_area<float>(ax-x,ay-y,bx-x,by-y,cx-x,cy-y);
}

template<class Accum>inline void raster_footprint_cpu(const double*a,const double*b,const double*c,double flux,
                                 const double*color,Accum*out,int width,int height,double sw,double sh,
                                 int row0=0,int row1=1<<30){
 // Writes only rows [row0,row1), so row bands can run in parallel with the
 // same per-pixel summation order as a serial pass.
 if(!a[8]||!b[8]||!c[8]||!std::isfinite(a[0]+a[1]+b[0]+b[1]+c[0]+c[1]))return;
 double ax=(.5-a[0]/sw)*width,ay=(.5+a[1]/sh)*height;
 double bx=(.5-b[0]/sw)*width,by=(.5+b[1]/sh)*height;
 double cx=(.5-c[0]/sw)*width,cy=(.5+c[1]/sh)*height;
 double det=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax);
 double energy=flux*(a[7]+b[7]+c[7])/3.;
 double lowx=std::min({ax,bx,cx}),highx=std::max({ax,bx,cx}),lowy=std::min({ay,by,cy}),highy=std::max({ay,by,cy});if(highx<0||lowx>=width||highy<0||lowy>=height)return;
 int xmin=(int)std::floor(std::max(0.,lowx)),xmax=(int)std::floor(std::min((double)width-1,highx));
 int ymin=(int)std::floor(std::max(0.,lowy)),ymax=(int)std::floor(std::min((double)height-1,highy));
 ymin=std::max(ymin,row0);ymax=std::min(ymax,row1-1);if(ymin>ymax)return;
 if(std::abs(det)<1e-10||a[7]!=b[7]||a[7]!=c[7]){
  for(int y=ymin;y<=ymax;y++)for(int x=xmin;x<=xmax;x++){
   double power=triangle_box_launch_power(ax,ay,bx,by,cx,cy,x,x+1.,y,y+1.,a[7],b[7],c[7]);
   for(int k=0;k<3;k++)out[3*(y*width+x)+k]+=(Accum)(flux*color[k]*power*width*height/(sw*sh));
  }return;
 }
 double density=energy*2/std::abs(det)*width*height/(sw*sh);
 for(int y=ymin;y<=ymax;y++)for(int x=xmin;x<=xmax;x++){
   double coverage=triangle_pixel_area(ax,ay,bx,by,cx,cy,x,y);
   for(int k=0;k<3;k++)out[3*(y*width+x)+k]+=(Accum)(density*color[k]*coverage);
 }
}
