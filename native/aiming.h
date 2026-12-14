#pragma once
// Compact per-target candidates come from independently indexed physical and
// extrapolated charts. Shared CPU/CUDA branch acceptance keeps their semantics.
HD inline void aim_finish_candidates(const double*s,int count,int stop,V source,bool infinite,V target,const double*initial,const V*candidates,int n,double*out){
 V roots[33],transmitted[33];int unique=0,valid=0,mismatched=0;
 for(int j=0;j<n;j++){
  V origin=candidates[j],d=unit(infinite?source:origin-source),physical,residual;
  // Previously accepted roots already prove these duplicate candidates cannot
  // add another branch. Preserve order and tolerance, but avoid retracing them.
  bool duplicate=false;for(int k=0;k<unique;k++)duplicate|=dot(origin-roots[k],origin-roots[k])<1e-14;
  if(duplicate)continue;
  bool cap=physical_stop_residual(s,count,stop,origin,d,false,target,physical),matched=cap&&dot(physical,physical)<1e-16;
  if(!matched&&(!aim_residual(s,stop,origin,source,infinite,target,residual)||dot(residual,residual)>=1e-16))continue;
  roots[unique++]=origin;
  if(cap&&!matched){mismatched++;continue;}
  double ray[9];raytrace_path(s,count,origin,d,NAN,nullptr,0,false,ray);
  if(ray[8])transmitted[valid++]=origin;
 }
 for(int j=0;j<9;j++)out[j]=initial[j];
 if(valid>1){out[7]=12;return;}
 if(valid==1||(unique==1&&!mismatched)){
  V origin=valid?transmitted[0]:roots[0],d=unit(infinite?source:origin-source),res;
  bool physical=physical_stop_residual(s,count,stop,origin,d,false,target,res);
  if(!physical)aim_residual(s,stop,origin,source,infinite,target,res);
  out[0]=origin.x;out[1]=origin.y;out[2]=origin.z;out[3]=d.x;out[4]=d.y;out[5]=d.z;
  out[6]=infinite?dot(origin,d):sqrt(dot(origin-source,origin-source));out[7]=0;out[8]=sqrt(dot(res,res));
 }else out[7]=10;
}

HD inline void aim_forward_candidates(const double*s,int count,int stop,V source,bool infinite,double launch,V target,const double*seeds,int seed_count,double*out){
 double initial[9];aim_ray(s,stop,target.x,target.y,source,infinite,launch,initial);
 V candidates[33];int n=0;if(!initial[7])candidates[n++]={initial[0],initial[1],initial[2]};
 for(int j=0;j<seed_count&&j<32;j++){
  const double*seed=seeds+4*j;if(!isfinite(seed[0])||!isfinite(seed[1])||!isfinite(seed[2]))continue;
  V origin;if(!forward_trust_seed(s,stop,source,infinite,target,{seed[0],seed[1],seed[2]},origin,seed[3]!=0))candidates[n++]=origin;
 }
 aim_finish_candidates(s,count,stop,source,infinite,target,initial,candidates,n,out);
}
