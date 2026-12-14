#version 440
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec4 vertexColor;
layout(location=0) out vec4 shade;
layout(std140,binding=0) uniform Transform { mat4 mvp; vec4 viewNormal; };
void main() { shade=vec4(vertexColor.rgb*(.38+.62*abs(dot(normal,viewNormal.xyz))),vertexColor.a); gl_Position=mvp*vec4(position,1.0); }
