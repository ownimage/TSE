#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Paths {uvec4 paths[];};
layout(std430,binding=1) readonly buffer Nodes {uvec4 nodes[];};
layout(std430,binding=2) readonly buffer Adjacency {uvec2 adjacency[];};
layout(std430,binding=3) buffer Owners {uint owners[];};
layout(std430,binding=4) buffer State {uint state[];};
layout(std430,binding=5) readonly buffer Counts {uint counts[];};
layout(std430,binding=6) buffer Scan {uvec2 scan[];};
uniform uint count,base,node_count,merge_a,merge_b;
uniform int mode;
void main() {
    uint i=base+gl_GlobalInvocationID.x;if(i>=count) return;
    if(mode==0) {owners[i]=i;return;}
    if(mode==3) {if(owners[i]==merge_b) owners[i]=merge_a;return;}
    if(mode==2) {
        uint n=paths[2u*i].y,v=counts[i];
        if(i==merge_a) {n+=paths[2u*merge_b].y-1u;v+=counts[merge_b]-1u;}
        if(i==merge_b) {n=0u;v=0u;}
        scan[i]=uvec2(n,v);return;
    }
    // Conflicting adjacent merges are resolved in compact node order.
    if(i!=0u) return;
    state[1]=0u;state[2]=0u;
    for(int step=0;step<128;++step) {
        uint node=state[0];if(node>=node_count) {state[1]=1u;return;}
        ++state[0];uvec4 n=nodes[node];if(n.w!=2u) continue;
        uint a=owners[adjacency[n.z].x],b=owners[adjacency[n.z+1u].x];
        if(a==b) continue;if(a>b) {uint swap=a;a=b;b=swap;}
        uvec4 ha=paths[2u*a],hb=paths[2u*b];if(ha.y==0u || hb.y==0u) {state[2]=2u;return;}
        if((ha.z!=node && ha.w!=node) || (hb.z!=node && hb.w!=node)) continue;
        state[2]=1u;state[3]=a;state[4]=b;state[5]=uint(ha.z==node);state[6]=uint(hb.w==node);return;
    }
}
