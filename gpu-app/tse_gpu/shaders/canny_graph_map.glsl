#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Flags { uint flags[]; };
layout(std430,binding=1) buffer Values { uvec2 values[]; };
layout(std430,binding=2) buffer State { uint state[16]; };
layout(std430,binding=3) buffer Marks { uint marks[]; };
layout(std430,binding=4) buffer Work { uint work[]; };
uniform usampler2D input_edges;
uniform usampler2D reference_map;
layout(r32ui,binding=0) writeonly uniform uimage2D output_map;
uniform ivec2 size;
uniform uint count,base;
uniform int mode;
uniform bool construct;
const uint NIL=0xffffffffu;
const ivec2 offsets[8]=ivec2[8](ivec2(-1,-1),ivec2(0,-1),ivec2(1,-1),ivec2(1,0),
    ivec2(1,1),ivec2(0,1),ivec2(-1,1),ivec2(-1,0));
uint at(ivec2 p) { return any(lessThan(p,ivec2(0)))||any(greaterThanEqual(p,size))?0u:texelFetch(reference_map,p,0).r; }
uint transitions(ivec2 p) {
    uint n=0u;bool previous=(at(p+offsets[7])&1u)!=0u;
    for (int d=0;d<8;++d) { bool next=(at(p+offsets[d])&1u)!=0u;n+=uint(next!=previous);previous=next; }return n;
}
void main() {
    uint k=base+gl_GlobalInvocationID.x;if (k>=count) return;
    ivec2 p=ivec2(k/uint(size.y),k%uint(size.y));uint i=uint(p.x+p.y*size.x);
    if (mode==0) {
        uint e=texelFetch(input_edges,p,0).r==0u?0u:1u;
        flags[i]=construct?0u:e;marks[i]=0u;values[k]=uvec2(e,0);
        if (k==0u) for (int j=0;j<16;++j) state[j]=0u;
        return;
    }
    if (mode==1) { if (texelFetch(input_edges,p,0).r!=0u) work[values[k].x]=i;return; } // values bound to scan prefix
    if (mode==2) { imageStore(output_map,p,uvec4(flags[i]));return; }
    uint f=flags[i],degree=0u,nodes=0u;
    for (int d=0;d<8;++d) { uint q=at(p+offsets[d]);degree+=uint((q&1u)!=0u);nodes+=uint((q&2u)!=0u); }
    if (mode==3) { flags[i]=(f&1u)!=0u?(transitions(p)!=4u?3u:1u):0u;return; }
    if (mode==4) { // Node flags stay fixed during bridge marking.
        if ((f&3u)==1u && nodes>=2u) { flags[i]=0u;marks[i]=1u; }return;
    }
    if (mode==5) {
        bool touched=false;
        for (int d=0;d<8;++d) {
            ivec2 q=p+offsets[d];
            if (all(greaterThanEqual(q,ivec2(0))) && all(lessThan(q,size)) && (marks[q.x+q.y*size.x]&1u)!=0u) touched=true;
        }
        if (touched) flags[i]=(f&1u)!=0u?(transitions(p)!=4u?3u:1u):0u;return;
    }
    if (mode==6) { if ((f&2u)!=0u && degree==0u) flags[i]=0u;return; }
    if (mode==7) { // Split any residual ambiguous branch explicitly; do not lose it.
        if ((f&1u)!=0u && (f&2u)==0u && degree!=2u) { flags[i]=f|10u;atomicAdd(state[11],1u); }return;
    }
    if (mode==8) { values[k]=uvec2(uint((f&1u)!=0u),uint((f&2u)!=0u));return; }
    if (mode==9) { flags[i]=f&1u;return; }
}
