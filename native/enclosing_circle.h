#pragma once
#include <vector>
#include <random>
#include <algorithm>
struct CirclePoint {double x,y;};
inline double circle_distance(CirclePoint a,CirclePoint b){double x=a.x-b.x,y=a.y-b.y;return x*x+y*y;}
inline void smallest_circle(std::vector<CirclePoint> points,CirclePoint&center,double&radius){
 std::mt19937 generator(0);std::shuffle(points.begin(),points.end(),generator);center=points[0];double r2=0;
 auto outside=[&](CirclePoint p){return circle_distance(p,center)>r2+1e-12*std::max(r2,1e-18);};
 for(size_t i=0;i<points.size();i++){CirclePoint a=points[i];if(!outside(a))continue;center=a;r2=0;
  for(size_t j=0;j<i;j++){CirclePoint b=points[j];if(!outside(b))continue;center={(a.x+b.x)/2,(a.y+b.y)/2};r2=circle_distance(a,b)/4;
   for(size_t k=0;k<j;k++){CirclePoint c=points[k];if(!outside(c))continue;double bx=b.x-a.x,by=b.y-a.y,cx=c.x-a.x,cy=c.y-a.y,den=2*(bx*cy-by*cx);
    if(fabs(den)<=1e-15*std::max(bx*bx+by*by+cx*cx+cy*cy,1e-30)){
     CirclePoint u=a,v=b;if(circle_distance(a,c)>circle_distance(u,v)){u=a;v=c;}if(circle_distance(b,c)>circle_distance(u,v)){u=b;v=c;}
     center={(u.x+v.x)/2,(u.y+v.y)/2};r2=circle_distance(u,v)/4;
    }else{double bb=bx*bx+by*by,cc=cx*cx+cy*cy;center={a.x+(bb*cy-cc*by)/den,a.y+(cc*bx-bb*cx)/den};r2=circle_distance(a,center);}
   }
  }
 }
 radius=sqrt(r2);
}
