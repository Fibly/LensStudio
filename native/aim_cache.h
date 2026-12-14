// A per-request reachability map. It does not depend on the centre path being
// reachable. Never interpret an exhausted map/solver as geometric blockage.
struct ReachableSeed {V direction,point;bool physical;};
inline std::vector<ReachableSeed> reachable_seeds(const double*s,int count,int stop,V source){
 std::vector<ReachableSeed> seeds;const double*rear=s+(count-1)*SURFACE_STRIDE;
 double radius=rear[2];
 // Imported unbounded apertures are not a useful launch-chart extent. A
 // rotational conic still has its real sag domain; sampling a billion-mm disc
 // otherwise produces only the vertex seed or no finite seeds at all.
 if(rear[8]!=1&&rear[8]!=3&&rear[8]!=4&&rear[1]!=0&&1+rear[3]>0)radius=fmin(radius,fabs(rear[1])/sqrt(1+rear[3]));
 if(radius>=1e8){radius=0;for(int i=stop;i<count;i++){double r=s[i*SURFACE_STRIDE+2];if(r<1e8)radius=fmax(radius,r);}if(radius==0)radius=1000;}
 for(int iy=-32;iy<=32;iy++)for(int ix=-32;ix<=32;ix++){
  double x=radius*ix/32.,y=radius*iy/32.;if(x*x+y*y>radius*radius)continue;
  double z=sag(rear,x,y);if(!isfinite(z))continue;
  V direction=unit(vertex(rear)+rotate(rear,{x,y,z})-source),r;
  for(int mode=0;mode<2;mode++)if(reverse_residual(s,count,stop,source,direction,{0,0,0},r,nullptr,mode!=0))seeds.push_back({direction,r,mode!=0});
 }return seeds;
}
inline int scientific_reverse(const double*s,int count,int stop,V source,V target,const std::vector<ReachableSeed>&seeds,V&direction){
 V candidates[18];int n=0;V initial;
 if(reverse_aim_status(s,count,stop,source,target.x,target.y,initial)==0)candidates[n++]=initial;
 double best[2][8];int indices[2][8];
 for(int m=0;m<2;m++)for(int j=0;j<8;j++){best[m][j]=INFINITY;indices[m][j]=-1;}
 for(size_t i=0;i<seeds.size();i++){int m=seeds[i].physical?1:0;double distance=dot(seeds[i].point-target,seeds[i].point-target);
  for(int j=0;j<8;j++)if(distance<best[m][j]){for(int k=7;k>j;k--){best[m][k]=best[m][k-1];indices[m][k]=indices[m][k-1];}best[m][j]=distance;indices[m][j]=(int)i;break;}
 }
 for(int m=0;m<2;m++)for(int j=0;j<8;j++)if(indices[m][j]>=0){V d;if(!reverse_trust_seed(s,count,stop,source,target,seeds[indices[m][j]].direction,d,m!=0))candidates[n++]=d;}
 V transmitted[18],geometric[18];int valid=0,roots=0,mismatched=0;
 for(int i=0;i<n;i++){
  V residual,physical;bool cap=physical_stop_residual(s,count,stop,source,candidates[i],true,target,physical);
  bool physical_match=cap&&dot(physical,physical)<1e-16;
  if(!physical_match&&(!reverse_residual(s,count,stop,source,candidates[i],target,residual)||dot(residual,residual)>=1e-16))continue;
  bool duplicate=false;for(int j=0;j<roots;j++)duplicate|=dot(candidates[i]-geometric[j],candidates[i]-geometric[j])<1e-16;
  if(duplicate)continue;geometric[roots++]=candidates[i];
  if(cap&&!physical_match){mismatched++;continue;}
  double ray[9],diagnostic[2];raytrace_path(s,count,source,candidates[i],NAN,nullptr,0,true,ray,nullptr,diagnostic,true);
  if(ray[8])transmitted[valid++]=candidates[i];
 }
 if(valid>1)return 12;
 if(valid==1){direction=transmitted[0];return 0;}
 // A geometric solution remains useful for the subsequent physical trace to
 // identify clipping. Multiple clipped roots do not establish impossibility.
 if(roots==1&&!mismatched){direction=geometric[0];return 0;}
 return 10;
}
