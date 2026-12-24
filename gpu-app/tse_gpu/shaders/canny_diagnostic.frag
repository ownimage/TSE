#version 430
uniform sampler2D stage_float;
uniform usampler2D stage_uint;
uniform vec2 output_size,viewport_origin;
uniform vec4 region;
uniform int mode;
uniform float gain;
uniform float pixel_count;
layout(std430,binding=0) readonly buffer Histogram { uint bins[256]; uint remap[256]; };
out vec4 color;
void main() {
    vec2 f=(gl_FragCoord.xy-viewport_origin)/output_size;
    vec2 uv=mix(region.xy,region.zw,f);
    if (mode==8 || mode==9) {
        uint bin=uint(clamp(floor(uv.x*256),0,255));
        float value=mode==8?log2(1+float(bins[bin]))/log2(1+pixel_count):float(remap[bin])/255;
        float gray=mode==8?(uv.y<=value?1.0:0.0):(abs(uv.y-value)<.004?1.0:0.0);
        color=vec4(vec3(gray),1); return;
    }
    if (mode>=6) {
        ivec2 size=textureSize(stage_uint,0);
        uint value=texelFetch(stage_uint,clamp(ivec2(uv*size),ivec2(0),size-1),0).r;
        if (mode>=10) {
            vec3 c=vec3(0);
            if (mode==10) c=(value&2u)!=0u?((value&4u)!=0u?vec3(0,.75,1):((value&8u)!=0u?vec3(1,.7,.1):vec3(1,.18,.08))):((value&1u)!=0u?vec3(.15,.9,.45):vec3(0));
            else if (value!=0xffffffffu) {
                uint h=(value+1u)*1664525u+1013904223u;h^=h>>16u;h*=2246822519u;
                c=.25+.75*vec3(h&255u,(h>>8u)&255u,(h>>16u)&255u)/255;
            }
            color=vec4(c,1);return;
        }
        vec3 c=mode==6?(value==2u?vec3(0,1,0):vec3(value==1u?.4:0.0)):vec3(value==0u?0.0:1.0);
        color=vec4(c,1); return;
    }
    ivec2 size=textureSize(stage_float,0);
    vec4 value=texelFetch(stage_float,clamp(ivec2(uv*size),ivec2(0),size-1),0);
    if (mode==0) {
        float checker=mod(floor(gl_FragCoord.x/12)+floor(gl_FragCoord.y/12),2);
        color=vec4(value.rgb*value.a+mix(vec3(.22),vec3(.32),checker)*(1-value.a),1);
    } else {
        float gray=value.r*gain;
        if (mode==2) gray=.5+.5*tanh(value.r*gain);
        if (mode==3) gray=.5+.5*tanh(value.g*gain);
        if (mode==4) gray=log2(1+length(value.rg)*gain)/8;
        if (mode==5) gray=log2(1+value.r*gain)/16;
        color=vec4(vec3(clamp(gray,0,1)),1);
    }
}
