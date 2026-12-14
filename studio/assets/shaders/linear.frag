#version 440
layout(location=0) in vec2 texcoord;
layout(location=0) out vec4 color;
layout(binding=1) uniform sampler2D frame;
layout(binding=3) uniform sampler2D comparison;
layout(std140,binding=2) uniform controls {
    vec4 rect;
    vec4 display;
    vec4 options;
    vec4 background;
    vec4 sizes;
};
vec3 mapped(vec3 value,float normalization) {
    value=vec3(isnan(value.x)||isinf(value.x)?0.:value.x,
               isnan(value.y)||isinf(value.y)?0.:value.y,
               isnan(value.z)||isinf(value.z)?0.:value.z);
    // Normalize before exposure to keep large finite HDR values finite.
    value=max(value,vec3(0.));
    if(normalization>0.)value=(value*normalization)*display.x;
    else value=vec3(1.)-vec3(1.)/(vec3(1.)+value*display.x);
    value=pow(clamp(value,vec3(0.),vec3(1.)),vec3(1./2.2));
    return floor(value*255.)/255.;
}
vec3 point(sampler2D source,vec2 position,float normalization) {
    return mapped(texture(source,(position+vec2(.5))/sizes.xy).rgb,normalization);
}
vec3 sampleImage(sampler2D source,vec2 uv,float normalization) {
    vec2 p=uv*sizes.xy-vec2(.5);
    if(options.x<.5)return point(source,floor(p+vec2(.5)),normalization);
    vec2 lo=floor(p),t=fract(p);
    return mix(mix(point(source,lo,normalization),point(source,lo+vec2(1.,0.),normalization),t.x),
               mix(point(source,lo+vec2(0.,1.),normalization),point(source,lo+vec2(1.,1.),normalization),t.x),t.y);
}
void main() {
    vec2 uv=(texcoord-rect.xy)/rect.zw;
    if(any(lessThan(uv,vec2(0.)))||any(greaterThanEqual(uv,vec2(1.)))){color=background;return;}
    vec3 value=options.z>.5&&uv.x<options.y?sampleImage(comparison,uv,display.z):sampleImage(frame,uv,display.y);
    color=vec4(value,1.);
}
