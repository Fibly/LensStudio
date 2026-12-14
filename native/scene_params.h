#pragma once
#include <optix.h>
struct SceneParams {
 OptixTraversableHandle handle;
 const double*origins;const double*directions;double*results;
 int render;const double*surfaces;int surface_count;
 const double*barrel;int barrel_count;float*image;
 const double*proposal;int bins,radial,proposal_fields;double bound;
 int begin,width,height;unsigned sample;
 double sensorz,sw,sh;
 const double*vertices;const double*colors;const double*uv;
 const int*texture_ids;const int*texture_meta;const float*textures;
 double settings[10];
 const int*flare_paths;int flare_path_count,flare_rays;double flare_direction[3],flare_plane;
 const double*physical_models;int physical_layers,physical_flags;double physical_wavelength;
 double*flare_results,*flare_events;int flare_event_capacity;
};
