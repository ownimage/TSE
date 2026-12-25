#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Paths {uvec4 paths[];};
layout(std430,binding=1) readonly buffer Points {uint points[];};
layout(std430,binding=2) readonly buffer Vertices {uvec4 vertices[];};
layout(std430,binding=3) readonly buffer Counts {uint counts[];};
layout(std430,binding=4) readonly buffer Prefix {uvec2 prefix[];};
layout(std430,binding=5) buffer OutputPaths {uvec4 output_paths[];};
layout(std430,binding=6) buffer OutputPoints {uint output_points[];};
layout(std430,binding=7) buffer OutputVertices {uvec4 output_vertices[];};
uniform uint count,base,chain_count,merge_a,merge_b;
uniform bool reverse_a,reverse_b;
uniform ivec2 size;
uniform int mode;
int direction(uint a,uint b) {
    ivec2 d=ivec2(int(b%uint(size.x))-int(a%uint(size.x)),int(b/uint(size.x))-int(a/uint(size.x)));
    if(d.y<0) return d.x+1;if(d.x>0) return d.y+3;if(d.y>0) return 6-d.x;return 7;
}
bool loopReverse(uint chain) {
    uvec4 h=paths[2u*chain],m=paths[2u*chain+1u];
    return m.y!=0u && (m.w&0x80000000u)==0u && direction(points[h.x],points[h.x+h.y-2u])<direction(points[h.x],points[h.x+1u]);
}
void main() {
    uint i=base+gl_GlobalInvocationID.x;if(i>=count) return;
    if(mode==2) {
        uvec4 h=paths[2u*i];h.x=prefix[i].x;
        uint v=counts[i];uvec4 meta=paths[2u*i+1u];
        if(i==merge_a) {
            uvec4 b=paths[2u*merge_b];h.y+=b.y-1u;v+=counts[merge_b]-1u;
            h.z=reverse_a?h.w:h.z;h.w=reverse_b?b.z:b.w;meta.y=uint(h.z==h.w);
        }
        if(i==merge_b) {h.y=0u;v=0u;}
        meta.w|=0x80000000u;output_paths[2u*i]=h;output_paths[2u*i+1u]=meta;output_points[i]=v;return;
    }
    uint lo=0u,hi=chain_count;
    while(lo+1u<hi) {uint mid=(lo+hi)/2u;if(prefix[mid].x<=i) lo=mid;else hi=mid;}
    uint chain=lo,j=i-prefix[lo].x,source=lo,local=j,point_offset=0u;
    bool reverse=false;uvec4 h=paths[2u*chain];
    if(chain==merge_a) {
        uint split=mode==0?h.y-1u:counts[chain]-1u;
        if(j>=split) {source=merge_b;local=j-split;point_offset=h.y-1u;reverse=reverse_b;} else reverse=reverse_a;
    }
    uvec4 src=paths[2u*source];
    if(mode==0) {
        bool flip=reverse!=loopReverse(source);
        output_points[i]=points[src.x+(flip?src.y-1u-local:local)];
    } else {
        uint n=counts[chain]+(chain==merge_a?counts[merge_b]-1u:0u);
        if(j>=n) return;
        uvec4 v=vertices[src.x+(reverse?counts[source]-1u-local:local)];
        if(reverse) v.xy=uvec2(src.y-1u)-v.xy;
        v.xy+=point_offset;v.zw=uvec2(0u);output_vertices[i]=v;
    }
}
