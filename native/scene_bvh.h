#pragma once
#include <numeric>
#include <vector>
struct SceneBVH {
 struct Node {V lo,hi;int left=-1,right=-1,begin=0,end=0;};
 std::vector<double> triangles;std::vector<int> ids;std::vector<Node> nodes;
 V point_at(int id,int v)const{const double*p=triangles.data()+9*id+3*v;return {p[0],p[1],p[2]};}
 static double component(V v,int a){return a==0?v.x:a==1?v.y:v.z;}
 static double area(V lo,V hi){V d=hi-lo;return 2*(d.x*d.y+d.x*d.z+d.y*d.z);}
 void bounds(int begin,int end,V&lo,V&hi)const{
  lo={INFINITY,INFINITY,INFINITY};hi={-INFINITY,-INFINITY,-INFINITY};
  for(int j=begin;j<end;j++)for(int k=0;k<3;k++){V p=point_at(ids[j],k);lo={fmin(lo.x,p.x),fmin(lo.y,p.y),fmin(lo.z,p.z)};hi={fmax(hi.x,p.x),fmax(hi.y,p.y),fmax(hi.z,p.z)};}
  lo={nextafter(lo.x,-INFINITY),nextafter(lo.y,-INFINITY),nextafter(lo.z,-INFINITY)};hi={nextafter(hi.x,INFINITY),nextafter(hi.y,INFINITY),nextafter(hi.z,INFINITY)};
 }
 double center(int id,int axis)const{return (component(point_at(id,0),axis)+component(point_at(id,1),axis)+component(point_at(id,2),axis))/3;}
 int build(int begin,int end,int depth){
  int index=(int)nodes.size();nodes.push_back({});Node node;node.begin=begin;node.end=end;bounds(begin,end,node.lo,node.hi);
  if(end-begin>8&&depth<60){
   V d=node.hi-node.lo;int axis=d.x>=d.y&&d.x>=d.z?0:d.y>=d.z?1:2;int middle=(begin+end)/2;
   std::nth_element(ids.begin()+begin,ids.begin()+middle,ids.begin()+end,[&](int a,int b){return center(a,axis)<center(b,axis);});
   node.left=build(begin,middle,depth+1);node.right=build(middle,end,depth+1);
  }nodes[index]=node;return index;
 }
 explicit SceneBVH(Array vertices){auto v=vertices.request();if(v.ndim!=3||v.shape[1]!=3||v.shape[2]!=3||v.shape[0]<1||v.shape[0]>INT_MAX/9)throw py::value_error("Invalid BVH triangles");
  const double*data=(double*)v.ptr;for(py::ssize_t i=0;i<v.size;i++)if(!isfinite(data[i]))throw py::value_error("Non-finite triangle");
  triangles.assign(data,data+v.size);ids.resize(v.shape[0]);std::iota(ids.begin(),ids.end(),0);nodes.reserve(ids.size()*2);{py::gil_scoped_release release;build(0,(int)ids.size(),0);}
 }
 static bool box(const Node&n,V o,V d,double best){
  double lo=1e-6,hi=best;
  for(int a=0;a<3;a++){double origin=component(o,a),direction=component(d,a),lower=component(n.lo,a),upper=component(n.hi,a);
   if(direction==0){if(origin<lower||origin>upper)return false;continue;}
   double x=(lower-origin)/direction,y=(upper-origin)/direction;lo=fmax(lo,nextafter(fmin(x,y),-INFINITY));hi=fmin(hi,nextafter(fmax(x,y),INFINITY));if(lo>hi)return false;
  }return true;
 }
 bool triangle(int id,V origin,V direction,double&distance,double&u,double&v)const{
  // Dominant-axis shear makes shared-edge tests watertight in FP64.
  int z=fabs(direction.x)>=fabs(direction.y)&&fabs(direction.x)>=fabs(direction.z)?0:fabs(direction.y)>=fabs(direction.z)?1:2;
  int x=(z+1)%3,y=(x+1)%3;if(component(direction,z)<0)std::swap(x,y);
  double dz=component(direction,z),sx=component(direction,x)/dz,sy=component(direction,y)/dz;
  V a=point_at(id,0)-origin,b=point_at(id,1)-origin,c=point_at(id,2)-origin;
  double ax=component(a,x)-sx*component(a,z),ay=component(a,y)-sy*component(a,z),bx=component(b,x)-sx*component(b,z),by=component(b,y)-sy*component(b,z),cx=component(c,x)-sx*component(c,z),cy=component(c,y)-sy*component(c,z);
  double A=cx*by-cy*bx,B=ax*cy-ay*cx,C=bx*ay-by*ax;
  if((A<0||B<0||C<0)&&(A>0||B>0||C>0))return false;double det=A+B+C;if(det==0)return false;
  distance=(A*component(a,z)+B*component(b,z)+C*component(c,z))/(det*dz);u=B/det;v=C/det;return isfinite(distance)&&distance>1e-6;
 }
 py::array_t<double> intersect(Array origins,Array directions)const{
  auto o=origins.request(),d=directions.request();if(o.ndim!=2||o.shape[1]!=3||d.ndim!=2||d.shape[0]!=o.shape[0]||d.shape[1]!=3)throw py::value_error("Invalid BVH rays");
  auto*op=(double*)o.ptr,*dp=(double*)d.ptr;for(py::ssize_t i=0;i<o.size;i++)if(!isfinite(op[i])||!isfinite(dp[i]))throw py::value_error("Non-finite BVH ray");
  py::array_t<double> result({o.shape[0],py::ssize_t(4)});double*out=result.mutable_data();
  {py::gil_scoped_release release;
  #pragma omp parallel for if(o.shape[0]>=512) num_threads(preview_threads())
  for(int i=0;i<o.shape[0];i++){
   V origin={op[3*i],op[3*i+1],op[3*i+2]},direction={dp[3*i],dp[3*i+1],dp[3*i+2]};double*r=out+4*i;r[0]=-1;r[1]=INFINITY;r[2]=r[3]=0;
   if(dot(direction,direction)==0)continue;int stack[64],size=1;stack[0]=0;
   while(size){const Node&node=nodes[stack[--size]];if(!box(node,origin,direction,r[1]))continue;
    if(node.left>=0){stack[size++]=node.left;stack[size++]=node.right;continue;}
    for(int j=node.begin;j<node.end;j++){double t,u,v;int id=ids[j];if(triangle(id,origin,direction,t,u,v)&&(t<r[1]||(t==r[1]&&id<r[0]))){r[0]=id;r[1]=t;r[2]=u;r[3]=v;}}
   }
  }}return result;
 }
};
