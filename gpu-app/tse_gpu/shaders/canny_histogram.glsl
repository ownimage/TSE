#version 430
layout(local_size_x=8, local_size_y=8) in;
uniform sampler2D luminance;
layout(std430,binding=0) buffer Histogram { uint bins[256]; uint remap[256]; };
uniform bool clear_only;
uniform ivec2 tile_origin, tile_extent;
void main() {
    if (clear_only) {
        uint i=gl_LocalInvocationIndex;
        for (;i<256;i+=64) { bins[i]=0; remap[i]=0; }
        return;
    }
    ivec2 local=ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local,tile_extent))) return;
    uint value=uint(texelFetch(luminance,tile_origin+local,0).r);
    atomicAdd(bins[value],1u);
}
