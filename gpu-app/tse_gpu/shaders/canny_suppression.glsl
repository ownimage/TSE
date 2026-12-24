#version 430
layout(local_size_x=8,local_size_y=8) in;
uniform sampler2D gradient;
layout(r32f,binding=0) writeonly uniform image2D magnitude;
uniform int kernel_count;
uniform ivec2 tile_origin,tile_extent;
// Java Math.hypot promotes the float gradients to double before rounding back.
float mag(ivec2 p) { dvec2 g=dvec2(texelFetch(gradient,p,0).rg); return float(sqrt(g.x*g.x+g.y*g.y)); }
void main() {
    ivec2 local=ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local,tile_extent))) return;
    ivec2 p=tile_origin+local,size=textureSize(gradient,0);
    float result=0;
    if (all(greaterThanEqual(p,ivec2(kernel_count))) && all(lessThan(p,size-ivec2(kernel_count)))) {
        vec2 g=texelFetch(gradient,p,0).rg;
        precise float x=g.x,y=g.y,m=mag(p);
        float n=mag(p+ivec2(0,-1)),s=mag(p+ivec2(0,1)),w=mag(p+ivec2(-1,0)),e=mag(p+ivec2(1,0));
        float ne=mag(p+ivec2(1,-1)),se=mag(p+ivec2(1,1)),sw=mag(p+ivec2(-1,1)),nw=mag(p+ivec2(-1,-1));
        precise float tmp,side1,side2;
        bool keep;
        if (x*y<=0) {
            if (abs(x)>=abs(y)) { tmp=abs(x*m); side1=y*ne-(x+y)*e; side2=y*sw-(x+y)*w; }
            else { tmp=abs(y*m); side1=x*ne-(y+x)*n; side2=x*sw-(y+x)*s; }
        } else {
            if (abs(x)>=abs(y)) { tmp=abs(x*m); side1=y*se+(x-y)*e; side2=y*nw+(x-y)*w; }
            else { tmp=abs(y*m); side1=x*se+(y-x)*s; side2=x*nw+(y-x)*n; }
        }
        keep=tmp>=abs(side1) && tmp>abs(side2);
        if (keep) result=m>=1000?100000:float(int(100*m));
    }
    imageStore(magnitude,p,vec4(result));
}
