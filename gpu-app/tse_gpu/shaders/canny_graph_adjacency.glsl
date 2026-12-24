#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Nodes { uvec4 nodes[]; };
layout(std430,binding=1) readonly buffer Refs { uvec2 refs[]; };
layout(std430,binding=2) buffer Adjacency { uvec2 adjacency[]; };
layout(std430,binding=3) buffer State { uint state[]; };
uniform uint count,base,chain_count;
void main() {
    uint i=base+gl_GlobalInvocationID.x;if (i>=count) return;
    uint ordinal=0u;
    for (uint d=0u;d<8u;++d) {
        uvec2 ref=refs[8u*i+d];if (ref.x==0xffffffffu) continue;
        if (ref.y==0xffffffffu || ref.y/2u>=chain_count) { atomicOr(state[4],512u);continue; }
        adjacency[nodes[i].z+ordinal++]=uvec2(ref.y/2u,ref.y%2u);
    }
    if (ordinal!=nodes[i].w) atomicOr(state[4],1024u);
}
