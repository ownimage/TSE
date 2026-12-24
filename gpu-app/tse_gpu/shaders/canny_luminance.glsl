#version 430
layout(local_size_x=8, local_size_y=8) in;
uniform sampler2D input_image;
layout(r32f, binding=0) writeonly uniform image2D luminance;
uniform ivec2 tile_origin;
uniform ivec2 tile_extent;
void main() {
    ivec2 local = ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local, tile_extent))) return;
    ivec2 p = tile_origin + local;
    // Working FBO rows use Java Y-up; sampling already handled source orientation.
    vec3 rgb = floor(texelFetch(input_image, p, 0).rgb * 255.0 + 0.5);
    // Java evaluates three float products and left-associated sums. A dot/FMA
    // can round a half-integer on the other side of Math.round's boundary.
    precise float weighted = 0.299 * rgb.r + 0.587 * rgb.g + 0.114 * rgb.b;
    float value = floor(weighted + 0.5);
    imageStore(luminance, p, vec4(value));
}
