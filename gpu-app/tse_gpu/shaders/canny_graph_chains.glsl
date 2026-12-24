#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Pixels { uvec4 pixels[]; };
layout(std430,binding=1) buffer Nodes { uvec4 nodes[]; };
layout(std430,binding=2) buffer Tasks { uvec4 tasks[]; }; // two records per seed
layout(std430,binding=3) buffer Refs { uvec2 refs[]; }; // eight directional slots/node
layout(std430,binding=4) buffer Values { uvec2 values[]; };
layout(std430,binding=5) buffer State { uint state[]; };
layout(std430,binding=6) readonly buffer Prefix { uvec2 prefix[]; };
uniform usampler2D pixel_rank;
uniform ivec2 size;
uniform uint count,base,active_count;
uniform int mode;
const uint NIL=0xffffffffu;
const ivec2 offsets[8]=ivec2[8](ivec2(-1,-1),ivec2(0,-1),ivec2(1,-1),ivec2(1,0),
    ivec2(1,1),ivec2(0,1),ivec2(-1,1),ivec2(-1,0));
ivec2 point(uint i) { return ivec2(i%uint(size.x),i/uint(size.x)); }
uint key(uint i) { ivec2 p=point(i);return uint(p.x*size.y+p.y); }
uvec4 pixel(uint i) { return pixels[texelFetch(pixel_rank,point(i),0).r]; }
uint neighbour(uint i,int d) { ivec2 p=point(i)+offsets[d];return uint(p.x+p.y*size.x); }
void main() {
    uint i=base+gl_GlobalInvocationID.x;
    if (mode==0) { if (i==0u) state[9]=0u;return; }
    if (i>=count) return;
    if (mode==1) {
        uint start=nodes[i].x,mask=pixel(start).y,offset=prefix[i].x,ordinal=0u;
        nodes[i].z=offset;
        for (int d=0;d<8;++d) {
            refs[i*8u+uint(d)]=uvec2(NIL);
            if ((mask&(1u<<d))==0u) continue;
            uint q=neighbour(start,d);if (pixel(q).z!=NIL) continue; // legacy direct-node contact
            uint t=offset+ordinal++;refs[i*8u+uint(d)].x=t;
            tasks[2u*t]=uvec4(start,q,start,q);tasks[2u*t+1u]=uvec4(1u,NIL,0u,0u);
        }
        if (ordinal!=nodes[i].w) atomicOr(state[4],2u);
        return;
    }
    if (mode==3) { values[i]=tasks[2u*i+1u].w==0u?uvec2(0):uvec2(1u,tasks[2u*i+1u].x);return; }
    uvec4 a=tasks[2u*i],b=tasks[2u*i+1u];if (b.z!=0u) return;
    for (int step=0;step<128;++step) {
        if (b.x>active_count) { atomicOr(state[4],4u);b.z=1u;break; }
        uvec4 p=pixel(a.w);b.x++;
        if (p.z!=NIL) {
            b.y=a.w;b.z=1u;
            b.w=uint(key(a.x)<key(a.w) || (a.x==a.w && key(a.y)<key(a.z)));
            break;
        }
        uint next=NIL;
        for (int d=0;d<8;++d) if ((p.y&(1u<<d))!=0u) {
            uint q=neighbour(a.w,d);if (q!=a.z) { if (next!=NIL) atomicOr(state[4],8u);next=q; }
        }
        if (next==NIL) { atomicOr(state[4],16u);b.z=1u;break; }
        a.z=a.w;a.w=next;
    }
    tasks[2u*i]=a;tasks[2u*i+1u]=b;
    if (b.z==0u) atomicOr(state[9],1u);
}
