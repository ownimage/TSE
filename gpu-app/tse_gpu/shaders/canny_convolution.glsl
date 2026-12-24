#version 430
layout(local_size_x=8, local_size_y=8) in;
uniform sampler2D luminance;
layout(r32f, binding=0) writeonly uniform image2D convolution_x;
layout(r32f, binding=1) writeonly uniform image2D convolution_y;
layout(std430, binding=0) readonly buffer Kernel { float weights[]; };
uniform int kernel_count;
uniform ivec2 tile_origin;
uniform ivec2 tile_extent;
void main() {
    ivec2 local = ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local, tile_extent))) return;
    ivec2 p = tile_origin + local;
    ivec2 size = textureSize(luminance, 0);
    precise vec2 value = vec2(0);
    // Exact legacy border exclusion and independent X/Y Gaussian convolutions.
    if (all(greaterThanEqual(p, ivec2(kernel_count-1))) &&
        all(lessThan(p, size-ivec2(kernel_count-1)))) {
        value = vec2(texelFetch(luminance, p, 0).r * weights[0]);
        for (int i=1; i<kernel_count; ++i) {
            value.x += weights[i] * (texelFetch(luminance, p-ivec2(i,0), 0).r + texelFetch(luminance, p+ivec2(i,0), 0).r);
            value.y += weights[i] * (texelFetch(luminance, p-ivec2(0,i), 0).r + texelFetch(luminance, p+ivec2(0,i), 0).r);
        }
    }
    imageStore(convolution_x, p, vec4(value.x));
    imageStore(convolution_y, p, vec4(value.y));
}
