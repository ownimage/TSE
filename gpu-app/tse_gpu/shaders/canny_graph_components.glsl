#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Flags { uint flags[]; };
layout(std430,binding=1) coherent buffer Parents { uvec2 parents[]; };
layout(std430,binding=2) buffer State { uint state[]; };
layout(r32ui,binding=0) writeonly uniform uimage2D components;
uniform uint count,base;
uniform ivec2 size;
uniform int mode;
const uint NIL=0xffffffffu;
uint nativeIndex(uint key) { return key/uint(size.y)+(key%uint(size.y))*uint(size.x); }
uint root(uint i) {
    for (int hop=0;hop<16;++hop) { uint p=atomicAdd(parents[i].x,0u);if (p==i) return i;i=p; }
    atomicOr(state[8],1u);return i;
}
void main() {
    uint i=base+gl_GlobalInvocationID.x;
    if (mode==0) { if (i==0u) state[8]=0u;return; }
    if (i>=count) return;
    uint ni=nativeIndex(i),f=flags[ni];
    if (mode==1) { parents[i]=uvec2((f&1u)==0u?NIL:i,0u);return; }
    if ((f&1u)==0u) {
        if (mode==5) imageStore(components,ivec2(i/uint(size.y),i%uint(size.y)),uvec4(NIL));
        return;
    }
    if (mode==2) {
        ivec2 p=ivec2(i/uint(size.y),i%uint(size.y));
        const ivec2 offsets[4]=ivec2[4](ivec2(1,0),ivec2(-1,1),ivec2(0,1),ivec2(1,1));
        for (int d=0;d<4;++d) {
            ivec2 q=p+offsets[d];if (any(lessThan(q,ivec2(0)))||any(greaterThanEqual(q,size))) continue;
            uint key=uint(q.x*size.y+q.y);if ((flags[nativeIndex(key)]&1u)==0u) continue;
            uint a=root(i),b=root(key);
            if (a!=b) { uint hi=max(a,b),lo=min(a,b);atomicCompSwap(parents[hi].x,hi,lo);atomicOr(state[8],1u); }
        }return;
    }
    if (mode==3) {
        uint p=atomicAdd(parents[i].x,0u),gp=atomicAdd(parents[p].x,0u);
        if (gp<p) { atomicMin(parents[i].x,gp);atomicOr(state[8],1u); }return;
    }
    if (mode==4) { if ((f&2u)!=0u) atomicOr(parents[parents[i].x].y,1u);return; }
    if (mode==5) {
        uint r=parents[i].x;
        if (r==i && parents[r].y==0u) flags[ni]|=6u; // canonical node on a pure loop
        imageStore(components,ivec2(i/uint(size.y),i%uint(size.y)),uvec4(r));
    }
}
