#version 440
layout(location=0) in vec2 position;
layout(location=1) in vec2 uv;
layout(location=0) out vec2 texcoord;
layout(std140,binding=0) uniform Transform { mat4 mvp; };
void main() { texcoord=uv; gl_Position=mvp*vec4(position,0.0,1.0); }
