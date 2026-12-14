#pragma once
#include "optics.h"
#include "physical.h"
#include "flare_state.h"

HD inline void flare_transport(const double*s,int count,V origin,V direction,double plane,const int*path,
                              const double*barrel,int bcount,const double*models,int layers,int flags,
                              double wavelength,double*out,double*events,int capacity){
 if(flags)flare_stream<true>(s,count,origin,direction,plane,path,barrel,bcount,models,layers,flags,wavelength,out);
 else flare_stream<false>(s,count,origin,direction,plane,path,barrel,bcount,models,layers,flags,wavelength,out);
}
