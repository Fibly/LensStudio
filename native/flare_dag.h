#pragma once
#include <map>
#include <tuple>
#include "flare_state.h"
struct FlareDagPlan {
 struct Node{int parent,surface,reflection,dir,slot,depth;std::vector<int>leaves,descendants;};
 std::vector<int>paths,nodes,leaves,widths,offsets;int count=0,maximum=0,unshared=0;unsigned revision=0;
 bool build(const int*source,int n,int surfaces){
  if(count==surfaces&&paths.size()==(size_t)n*9&&!memcmp(paths.data(),source,paths.size()*sizeof(int)))return true;
  std::vector<Node>tree;std::vector<std::vector<int>>levels;std::map<std::tuple<int,int,bool>,int>lookup;unshared=0;
  for(int path=0;path<n;path++){
   const int*p=source+9*path;int i=0,dir=1,stage=0,parent=-1,depth=0;
   while(i>=0&&i<surfaces&&depth<surfaces*(p[0]+2)+4){
    bool reflected=stage<p[0]&&i==p[stage+1];auto key=std::make_tuple(parent,i,reflected);auto found=lookup.find(key);int id;
    if(found==lookup.end()){
     if((int)levels.size()<=depth)levels.resize(depth+1);id=(int)tree.size();int slot=(int)levels[depth].size();levels[depth].push_back(id);
     tree.push_back({parent,i,reflected?1:0,dir,slot,depth,{},{}});lookup[key]=id;
    }else id=found->second;
    tree[id].descendants.push_back(path);parent=id;unshared++;if(reflected){dir=-dir;stage++;}i+=dir;depth++;
   }
   if(stage!=p[0]||parent<0)return false;tree[parent].leaves.push_back(path);
  }
  paths.assign(source,source+n*9);count=surfaces;nodes.clear();leaves.clear();widths.clear();offsets.clear();maximum=0;
  for(const auto&level:levels){
   offsets.push_back((int)nodes.size()/8);widths.push_back((int)level.size());maximum=std::max(maximum,(int)level.size());
   for(int id:level){const Node&q=tree[id];int parent=q.parent<0?-1:tree[q.parent].slot;
    int terminal=(int)leaves.size();leaves.insert(leaves.end(),q.leaves.begin(),q.leaves.end());int descendants=(int)leaves.size();leaves.insert(leaves.end(),q.descendants.begin(),q.descendants.end());
    nodes.insert(nodes.end(),{parent,q.surface,q.reflection,q.dir,terminal,(int)q.leaves.size(),descendants,(int)q.descendants.size()});}
  }revision++;return true;
 }
};
template<bool Weighted>__global__ void flare_dag_kernel(const double*s,int count,const double*origins,int rays,const double*args,
 const int*nodes,int node_count,const int*leaves,const FlareState<Weighted>*before,FlareState<Weighted>*after,
 const double*barrel,int bcount,const double*models,int layers,int flags,double*out,size_t state_stride=0,size_t out_stride=0,size_t model_stride=0){
 // blockIdx.y selects a wavelength band: its surfaces, launch arguments, level
 // states, results and physical models are offset; the per-ray work is unchanged.
 {size_t band=blockIdx.y;s+=band*count*SURFACE_STRIDE;args+=5*band;before+=band*state_stride;after+=band*state_stride;out+=band*out_stride;if(models)models+=band*model_stride;}
 int i=blockIdx.x*blockDim.x+threadIdx.x;if(i>=rays*node_count)return;int ray=i%rays;const int*n=nodes+8*(i/rays);FlareState<Weighted>state;
 if(n[0]<0){state.geometry.initialize({origins[3*ray],origins[3*ray+1],origins[3*ray+2]},{args[0],args[1],args[2]});if constexpr(Weighted)state.physical.initialize(state.geometry.d);}
 else {
  const auto&parent=before[(size_t)n[0]*rays+ray];
  // An ancestor has already emitted the complete failure record to all of its
  // descendant paths. Propagate only the inactive tag, avoiding full state
  // reads/writes through every remaining interface of a clipped pupil.
  if(parent.geometry.status){after[i].geometry.status=parent.geometry.status;return;}
  state=parent;
 }
 double event[14];if(state.geometry.step(s,n[1],n[3],n[2]!=0,barrel,bcount,Weighted?event:nullptr))
  if constexpr(Weighted)state.physical.event(event,models,models+count*6,flags,args[4]);
 if(state.geometry.status){
  after[i].geometry.status=state.geometry.status;double value[11];state.geometry.finish(args[3],barrel,bcount,value);
  for(int k=0;k<n[7];k++){double*q=out+((size_t)leaves[n[6]+k]*rays+ray)*11;for(int j=0;j<11;j++)q[j]=value[j];}return;
 }
 after[i]=state;
 if(n[5]){
  double value[11];state.geometry.finish(args[3],barrel,bcount,value);
  if constexpr(Weighted){int error=state.physical.finish(value,models+count*6+layers*3,flags);if(error){value[8]=0;value[9]=3;value[10]=-1000-error;}}
  for(int k=0;k<n[5];k++){double*q=out+((size_t)leaves[n[4]+k]*rays+ray)*11;for(int j=0;j<11;j++)q[j]=value[j];}
 }
}
