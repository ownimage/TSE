#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Pixels { uvec4 pixels[]; };
layout(std430,binding=1) buffer Tasks { uvec4 tasks[]; };
layout(std430,binding=2) buffer Refs { uvec2 refs[]; };
layout(std430,binding=3) readonly buffer Prefix { uvec2 prefix[]; };
layout(std430,binding=4) buffer Chains { uvec4 chains[]; }; // two records per chain
layout(std430,binding=5) buffer Indices { uint indices[]; };
layout(std430,binding=6) buffer State { uint state[]; };
uniform usampler2D pixel_rank;
layout(r32ui,binding=0) uniform uimage2D chain_ids;
uniform ivec2 size;
uniform uint count,base,pixel_capacity;
uniform int mode;
const uint NIL=0xffffffffu;
const ivec2 offsets[8]=ivec2[8](ivec2(-1,-1),ivec2(0,-1),ivec2(1,-1),ivec2(1,0),
    ivec2(1,1),ivec2(0,1),ivec2(-1,1),ivec2(-1,0));
ivec2 point(uint i) { return ivec2(i%uint(size.x),i/uint(size.x)); }
uint key(uint i) { ivec2 p=point(i);return uint(p.x*size.y+p.y); }
uvec4 pixel(uint i) { return pixels[texelFetch(pixel_rank,point(i),0).r]; }
uint neighbour(uint i,int d) { ivec2 p=point(i)+offsets[d];return uint(p.x+p.y*size.x); }
int direction(uint a,uint b) { for (int d=0;d<8;++d) if (point(b)-point(a)==offsets[d]) return d;return -1; }
void main() {
    uint i=base+gl_GlobalInvocationID.x;if (i>=count) return;
    if (mode==0) { imageStore(chain_ids,ivec2(i/uint(size.y),i%uint(size.y)),uvec4(NIL));return; }
    uvec4 a=tasks[2u*i],b=tasks[2u*i+1u];if (b.w==0u) return;
    uint c=prefix[i].x,offset=prefix[i].y;
    if (mode==1) {
        uint sn=pixel(a.x).z,en=pixel(b.y).z;int sd=direction(a.x,a.y),ed=direction(b.y,a.z);
        if (sd<0 || ed<0 || sn==NIL || en==NIL || offset+b.x>pixel_capacity) { atomicOr(state[4],32u);return; }
        chains[2u*c]=uvec4(offset,b.x,sn,en);
        chains[2u*c+1u]=uvec4(pixel(a.x).w,uint(a.x==b.y),key(a.x),uint(sd));
        refs[sn*8u+uint(sd)].y=2u*c;refs[en*8u+uint(ed)].y=2u*c+1u;
        indices[offset]=a.x;imageAtomicMin(chain_ids,point(a.x),c);
        tasks[2u*i].zw=uvec2(a.x,a.y);tasks[2u*i+1u].xz=uvec2(1u,0u);return;
    }
    if (b.z!=0u) return;
    uint expected=chains[2u*c].y;
    for (int step=0;step<128;++step) {
        if (b.x>=expected || offset+b.x>=pixel_capacity) { atomicOr(state[4],64u);b.z=1u;break; }
        indices[offset+b.x]=a.w;imageAtomicMin(chain_ids,point(a.w),c);b.x++;
        uvec4 p=pixel(a.w);
        if (p.z!=NIL) { b.z=1u;if (b.x!=expected) atomicOr(state[4],128u);break; }
        uint next=NIL;
        for (int d=0;d<8;++d) if ((p.y&(1u<<d))!=0u) { uint q=neighbour(a.w,d);if (q!=a.z) next=q; }
        if (next==NIL) { atomicOr(state[4],256u);b.z=1u;break; }
        a.z=a.w;a.w=next;
    }
    tasks[2u*i]=a;tasks[2u*i+1u]=b;if (b.z==0u) atomicOr(state[9],1u);
}
