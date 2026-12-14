#include <cuda_runtime.h>
#include <cuda.h>
#include <optix.h>
#include <optix_stubs.h>
#include <optix_function_table_definition.h>
#include <filesystem>
#include <fstream>
#include <optix_stack_size.h>

// Continuation stack from the compiled program groups, never below the
// previous fixed 4096 bytes.
static unsigned pipeline_stack(OptixProgramGroup*groups,int count,OptixPipeline pipeline){
 OptixStackSizes sizes={};for(int i=0;i<count;i++)if(optixUtilAccumulateStackSizes(groups[i],&sizes,pipeline)!=OPTIX_SUCCESS)return 4096u;
 unsigned traversal=0,state=0,continuation=0;
 if(optixUtilComputeStackSizes(&sizes,1,0,0,&traversal,&state,&continuation)!=OPTIX_SUCCESS)return 4096u;
 return continuation>4096u?continuation:4096u;
}
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
#include <climits>
#include <cmath>
#include "scene_params.h"
#include "optical_layout.generated.h"
#include "owned_handles.h"
#include "optics.h"
static thread_local std::string error;
void ck(cudaError_t e){if(e!=cudaSuccess)throw std::runtime_error(cudaGetErrorString(e));}
void ok(OptixResult e){if(e!=OPTIX_SUCCESS)throw std::runtime_error("OptiX error "+std::to_string(e));}
using Params=SceneParams;
struct alignas(OPTIX_SBT_RECORD_ALIGNMENT) Record {char header[OPTIX_SBT_RECORD_HEADER_SIZE];};
struct Scene {
 cudaStream_t stream=nullptr;
 int faces=0;
 float*chart=nullptr;int cw=0,ch=0;
 OptixDeviceContext context=nullptr;OptixModule module=nullptr;OptixPipeline pipeline=nullptr;OptixProgramGroup raygen=nullptr,miss=nullptr,hit=nullptr;
 void* vertices=nullptr;void* gas=nullptr;void* records=nullptr;void*temporary=nullptr;
 void*origins=nullptr;void*directions=nullptr;void*results=nullptr;void*params=nullptr;size_t ray_capacity=0;
 void*optical_vertices=nullptr;void*colors=nullptr;void*uv=nullptr;void*texture_ids=nullptr;void*texture_meta=nullptr;void*textures=nullptr;CUcontext owner=nullptr;Params host_params={};
 void reserve(int count){
  if(count<0||(size_t)count*10*sizeof(double)>64ull*1024*1024)throw std::runtime_error("Scene query exceeds bounded batch memory");
  if((size_t)count<=ray_capacity)return;
  void*o=nullptr,*d=nullptr,*r=nullptr,*p=nullptr;
  try{ck(cudaMalloc(&o,(size_t)count*3*sizeof(double)));ck(cudaMalloc(&d,(size_t)count*3*sizeof(double)));ck(cudaMalloc(&r,(size_t)count*4*sizeof(double)));ck(cudaMalloc(&p,sizeof(Params)));}
  catch(...){cudaFree(o);cudaFree(d);cudaFree(r);cudaFree(p);throw;}
  cudaFree(origins);cudaFree(directions);cudaFree(results);cudaFree(params);origins=o;directions=d;results=r;params=p;ray_capacity=count;
 }
OptixTraversableHandle handle=0;OptixShaderBindingTable sbt={};
 ~Scene(){if(stream)cudaStreamSynchronize(stream);cudaFree(chart);cudaFree(optical_vertices);cudaFree(colors);cudaFree(uv);cudaFree(texture_ids);cudaFree(texture_meta);cudaFree(textures);cudaFree(origins);cudaFree(directions);cudaFree(results);cudaFree(params);cudaFree(temporary);cudaFree(records);cudaFree(gas);cudaFree(vertices);if(pipeline)optixPipelineDestroy(pipeline);if(raygen)optixProgramGroupDestroy(raygen);if(miss)optixProgramGroupDestroy(miss);if(hit)optixProgramGroupDestroy(hit);if(module)optixModuleDestroy(module);if(context)optixDeviceContextDestroy(context);if(stream)cudaStreamDestroy(stream);}
};
static OwnedHandles<Scene>scenes;
extern "C" __declspec(dllexport) const char* scene_error(){return error.c_str();}
extern "C" __declspec(dllexport) int scene_abi_version(){return OPTICAL_ABI_VERSION;}
extern "C" __declspec(dllexport) void* scene_create(const float*vertices,int count,const char*ptxfile){
 if(count<3||count%3||count>INT_MAX/3||!vertices||!ptxfile){error="Invalid scene input";return nullptr;}
 auto owned=std::make_shared<Scene>();Scene*s=owned.get();try{
 ck(cudaFree(0));s->faces=count/3;ck(cudaStreamCreateWithFlags(&s->stream,cudaStreamNonBlocking));ok(optixInit());CUcontext ctx;cuCtxGetCurrent(&ctx);s->owner=ctx;OptixDeviceContextOptions co={};ok(optixDeviceContextCreate(ctx,&co,&s->context));
 ck(cudaMalloc(&s->vertices,count*3*sizeof(float)));ck(cudaMemcpy(s->vertices,vertices,count*3*sizeof(float),cudaMemcpyHostToDevice));
 CUdeviceptr vp=(CUdeviceptr)s->vertices;unsigned flag=OPTIX_GEOMETRY_FLAG_NONE;OptixBuildInput input={};input.type=OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
 input.triangleArray.vertexBuffers=&vp;input.triangleArray.numVertices=count;input.triangleArray.vertexFormat=OPTIX_VERTEX_FORMAT_FLOAT3;input.triangleArray.vertexStrideInBytes=12;input.triangleArray.flags=&flag;input.triangleArray.numSbtRecords=1;
 OptixAccelBuildOptions ao={};ao.buildFlags=OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;ao.operation=OPTIX_BUILD_OPERATION_BUILD;OptixAccelBufferSizes sizes;ok(optixAccelComputeMemoryUsage(s->context,&ao,&input,1,&sizes));
 size_t available=0,total=0;ck(cudaMemGetInfo(&available,&total));if(sizes.tempSizeInBytes+sizes.outputSizeInBytes>2ull*1024*1024*1024||sizes.tempSizeInBytes+sizes.outputSizeInBytes+64ull*1024*1024>available)throw std::runtime_error("Scene exceeds GPU memory budget; CPU BVH remains available");
 ck(cudaMalloc(&s->temporary,sizes.tempSizeInBytes));ck(cudaMalloc(&s->gas,sizes.outputSizeInBytes));OptixResult build=optixAccelBuild(s->context,s->stream,&ao,&input,1,(CUdeviceptr)s->temporary,sizes.tempSizeInBytes,(CUdeviceptr)s->gas,sizes.outputSizeInBytes,&s->handle,nullptr,0);ck(cudaStreamSynchronize(s->stream));cudaFree(s->temporary);s->temporary=nullptr;ok(build);
 std::ifstream file(std::filesystem::u8path(ptxfile),std::ios::binary);std::stringstream buffer;buffer<<file.rdbuf();std::string ptx=buffer.str();if(ptx.empty())throw std::runtime_error("Missing OptiX shader PTX");if(ptx.find("LensStudio ABI "+std::to_string(OPTICAL_ABI_VERSION)+" device-frame-v1")==std::string::npos)throw std::runtime_error("OptiX shader ABI mismatch: rebuild native engines together");
 OptixModuleCompileOptions mo={};mo.optLevel=OPTIX_COMPILE_OPTIMIZATION_DEFAULT;OptixPipelineCompileOptions po={};po.traversableGraphFlags=OPTIX_TRAVERSABLE_GRAPH_FLAG_ALLOW_SINGLE_GAS;po.numPayloadValues=4;po.numAttributeValues=2;po.pipelineLaunchParamsVariableName="params";po.usesPrimitiveTypeFlags=OPTIX_PRIMITIVE_TYPE_FLAGS_TRIANGLE;
 char log[8192];size_t logsize=sizeof(log);ok(optixModuleCreate(s->context,&mo,&po,ptx.c_str(),ptx.size(),log,&logsize,&s->module));
 OptixProgramGroupOptions go={};OptixProgramGroupDesc desc={};desc.kind=OPTIX_PROGRAM_GROUP_KIND_RAYGEN;desc.raygen.module=s->module;desc.raygen.entryFunctionName="__raygen__query";logsize=sizeof(log);ok(optixProgramGroupCreate(s->context,&desc,1,&go,log,&logsize,&s->raygen));
 desc={};desc.kind=OPTIX_PROGRAM_GROUP_KIND_MISS;desc.miss.module=s->module;desc.miss.entryFunctionName="__miss__query";logsize=sizeof(log);ok(optixProgramGroupCreate(s->context,&desc,1,&go,log,&logsize,&s->miss));
 desc={};desc.kind=OPTIX_PROGRAM_GROUP_KIND_HITGROUP;desc.hitgroup.moduleCH=s->module;desc.hitgroup.entryFunctionNameCH="__closesthit__query";logsize=sizeof(log);ok(optixProgramGroupCreate(s->context,&desc,1,&go,log,&logsize,&s->hit));
 OptixProgramGroup groups[]={s->raygen,s->miss,s->hit};OptixPipelineLinkOptions link={};link.maxTraceDepth=1;logsize=sizeof(log);ok(optixPipelineCreate(s->context,&po,&link,groups,3,log,&logsize,&s->pipeline));ok(optixPipelineSetStackSize(s->pipeline,0,0,pipeline_stack(groups,3,s->pipeline),1));
 Record records[3]={};for(int i=0;i<3;i++)ok(optixSbtRecordPackHeader(groups[i],&records[i]));ck(cudaMalloc(&s->records,sizeof(records)));ck(cudaMemcpy(s->records,records,sizeof(records),cudaMemcpyHostToDevice));
 s->sbt.raygenRecord=(CUdeviceptr)s->records;s->sbt.missRecordBase=(CUdeviceptr)s->records+sizeof(Record);s->sbt.missRecordStrideInBytes=sizeof(Record);s->sbt.missRecordCount=1;s->sbt.hitgroupRecordBase=(CUdeviceptr)s->records+2*sizeof(Record);s->sbt.hitgroupRecordStrideInBytes=sizeof(Record);s->sbt.hitgroupRecordCount=1;return scenes.add(std::move(owned));
 }catch(const std::exception&e){error=e.what();return nullptr;}
}
extern "C" __declspec(dllexport) void scene_destroy(void*s){scenes.close(s);}
extern "C" __declspec(dllexport) int scene_trace(void*ptr,const double*origins,const double*directions,double*result,int count){
 if(!ptr||count<0||count>INT_MAX/4){error="Invalid scene ray count";return 1;}if(!count)return 0;
 try{
 auto owned=scenes.get(ptr);Scene*s=owned.get();if(!s)throw std::runtime_error("Scene handle is closed or invalid");s->reserve(count);
 ck(cudaMemcpyAsync(s->origins,origins,(size_t)count*3*sizeof(double),cudaMemcpyHostToDevice,s->stream));ck(cudaMemcpyAsync(s->directions,directions,(size_t)count*3*sizeof(double),cudaMemcpyHostToDevice,s->stream));
 s->host_params={s->handle,(double*)s->origins,(double*)s->directions,(double*)s->results};ck(cudaMemcpyAsync(s->params,&s->host_params,sizeof(Params),cudaMemcpyHostToDevice,s->stream));
 ok(optixLaunch(s->pipeline,s->stream,(CUdeviceptr)s->params,sizeof(Params),&s->sbt,count,1,1));ck(cudaMemcpyAsync(result,s->results,(size_t)count*4*sizeof(double),cudaMemcpyDeviceToHost,s->stream));ck(cudaStreamSynchronize(s->stream));return 0;
 }catch(const std::exception&e){error=e.what();return 1;}
}
extern "C" __declspec(dllexport) int scene_materials(void*ptr,const double*vertices,const double*colors,const double*uv,const int*ids,int faces,const int*meta,int textures,const float*texels,int values){
 if(!ptr||faces<1||faces>INT_MAX/9||textures<0||values<0)return 1;
 auto owned=scenes.get(ptr);Scene*s=owned.get();if(!s){error="Scene handle is closed or invalid";return 1;}try{
  if(faces!=s->faces||!vertices||!colors||!uv||!ids||(textures&&!meta)||(values&&!texels))throw std::runtime_error("Invalid scene material arrays");
  size_t bytes=(size_t)faces*(18*sizeof(double)+sizeof(int))+(size_t)textures*3*sizeof(int)+(size_t)values*sizeof(float),free=0,total=0;ck(cudaMemGetInfo(&free,&total));if(bytes>1024ull*1024*1024||bytes+64ull*1024*1024>free)throw std::runtime_error("Scene material data exceeds GPU budget");
  for(int i=0;i<faces;i++){if(ids[i]<-1||ids[i]>=textures)throw std::runtime_error("Invalid texture identity");for(int k=0;k<3;k++)if(!std::isfinite(colors[3*i+k])||colors[3*i+k]<0)throw std::runtime_error("Invalid scene color");for(int k=0;k<6;k++)if(!std::isfinite(uv[6*i+k]))throw std::runtime_error("Invalid texture coordinates");}
  for(int i=0;i<textures;i++){auto*m=meta+3*i;if(m[0]<0||m[1]<1||m[2]<1||(long long)m[0]+(long long)m[1]*m[2]*3>values)throw std::runtime_error("Invalid texture extent");}
  auto upload=[](void*&target,const void*source,size_t bytes){void*next=nullptr;if(bytes){ck(cudaMalloc(&next,bytes));try{ck(cudaMemcpy(next,source,bytes,cudaMemcpyHostToDevice));}catch(...){cudaFree(next);throw;}}cudaFree(target);target=next;};
  upload(s->optical_vertices,vertices,(size_t)faces*9*sizeof(double));upload(s->colors,colors,(size_t)faces*3*sizeof(double));upload(s->uv,uv,(size_t)faces*6*sizeof(double));upload(s->texture_ids,ids,(size_t)faces*sizeof(int));upload(s->texture_meta,meta,(size_t)textures*3*sizeof(int));upload(s->textures,texels,(size_t)values*sizeof(float));return 0;
 }catch(const std::exception&e){error=e.what();return 1;}
}
// Internal device interop: Python receives neither device addresses nor streams.
int scene_render_device(void*ptr,cudaStream_t stream,const double*surfaces,int count,const double*barrel,int bcount,const double*proposal,int bins,int radial,int fields,double bound,float*image,int width,int height,double sensorz,double sw,double sh,const double*settings,unsigned sample,int begin,int end){
 auto owned=scenes.get(ptr);Scene*s=owned.get();if(!s||!s->colors||!s->texture_ids||!s->optical_vertices){error="Scene materials unavailable";return 1;}
 try{CUcontext current;cuCtxGetCurrent(&current);if(current!=s->owner)throw std::runtime_error("Scene belongs to a different CUDA context");s->reserve(end-begin);
  Params params={};params.handle=s->handle;params.render=1;params.surfaces=surfaces;params.surface_count=count;params.barrel=barrel;params.barrel_count=bcount;params.proposal=proposal;params.bins=bins;params.radial=radial;params.proposal_fields=fields;params.bound=bound;params.image=image;params.width=width;params.height=height;params.sensorz=sensorz;params.sw=sw;params.sh=sh;params.sample=sample;params.begin=begin;
  params.vertices=(double*)s->optical_vertices;params.colors=(double*)s->colors;params.uv=(double*)s->uv;params.texture_ids=(int*)s->texture_ids;params.texture_meta=(int*)s->texture_meta;params.textures=(float*)s->textures;for(int j=0;j<10;j++)params.settings[j]=settings[j];
  s->host_params=params;ck(cudaMemcpyAsync(s->params,&s->host_params,sizeof(params),cudaMemcpyHostToDevice,stream));ok(optixLaunch(s->pipeline,stream,(CUdeviceptr)s->params,sizeof(params),&s->sbt,end-begin,1,1));ck(cudaStreamSynchronize(stream));return 0;
 }catch(const std::exception&e){error=e.what();return 1;}
}

int scene_flare_device(void*ptr,cudaStream_t stream,const double*surfaces,int count,const double*origins,int rays,
 V direction,double plane,const int*paths,int path_count,const double*barrel,int bcount,const double*models,
 int layers,int flags,double wavelength,double*out,double*events,int capacity){
 try{
  auto owned=scenes.get(ptr);Scene*s=owned.get();if(!s)throw std::runtime_error("OptiX optics context is closed");
  CUcontext current;cuCtxGetCurrent(&current);if(current!=s->owner)throw std::runtime_error("OptiX CUDA owner mismatch");
  if(!s->params)ck(cudaMalloc(&s->params,sizeof(Params)));
  s->host_params={};Params&p=s->host_params;p.render=path_count?2:3;p.surfaces=surfaces;p.surface_count=count;p.origins=origins;
  p.flare_paths=paths;p.flare_path_count=path_count;p.flare_rays=rays;p.flare_plane=plane;
  p.flare_direction[0]=direction.x;p.flare_direction[1]=direction.y;p.flare_direction[2]=direction.z;
  p.barrel=barrel;p.barrel_count=bcount;p.physical_models=models;p.physical_layers=layers;p.physical_flags=flags;
  p.physical_wavelength=wavelength;p.flare_results=out;p.flare_events=events;p.flare_event_capacity=capacity;
  ck(cudaMemcpyAsync(s->params,&p,sizeof(Params),cudaMemcpyHostToDevice,stream));
  ok(optixLaunch(s->pipeline,stream,(CUdeviceptr)s->params,sizeof(Params),&s->sbt,rays*(path_count?path_count:1),1,1));return 0;
 }catch(const std::exception&e){error=e.what();return 1;}
}
#include "device_frame.h"
