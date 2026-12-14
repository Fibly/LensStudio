#pragma once
#include "tiled_footprint.h"
__global__ void footprint_count(const FootprintRecord*records,int total,unsigned long long*counts,int columns,int width,int height){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=total||records[i].kind!=1)return;const auto&f=records[i];
 for(int y=f.ymin/8;y<=f.ymax/8;y++)for(int x=f.xmin/8;x<=f.xmax/8;x++)if(footprint_tile_overlap(f,x*8,y*8,min(8,width-x*8),min(8,height-y*8)))atomicAdd(counts+y*columns+x,1ull);
}
__global__ void footprint_compact(const unsigned long long*counts,const unsigned long long*offsets,int tiles,unsigned*active,int*occupied,int*members,size_t capacity){
 int i=blockIdx.x*blockDim.x+threadIdx.x;
 if(i<tiles&&counts[i]&&offsets[i]+counts[i]<=capacity)occupied[atomicAdd(active,1u)]=i;
 for(size_t k=i;k<capacity;k+=(size_t)gridDim.x*blockDim.x)members[k]=INT_MIN;
}
__global__ void footprint_fill(FootprintRecord*records,int total,const unsigned long long*counts,const unsigned long long*offsets,unsigned long long*cursors,int*members,size_t capacity,int columns,int width,int height,unsigned long long*stats,int*scatter){
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=total||records[i].kind!=1)return;FootprintRecord f=records[i];
 for(int y=f.ymin/8;y<=f.ymax/8;y++)for(int x=f.xmin/8;x<=f.xmax/8;x++){
  if(!footprint_tile_overlap(f,x*8,y*8,min(8,width-x*8),min(8,height-y*8)))continue;
  int tile=y*columns+x;if(offsets[tile]+counts[tile]>capacity){records[i].kind=4;scatter_append(scatter,i);atomicAdd(stats+3,1ull);return;}
 }
 unsigned long long entries=0;
 for(int y=f.ymin/8;y<=f.ymax/8;y++)for(int x=f.xmin/8;x<=f.xmax/8;x++){
  int overlap=footprint_tile_overlap(f,x*8,y*8,min(8,width-x*8),min(8,height-y*8));if(!overlap)continue;int tile=y*columns+x;
  auto slot=offsets[tile]+atomicAdd(cursors+tile,1ull);members[slot]=overlap==2?~i:i;entries++;
 }atomicAdd(stats+4,entries);
}
__global__ void footprint_active_tiles(const FootprintRecord*records,const unsigned long long*counts,const unsigned long long*offsets,const int*members,const unsigned*active,const int*occupied,float*out,int columns,int width,int height,double red,double green,double blue){
 int thread=threadIdx.x;__shared__ FootprintRecord chunk[32];__shared__ bool interior[32];
 for(unsigned work=blockIdx.x;work<*active;work+=gridDim.x){
  int tile=occupied[work],x=(tile%columns)*8+thread%8,y=(tile/columns)*8+thread/8;bool valid=x<width&&y<height;double sum=0.;auto count=counts[tile],offset=offsets[tile];
  for(unsigned long long begin=0;begin<count;begin+=32){int n=(int)min(32ull,count-begin);
   if(thread<n){int id=members[offset+begin+thread];if(id==INT_MIN){chunk[thread].kind=0;interior[thread]=false;}else{interior[thread]=id<0;chunk[thread]=records[id<0?~id:id];}}__syncthreads();
   if(valid)for(int k=0;k<n;k++){const auto&f=chunk[k];if(f.kind!=1||x<f.xmin||x>f.xmax||y<f.ymin||y>f.ymax)continue;sum+=interior[k]?(double)f.density:(double)(f.density*footprint_coverage(f,x,y));}__syncthreads();
  }
  if(valid&&sum){size_t p=3ull*(y*width+x);if(red)out[p]+=(float)(sum*red);if(green)out[p+1]+=(float)(sum*green);if(blue)out[p+2]+=(float)(sum*blue);}
 }
}
