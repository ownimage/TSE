#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Pixels {uvec4 pixels[];};
layout(std430,binding=1) readonly buffer Paths {uvec4 paths[];};
struct Segment {uvec4 ids;vec4 ends;vec4 control;vec4 bounds;vec4 metrics;uvec4 flags;};
layout(std430,binding=2) readonly buffer Segments {Segment segments[];};
layout(std430,binding=3) buffer Values {uvec2 values[];};
layout(std430,binding=4) readonly buffer Prefix {uvec2 prefix[];};
layout(std430,binding=5) buffer Ranks {uint ranks[];};
layout(std430,binding=6) buffer Descriptors {uvec4 descriptors[];};
layout(std430,binding=7) buffer Order {uvec2 order[];};
uniform uint count,base,chains,segment_count,components,stride,span;
uniform ivec2 size;
uniform usampler2D pixel_chains;
uniform int mode;
const uint NIL=0xffffffffu;
uint key(uint i){return i%uint(size.x)*uint(size.y)+i/uint(size.x);}
uint ordered(float f){uint u=floatBitsToUint(f);return (u&0x80000000u)!=0u?~u:u^0x80000000u;}
bool greater(uvec2 a,uvec2 b){return a.x>b.x || (a.x==b.x && a.y>b.y);}
void bounds(uint rank,vec4 b){for(uint k=0u;k<2u;++k){atomicMin(descriptors[4u*rank+2u][k],ordered(b[k]));atomicMax(descriptors[4u*rank+2u][k+2u],ordered(b[k+2u]));}}
void main(){
    uint i=base+gl_GlobalInvocationID.x;if(i>=count)return;
    if(mode==0){ranks[i]=NIL;return;}
    if(mode==1){values[i]=uvec2(uint(key(pixels[i].x)==pixels[i].w),0u);return;}
    if(mode==2){
        descriptors[4u*i]=uvec4(NIL,NIL,0u,NIL);descriptors[4u*i+1u]=uvec4(0u);
        descriptors[4u*i+2u]=uvec4(NIL,NIL,0u,0u);descriptors[4u*i+3u]=uvec4(0u);return;
    }
    if(mode==3){uvec4 p=pixels[i];if(key(p.x)==p.w){uint rank=prefix[i].x;ranks[p.w]=rank;descriptors[4u*rank].x=p.w;}return;}
    if(mode==4){uvec4 p=pixels[i];uint rank=ranks[p.w];vec2 q=(vec2(p.x%uint(size.x),p.x/uint(size.x))+.5)/float(size.y);bounds(rank,vec4(q,q));atomicAdd(descriptors[4u*rank+1u].z,1u);if(p.z!=NIL)atomicAdd(descriptors[4u*rank+3u].x,1u);return;}
    if(mode==5){order[i]=i<chains && paths[2u*i].y>0u?uvec2(paths[2u*i+1u].x,i):uvec2(NIL);return;}
    if(mode==6){uint other=i^stride;if(other<=i || other>=count)return;uvec2 a=order[i],b=order[other];if(greater(a,b)==((i&span)==0u)){order[i]=b;order[other]=a;}return;}
    if(mode==7){uvec2 pair=order[i];if(pair.x==NIL)return;uint rank=ranks[pair.x];atomicMin(descriptors[4u*rank].y,i);atomicAdd(descriptors[4u*rank].z,1u);return;}
    if(mode==8){order[i]=i<segment_count?uvec2(paths[2u*segments[i].ids.x+1u].x,i):uvec2(NIL);return;}
    if(mode==9){uvec2 pair=order[i];if(pair.x==NIL)return;uint rank=ranks[pair.x];atomicMin(descriptors[4u*rank].w,i);atomicAdd(descriptors[4u*rank+1u].x,1u);bounds(rank,segments[pair.y].bounds);return;}
    if(mode==10){uvec4 a=descriptors[4u*i];order[2u*i]=uvec2(a.x,a.z);order[2u*i+1u]=uvec2(descriptors[4u*i+1u].x,i);return;}
    if(mode==11){uint p=pixels[i].x;values[i]=uvec2(texelFetch(pixel_chains,ivec2(p%uint(size.x),p/uint(size.x)),0).r,0u);return;}
}
