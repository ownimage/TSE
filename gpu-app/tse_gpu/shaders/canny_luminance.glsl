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
    float value = floor(dot(rgb, vec3(0.299, 0.587, 0.114)) + 0.5);
    imageStore(luminance, p, vec4(value));
}
