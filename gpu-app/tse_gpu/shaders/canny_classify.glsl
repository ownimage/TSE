#version 430
layout(local_size_x=8,local_size_y=8) in;
uniform sampler2D magnitude;
layout(r32ui,binding=0) writeonly uniform uimage2D classification;
uniform int low_threshold,high_threshold;
uniform ivec2 tile_origin,tile_extent;
void main() {
    ivec2 local=ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local,tile_extent))) return;
    ivec2 p=tile_origin+local; float m=texelFetch(magnitude,p,0).r;
    uint c=0u;
    // Zero is not an edge, including when a threshold is zero.
    if (m>0) { if (m>=high_threshold) c=2u; else if (m>=low_threshold) c=1u; }
    imageStore(classification,p,uvec4(c));
}
