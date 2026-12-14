#version 440
layout(location=0) in vec2 texcoord;
layout(location=0) out vec4 color;
layout(binding=1) uniform sampler2D frame;
void main() { color=texture(frame,texcoord); }
