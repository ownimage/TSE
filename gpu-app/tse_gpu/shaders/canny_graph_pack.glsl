#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Flags { uint flags[]; };
layout(std430,binding=1) readonly buffer Prefix { uvec2 prefix[]; };
layout(std430,binding=2) buffer Pixels { uvec4 pixels[]; };
layout(std430,binding=3) buffer Nodes { uvec4 nodes[]; };
layout(std430,binding=4) buffer Values { uvec2 values[]; };
layout(std430,binding=5) buffer State { uint state[]; };
uniform usampler2D components;
layout(r32ui,binding=0) writeonly uniform uimage2D pixel_rank;
uniform ivec2 size;
uniform uint count,base;
const uint NIL=0xffffffffu;
const ivec2 offsets[8]=ivec2[8](ivec2(-1,-1),ivec2(0,-1),ivec2(1,-1),ivec2(1,0),
    ivec2(1,1),ivec2(0,1),ivec2(-1,1),ivec2(-1,0));
void main() {
    uint k=base+gl_GlobalInvocationID.x;if (k>=count) return;
    ivec2 p=ivec2(k/uint(size.y),k%uint(size.y));uint i=uint(p.x+p.y*size.x),f=flags[i];
    if ((f&1u)==0u) { imageStore(pixel_rank,p,uvec4(NIL));return; }
    uint mask=0u,eligible=0u;
    for (int d=0;d<8;++d) {
        ivec2 q=p+offsets[d];if (any(lessThan(q,ivec2(0)))||any(greaterThanEqual(q,size))) continue;
        uint j=uint(q.x+q.y*size.x),g=flags[j];
        if ((g&1u)==0u) continue;
        mask|=1u<<d;
        if ((g&2u)==0u) eligible++;
        else if ((f&2u)!=0u && i<j) atomicAdd(state[10],1u);
    }
    uint rank=prefix[k].x,node=(f&2u)!=0u?prefix[k].y:NIL,component=texelFetch(components,p,0).r;
    pixels[rank]=uvec4(i,mask,node,component);imageStore(pixel_rank,p,uvec4(rank));
    if (node!=NIL) { nodes[node]=uvec4(i,component,0u,eligible);values[node]=uvec2(eligible,0u); }
}
