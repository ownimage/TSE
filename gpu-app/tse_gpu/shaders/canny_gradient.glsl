#version 430
layout(local_size_x=8,local_size_y=8) in;
uniform sampler2D convolution_x,convolution_y;
layout(rg32f,binding=0) writeonly uniform image2D gradient;
layout(std430,binding=0) readonly buffer Kernel { float weights[]; };
uniform int kernel_count;
uniform ivec2 tile_origin,tile_extent;
void main() {
    ivec2 local=ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local,tile_extent))) return;
    ivec2 p=tile_origin+local,size=textureSize(convolution_x,0);
    precise vec2 value=vec2(0);
    int k=kernel_count;
    if (all(greaterThanEqual(p,ivec2(k-1))) && all(lessThan(p,size-ivec2(k-1)))) {
        for (int i=1;i<k;++i) {
            value.x+=weights[16+i]*(texelFetch(convolution_y,p-ivec2(i,0),0).r-texelFetch(convolution_y,p+ivec2(i,0),0).r);
            if (p.x>=k && p.x<size.x-k)
                value.y+=weights[16+i]*(texelFetch(convolution_x,p-ivec2(0,i),0).r-texelFetch(convolution_x,p+ivec2(0,i),0).r);
        }
    }
    imageStore(gradient,p,vec4(value,0,0));
}
