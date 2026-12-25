#version 430
layout(local_size_x=256) in;
struct Task {uvec4 a;uvec4 b;uvec4 c;vec4 error;vec4 cp;};
struct Segment {uvec4 ids;vec4 ends;vec4 control;vec4 bounds;vec4 metrics;uvec4 flags;};
layout(std430,binding=0) readonly buffer Chains {uvec4 chains[];};
layout(std430,binding=1) readonly buffer Vertices {uvec4 vertices[];};
layout(std430,binding=2) readonly buffer Tasks {Task tasks[];};
layout(std430,binding=3) readonly buffer Scratch {Segment scratch[];};
layout(std430,binding=4) buffer Prefix {uvec2 prefix[];};
layout(std430,binding=5) buffer Output {Segment segments[];};
layout(std430,binding=6) buffer Heads {uint heads[];};
layout(std430,binding=7) readonly buffer Points {uint points[];};
uniform uint count,base,chain_count;
uniform ivec2 size;
uniform int mode;
vec2 point(uvec4 h,uint index,bool reverse) {uint p=points[h.x+(reverse?h.y-1u-index:index)];return (vec2(p%uint(size.x),p/uint(size.x))+.5)/float(size.y);}
void main() {
    uint i=base+gl_GlobalInvocationID.x;if(i>=count) return;
    if(mode==0) {Task t=tasks[i];prefix[i]=uvec2(t.b.x>0u?t.b.x-1u:0u,t.c.x);return;}
    uint lo=0u,hi=chain_count;
    while(lo+1u<hi) {uint mid=(lo+hi)/2u;if(chains[2u*mid].x<=i) lo=mid;else hi=mid;}
    uint chain=lo;uvec4 h=chains[2u*chain];Task t=tasks[chain];uint j=i-h.x;
    bool line_mode=mode==1 || mode==4;
    uint offset=line_mode?prefix[chain].x:prefix[chain].y,n=line_mode?t.b.x-1u:t.c.x;
    if(j>=n) return;
    if(mode==3) {
        Segment s=scratch[i];if(s.ids.w==1u) atomicAdd(heads[2],1u);atomicMax(heads[3],floatBitsToUint(s.metrics.x));
        return;
    }
    uint slot=line_mode?0u:2u;if(j==0u) {heads[4u*chain+slot]=offset;heads[4u*chain+slot+1u]=n;}
    if(mode==4) return;
        Segment s;
        if(mode==1) {
            uint a=vertices[h.x+j].y,b=vertices[h.x+j+1u].y;
            bool reverse=scratch[h.x].flags.x!=0u;
            s.ids=uvec4(chain,a,b,0u);s.ends=vec4(point(h,a,reverse),point(h,b,reverse));s.control=vec4(0.,0.,uintBitsToFloat(vertices[h.x+j].z)/float(size.y),uintBitsToFloat(vertices[h.x+j].w)/float(size.y));s.metrics=vec4(0.);s.flags=uvec4(uint(reverse),0u,0u,0u);
        } else {s=scratch[i];s.ends/=float(size.y);s.control/=float(size.y);s.metrics.xy/=vec2(float(size.y),float(size.y*size.y));}
        vec2 a=s.ends.xy,b=s.ends.zw,c=s.ids.w==1u?s.control.xy:mix(a,b,.5);
        s.bounds=vec4(min(min(a,b),c),max(max(a,b),c));
        segments[offset+j]=s;
}
