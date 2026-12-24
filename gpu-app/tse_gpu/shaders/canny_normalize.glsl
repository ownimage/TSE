#version 430
layout(local_size_x=8,local_size_y=8) in;
uniform sampler2D luminance;
layout(r32f,binding=0) writeonly uniform image2D normalized_luminance;
layout(std430,binding=0) readonly buffer Histogram { uint bins[256]; uint remap[256]; };
uniform bool enabled;
uniform ivec2 tile_origin,tile_extent;
void main() {
    ivec2 local=ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local,tile_extent))) return;
    ivec2 p=tile_origin+local;
    float value=texelFetch(luminance,p,0).r;
    imageStore(normalized_luminance,p,vec4(enabled?float(remap[uint(value)]):value));
}
