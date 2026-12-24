#version 430
layout(local_size_x=8,local_size_y=8) in;
uniform usampler2D classification;
layout(r32ui,binding=0) writeonly uniform uimage2D edges;
layout(std430,binding=1) coherent buffer Nodes { uvec2 nodes[]; };
layout(std430,binding=2) coherent buffer Status { uint changed; };
uniform int mode;
uniform ivec2 tile_origin,tile_extent;
const uint NIL=0xffffffffu;
uint root(uint i) {
    for (int hop=0;hop<16;++hop) {
        uint parent=atomicAdd(nodes[i].x,0u);
        if (parent==i) return i;
        i=parent;
    }
    atomicOr(changed,1u); // incomplete traversal requires another round
    return i;
}
void main() {
    if (mode==0) { if (gl_LocalInvocationIndex==0u) changed=0u; return; }
    ivec2 local=ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(local,tile_extent))) return;
    ivec2 p=tile_origin+local,size=textureSize(classification,0);
    uint i=uint(p.x+p.y*size.x),c=texelFetch(classification,p,0).r;
    if (mode==5) { nodes[i]=uvec2(c==0u?NIL:i,0u); return; }
    if (mode==4) { imageStore(edges,p,uvec4(c==0u?0u:nodes[nodes[i].x].y)); return; }
    if (c==0u) return;
    if (mode==3) { if (c==2u) atomicOr(nodes[nodes[i].x].y,1u); return; }
    if (mode==2) {
        uint parent=atomicAdd(nodes[i].x,0u),grandparent=atomicAdd(nodes[parent].x,0u);
        if (grandparent<parent) { atomicMin(nodes[i].x,grandparent); atomicOr(changed,1u); }
        return;
    }
    const ivec2 offsets[4]=ivec2[4](ivec2(1,0),ivec2(-1,1),ivec2(0,1),ivec2(1,1));
    for (int k=0;k<4;++k) {
        ivec2 q=p+offsets[k];
        if (any(lessThan(q,ivec2(0))) || any(greaterThanEqual(q,size))) continue;
        if (texelFetch(classification,q,0).r==0u) continue;
        uint a=root(i),b=root(uint(q.x+q.y*size.x));
        if (a!=b) {
            uint hi=max(a,b),lo=min(a,b);
            atomicCompSwap(nodes[hi].x,hi,lo); // hook only a root, always downward
            atomicOr(changed,1u); // failed races also require another round
        }
    }
}
