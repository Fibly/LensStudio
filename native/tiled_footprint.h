#pragma once
// Bounded tile lists, pixel-owned sums, and complete tiny/overflow scatter work.
// Vertices are stored relative to (xmin,ymin): float32 then resolves a sliver
// a few pixels wide, where absolute coordinates near 1000 px would not.
struct FootprintRecord {float ax,ay,bx,by,cx,cy,density;double flux;int xmin,xmax,ymin,ymax,kind;};
constexpr int FOOTPRINT_TILE=8,FOOTPRINT_LIST=1024,FOOTPRINT_SCATTER_BLOCKS=1024;
// Footprints that bypass the tile pass (kinds 2 to 4). Element 0 holds the count.
__device__ inline void scatter_append(int*scatter,int i){scatter[1+atomicAdd(scatter,1)]=i;}
__global__ void footprint_prepare(const double*r,int rays,const int*triangles,const double*areas,int triangles_count,int total,
                                 FootprintRecord*out,int width,int height,double sw,double sh,unsigned long long*stats,int*scatter){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=total)return;
 int triangle=i%triangles_count,path=i/triangles_count;const int*ids=triangles+3*triangle;
 const double*a=r+11*(path*rays+ids[0]),*b=r+11*(path*rays+ids[1]),*c=r+11*(path*rays+ids[2]);
 FootprintRecord f={};if(!a[8]||!b[8]||!c[8]){out[i]=f;return;}
 double ax=(.5-a[0]/sw)*width,ay=(.5+a[1]/sh)*height,bx=(.5-b[0]/sw)*width,by=(.5+b[1]/sh)*height,cx=(.5-c[0]/sw)*width,cy=(.5+c[1]/sh)*height;
 if(!isfinite(ax+ay+bx+by+cx+cy)){out[i]=f;return;}
 double det=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax),energy=areas[triangle]*(a[7]+b[7]+c[7])/3.;
 f.flux=energy*width*height/(sw*sh);
 if(fabs(det)<1e-10){double px=(ax+bx+cx)/3,py=(ay+by+cy)/3;
  if(px>=0&&px<width&&py>=0&&py<height){f.xmin=f.xmax=(int)floor(px);f.ymin=f.ymax=(int)floor(py);f.kind=3;atomicAdd(stats+2,1ull);scatter_append(scatter,i);}out[i]=f;return;}
 double lx=fmin(ax,fmin(bx,cx)),hx=fmax(ax,fmax(bx,cx)),ly=fmin(ay,fmin(by,cy)),hy=fmax(ay,fmax(by,cy));
 if(hx<0||lx>=width||hy<0||ly>=height){out[i]=f;return;}
 f.xmin=(int)floor(fmax(0.,lx));f.xmax=(int)floor(fmin((double)width-1,hx));f.ymin=(int)floor(fmax(0.,ly));f.ymax=(int)floor(fmin((double)height-1,hy));
 f.ax=(float)(ax-f.xmin);f.ay=(float)(ay-f.ymin);f.bx=(float)(bx-f.xmin);f.by=(float)(by-f.ymin);f.cx=(float)(cx-f.xmin);f.cy=(float)(cy-f.ymin);
 // Density from the stored float32 triangle, so its pixel coverages sum back to
 // its flux even for a sliver whose area the rounding changes.
 double stored=((double)f.bx-f.ax)*((double)f.cy-f.ay)-((double)f.by-f.ay)*((double)f.cx-f.ax);
 if(stored==0){double px=(ax+bx+cx)/3,py=(ay+by+cy)/3;
  if(px>=0&&px<width&&py>=0&&py<height){f.xmin=f.xmax=(int)floor(px);f.ymin=f.ymax=(int)floor(py);f.kind=3;atomicAdd(stats+2,1ull);scatter_append(scatter,i);}else f.kind=0;out[i]=f;return;}
 f.density=energy*2/fabs(stored)*width*height/(sw*sh);f.kind=1;
 if(f.xmin==f.xmax&&f.ymin==f.ymax&&ax>=f.xmin&&bx>=f.xmin&&cx>=f.xmin&&ax<=f.xmin+1&&bx<=f.xmin+1&&cx<=f.xmin+1&&ay>=f.ymin&&by>=f.ymin&&cy>=f.ymin&&ay<=f.ymin+1&&by<=f.ymin+1&&cy<=f.ymin+1)f.kind=3;
 else if((long long)(f.xmax-f.xmin+1)*(f.ymax-f.ymin+1)<=4)f.kind=2;
 atomicAdd(stats,1ull);if(f.kind!=1){atomicAdd(stats+1,1ull);scatter_append(scatter,i);}out[i]=f;
}
__device__ inline float footprint_coverage(const FootprintRecord&f,int x,int y){
 return triangle_pixel_area_fast(f.ax,f.ay,f.bx,f.by,f.cx,f.cy,x-f.xmin,y-f.ymin);
}
__device__ inline int footprint_tile_overlap(const FootprintRecord&f,int x,int y,int width,int height){
 x-=f.xmin;y-=f.ymin;float vx[3]={f.ax,f.bx,f.cx},vy[3]={f.ay,f.by,f.cy};float sign=(f.bx-f.ax)*(f.cy-f.ay)-(f.by-f.ay)*(f.cx-f.ax)<0?-1.f:1.f;
 bool inside=true;for(int i=0;i<3;i++){int j=(i+1)%3;float dx=sign*(vx[j]-vx[i]),dy=sign*(vy[j]-vy[i]);float val=dx*(y-vy[i])-dy*(x-vx[i]);if(val+fmaxf(0.f,dx*height)+fmaxf(0.f,-dy*width)<=0)return 0;if(val+fminf(0.f,dx*height)+fminf(0.f,-dy*width)<0)inside=false;}return inside?2:1;
}
__global__ void footprint_bin(FootprintRecord*records,int total,int*counts,int*members,double*constants,int columns,int width,int height,unsigned long long*stats,int*scatter){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=total||records[i].kind!=1)return;FootprintRecord f=records[i];int entries=0;
 for(int y=f.ymin/FOOTPRINT_TILE;y<=f.ymax/FOOTPRINT_TILE;y++)for(int x=f.xmin/FOOTPRINT_TILE;x<=f.xmax/FOOTPRINT_TILE;x++){
  int px=x*FOOTPRINT_TILE,py=y*FOOTPRINT_TILE;int overlap=footprint_tile_overlap(f,px,py,min(FOOTPRINT_TILE,width-px),min(FOOTPRINT_TILE,height-py));if(!overlap)continue;
  int tile=y*columns+x;entries++;
  // A tile wholly inside the footprint receives one constant for all its
  // pixels instead of a list entry each pixel would re-evaluate.
  if(overlap==2){atomicAdd(constants+tile,(double)f.density);continue;}
  int slot=atomicAdd(counts+tile,1);
  if(slot<FOOTPRINT_LIST)members[(size_t)tile*FOOTPRINT_LIST+slot]=i;
  else {
   // Ignore partial tile entries and scatter this complete footprint once;
   // withdraw the constants it already added so no energy is counted twice.
   records[i].kind=4;scatter_append(scatter,i);atomicAdd(stats+3,1ull);atomicAdd(stats+4,(unsigned long long)entries);
   for(int yy=f.ymin/FOOTPRINT_TILE;yy<=y;yy++)for(int xx=f.xmin/FOOTPRINT_TILE;xx<=f.xmax/FOOTPRINT_TILE;xx++){
    if(yy==y&&xx>=x)break;int qx=xx*FOOTPRINT_TILE,qy=yy*FOOTPRINT_TILE;
    if(footprint_tile_overlap(f,qx,qy,min(FOOTPRINT_TILE,width-qx),min(FOOTPRINT_TILE,height-qy))==2)atomicAdd(constants+yy*columns+xx,-(double)f.density);
   }
   return;
  }
 }
 atomicAdd(stats+4,(unsigned long long)entries);
}
__global__ void footprint_scatter(const FootprintRecord*records,const int*scatter,float*out,int width,double red,double green,double blue){
 // A fixed grid strides over the compacted list instead of one block per footprint.
 int listed=scatter[0];
 for(int item=blockIdx.x;item<listed;item+=gridDim.x){
  const FootprintRecord f=records[scatter[1+item]];
  if(f.kind==3){if(!threadIdx.x){size_t p=3ull*(f.ymin*width+f.xmin);if(red)atomicAdd(out+p,(float)(f.flux*red));if(green)atomicAdd(out+p+1,(float)(f.flux*green));if(blue)atomicAdd(out+p+2,(float)(f.flux*blue));}continue;}
  int extent=f.xmax-f.xmin+1;
  for(int pixel=threadIdx.x;pixel<extent*(f.ymax-f.ymin+1);pixel+=blockDim.x){int x=f.xmin+pixel%extent,y=f.ymin+pixel/extent;float value=f.density*footprint_coverage(f,x,y);
   if(value){size_t p=3ull*(y*width+x);if(red)atomicAdd(out+p,(float)(value*red));if(green)atomicAdd(out+p+1,(float)(value*green));if(blue)atomicAdd(out+p+2,(float)(value*blue));}}
 }
}
__global__ void footprint_tiles(const FootprintRecord*records,const int*counts,const int*members,const double*constants,float*out,int columns,int width,int height,double red,double green,double blue){
 int tile=blockIdx.x,thread=threadIdx.x,x=(tile%columns)*FOOTPRINT_TILE+thread%FOOTPRINT_TILE,y=(tile/columns)*FOOTPRINT_TILE+thread/FOOTPRINT_TILE;
 bool valid=x<width&&y<height;double sum=constants[tile];int count=min(counts[tile],FOOTPRINT_LIST);__shared__ FootprintRecord chunk[32];
 for(int begin=0;begin<count;begin+=32){int n=min(32,count-begin);if(thread<n)chunk[thread]=records[members[(size_t)tile*FOOTPRINT_LIST+begin+thread]];__syncthreads();
  if(valid)for(int k=0;k<n;k++){const FootprintRecord&f=chunk[k];if(f.kind!=1||x<f.xmin||x>f.xmax||y<f.ymin||y>f.ymax)continue;sum+=(double)(f.density*footprint_coverage(f,x,y));}__syncthreads();}
 if(valid&&sum){size_t p=3ull*(y*width+x);if(red)out[p]+=(float)(sum*red);if(green)out[p+1]+=(float)(sum*green);if(blue)out[p+2]+=(float)(sum*blue);}
}
