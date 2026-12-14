#pragma once
// Generated from studio/optical_layout.py; run before both native builds.
constexpr int OPTICAL_ABI_VERSION=13;
constexpr int SURFACE_STRIDE=33;
constexpr int ASPHERE_TERMS=12;
#ifdef __CUDACC__
__host__ __device__
#endif
inline int coefficient_slot(int k){return k==0?4:k==1?5:k==2?6:k==3?7:k==4?25:k==5?26:k==6?27:k==7?28:k==8?29:k==9?30:k==10?31:32;}
