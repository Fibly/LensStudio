#version 440
layout(location=0) in vec2 position;
layout(location=1) in vec2 uv;
layout(location=0) out vec2 texcoord;
layout(std140,binding=0) uniform transform { mat4 correction; };
void main() { texcoord=uv; gl_Position=correction*vec4(position,0.,1.); }
