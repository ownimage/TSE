#version 330
uniform sampler2D source_image;
// CANNY_MATH
// TRANSFORM_UNIFORMS
uniform vec2 output_size;
uniform vec2 viewport_origin;
uniform int samples_per_axis;
uniform bool show_checker;
uniform vec4 sample_region;
out vec4 color;

// TRANSFORM_HELPERS

// Texture row zero is the TOP source row; public coordinates are top-left (0,0).
vec4 fetch_premultiplied(ivec2 p) {
    ivec2 size = textureSize(source_image, 0);
    p.x = ((p.x % size.x) + size.x) % size.x;
    p.y = clamp(p.y, 0, size.y - 1);
    vec4 c = texelFetch(source_image, p, 0);
    return vec4(c.rgb * c.a, c.a);
}
vec4 sample_source(vec2 uv) {
    vec2 p = uv * vec2(textureSize(source_image, 0)) - 0.5;
    ivec2 base = ivec2(floor(p));
    vec2 f = fract(p);
    return mix(mix(fetch_premultiplied(base), fetch_premultiplied(base + ivec2(1,0)), f.x),
               mix(fetch_premultiplied(base + ivec2(0,1)), fetch_premultiplied(base + ivec2(1,1)), f.x), f.y);
}
vec4 evaluate_stack(vec2 uv) {
    vec4 acc = vec4(0);
    // TRANSFORM_STEPS
    return acc + (1.0-acc.a)*sample_source(uv);
}
void main() {
    vec2 pixel = floor(gl_FragCoord.xy - viewport_origin);
    vec4 sum = vec4(0);
    for (int y = 0; y < samples_per_axis; ++y) {
        for (int x = 0; x < samples_per_axis; ++x) {
            vec2 sub = (vec2(x,y) + 0.5) / float(samples_per_axis);
            vec2 uv = (pixel + sub) / output_size;
            uv.y = 1.0 - uv.y;
            uv=mix(sample_region.xy,sample_region.zw,uv);
            sum += evaluate_stack(uv);
        }
    }
    sum /= float(samples_per_axis * samples_per_axis);
    if (show_checker) {
        float checker = mod(floor(gl_FragCoord.x / 12.0) + floor(gl_FragCoord.y / 12.0), 2.0);
        color = vec4(sum.rgb + mix(vec3(0.22), vec3(0.32), checker) * (1.0-sum.a), 1);
    } else {
        color = vec4(sum.a > 0.0 ? sum.rgb / sum.a : vec3(0), sum.a);
    }
}
