#pragma once
struct FootprintPoint {double x,y,power;};
// Bilinear field-grid cell of one pixel. It is the same for every band, depth
// and pupil ray, so it is computed once per pixel.
struct GridCell {int nodes[4];double weights[4];};
HD inline GridCell grid_cell(int pixel,int width,int height,int fields){
 int fw=fields==825?33:fields==425?25:13,fh=fields==825?25:fields==425?17:9;double x=(pixel%width+.5)*(fw-1)/width,y=(pixel/width+.5)*(fh-1)/height;int ix=(int)floor(x),iy=(int)floor(y);
 int jx=ix<fw-1?ix+1:fw-1,jy=iy<fh-1?iy+1:fh-1;double tx=x-ix,ty=y-iy;
 return {{iy*fw+ix,iy*fw+jx,jy*fw+ix,jy*fw+jx},{(1-tx)*(1-ty),tx*(1-ty),(1-tx)*ty,tx*ty}};
}
HD inline FootprintPoint cell_point(const double*data,const GridCell&cell,int depth,int ray,int depths,int rays,int band,int fields){
 const double*base=data+((size_t)(band*depths+depth)*fields*rays+ray)*3;FootprintPoint point={0,0,0};
 for(int i=0;i<4;i++){const double*p=base+(size_t)cell.nodes[i]*rays*3;double power=p[2]*cell.weights[i];point.x+=p[0]*power;point.y+=p[1]*power;point.power+=power;}
 if(point.power>0){double inverse=1/point.power;point.x*=inverse;point.y*=inverse;}return point;
}
HD inline FootprintPoint grid_point(const double*data,int depth,int ray,int depths,int rays,int band,int pixel,int width,int height,int fields){
 return cell_point(data,grid_cell(pixel,width,height,fields),depth,ray,depths,rays,band,fields);
}
HD inline V fast_grid_pixel(const double*data,const double*colors,int bands,int depths,int rays,const float*chart,int cw,int ch,double physical_width,int scene,int pixel,int width,int height,int fields,double radius=4,double spacing=80,int first_ray=0,int ray_stride=1){
 // Footprint geometry is FP64; the per-pixel cell and the chart scale are hoisted
 // out of the ray loop. Colours are float32, like the chart and the output image,
 // so they are weighted and summed in float32.
 GridCell cell=grid_cell(pixel,width,height,fields);double scale_x=1/physical_width,scale_y=cw/(physical_width*ch);
 float red=0,green=0,blue=0;for(int band=0;band<bands;band++){float band_red=(float)colors[band*3],band_green=(float)colors[band*3+1],band_blue=(float)colors[band*3+2];
 for(int ray=first_ray;ray<rays;ray+=ray_stride){
  FootprintPoint point=cell_point(data,cell,0,ray,depths,rays,band,fields);if(point.power<=0)continue;float cr=.025f,cg=.025f,cb=.025f;
  if(scene==0){double u=point.x*scale_x+.5,v=.5-point.y*scale_y;
   if(u>=0&&u<=1&&v>=0&&v<=1){double x=u*(cw-1),y=v*(ch-1);int ix=(int)x,iy=(int)y,jx=ix<cw-1?ix+1:ix,jy=iy<ch-1?iy+1:iy;
    // The chart position is FP64 geometry; blending its four float32 texels uses
    // float32, the precision of the chart and of the output image.
    float tx=(float)(x-ix),ty=(float)(y-iy);float rgb[3];
    for(int k=0;k<3;k++)rgb[k]=(chart[(iy*cw+ix)*3+k]*(1-tx)+chart[(iy*cw+jx)*3+k]*tx)*(1-ty)+(chart[(jy*cw+ix)*3+k]*(1-tx)+chart[(jy*cw+jx)*3+k]*tx)*ty;cr=rgb[0];cg=rgb[1];cb=rgb[2];}
  }else if(scene==2){V color=disc_grid_color(point.x,point.y,radius,spacing);cr=(float)color.x;cg=(float)color.y;cb=(float)color.z;}
  else{cr=.02f;cg=.03f;cb=.05f;for(int j=0;j<depths;j++){FootprintPoint p=cell_point(data,cell,j,ray,depths,rays,band,fields);if(p.power>0&&fabs(p.x-(j-2)*65)<22&&fabs(p.y)<100){cr=.2f+.15f*j;cg=.7f-.09f*j;cb=.5f;}}}
  float weight=(float)point.power;red+=cr*(weight*band_red);green+=cg*(weight*band_green);blue+=cb*(weight*band_blue);
 }}return V{red,green,blue};
}
