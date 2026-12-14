#pragma once
// Rigid luminous-disc grid in optical coordinates. Rows are the local grid axes.
struct LightGrid {double data[14];};
HD inline V disc_grid_color(double x,double y,double radius,double spacing){
 V color={.003,.004,.008};
 if(radius<=spacing*.5){if(fabs(x/spacing)>3.5||fabs(y/spacing)>2.5)return color;int j=(int)round(x/spacing),k=(int)round(y/spacing);if(j<-3||j>3||k<-2||k>2)return color;double dx=x-j*spacing,dy=y-k*spacing;if(dx*dx+dy*dy<radius*radius)color={12.,11.+j,11.+3*k};return color;}
 for(int j=-3;j<=3;j++)for(int k=-2;k<=2;k++){double dx=x-j*spacing,dy=y-k*spacing;if(dx*dx+dy*dy<radius*radius)color={12.,11.+j,11.+3*k};}return color;
}
HD inline V grid_radiance(V position,V direction,const LightGrid&grid){
 const double*g=grid.data;V offset=position-V{g[9],g[10],g[11]};
 V o={g[0]*offset.x+g[1]*offset.y+g[2]*offset.z,g[3]*offset.x+g[4]*offset.y+g[5]*offset.z,g[6]*offset.x+g[7]*offset.y+g[8]*offset.z};
 V d={g[0]*direction.x+g[1]*direction.y+g[2]*direction.z,g[3]*direction.x+g[4]*direction.y+g[5]*direction.z,g[6]*direction.x+g[7]*direction.y+g[8]*direction.z};
 if(fabs(d.z)<1e-14)return {0,0,0};double t=-o.z/d.z;if(t<=0)return {0,0,0};
 double x=o.x+t*d.x,y=o.y+t*d.y;return disc_grid_color(x,y,g[12],g[13]);
}
