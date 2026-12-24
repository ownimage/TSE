#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Flags { uint flags[]; };
layout(std430,binding=1) buffer Work { uint work[]; };
layout(std430,binding=2) buffer Order { uvec2 order[]; };
uniform uint count,base,active_count,buckets,stride,span;
uniform ivec2 size;
uniform int mode;
bool lessThanKey(uvec2 a,uvec2 b) { return a.x<b.x || (a.x==b.x && a.y<b.y); }
void main() {
    uint i=base+gl_GlobalInvocationID.x;if (i>=count) return;
    if (mode==0) {
        if (i>=active_count) { order[i]=uvec2(0xffffffffu);return; }
        uint n=work[i],x=n%uint(size.x),y=n/uint(size.x),h=(5381u*33u+x)*33u+y;
        order[i]=uvec2((flags[n]&2u)!=0u?(h^(h>>16u))&(buckets-1u):0xffffffffu,x*uint(size.y)+y);return;
    }
    if (mode==1) {
        uint other=i^stride;if (other<=i) return;
        uvec2 a=order[i],b=order[other];bool ascending=(i&span)==0u;
        if (ascending?lessThanKey(b,a):lessThanKey(a,b)) { order[i]=b;order[other]=a; }return;
    }
    uint key=order[i].y;work[i]=key/uint(size.y)+(key%uint(size.y))*uint(size.x);
}
