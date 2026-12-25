#version 430
layout(local_size_x=256) in;
struct Segment {uvec4 ids;vec4 ends;vec4 control;vec4 bounds;vec4 metrics;uvec4 flags;};
layout(std430,binding=0) readonly buffer Segments {Segment segments[];};
layout(std430,binding=1) readonly buffer Ranges {uvec4 ranges[];};
layout(std430,binding=2) readonly buffer Paths {uvec4 paths[];};
layout(std430,binding=3) buffer Drawing {uvec4 drawing[];};
layout(std430,binding=4) buffer Order {uvec2 order[];};
layout(std430,binding=5) buffer Scan {uvec2 scan[];};
layout(std430,binding=6) readonly buffer Prefix {uvec2 prefix[];};
uniform uint count,base,segment_count,chain_count,leaves,nodes,level,stride,span,total_pixels;
uniform float aspect;
uniform int mode;
const uint NIL=0xffffffffu;
uint spread(uint v) {v=(v|(v<<8u))&0x00ff00ffu;v=(v|(v<<4u))&0x0f0f0f0fu;v=(v|(v<<2u))&0x33333333u;return (v|(v<<1u))&0x55555555u;}
bool greater(uvec2 a,uvec2 b) {return a.x>b.x || (a.x==b.x && a.y>b.y);}
uint nextNode(uint i) {while(i>0u) {if((i&1u)!=0u) return i+1u;i=(i-1u)/2u;}return NIL;}
uint threshold(uint n,uint percent) {return n/100u*percent+(n%100u)*percent/100u;}
void main() {
    uint i=base+gl_GlobalInvocationID.x;if(i>=count) return;
    uint metadata=4u+2u*nodes;
    if(mode==0) {
        if(i==0u) {drawing[0]=uvec4(nodes,leaves-1u,segment_count,chain_count);for(uint j=1u;j<4u;++j) drawing[j]=uvec4(NIL);}
        if(i<segment_count) {vec4 b=segments[i].bounds;uvec2 p=uvec2(clamp((b.xy+b.zw)*.5/vec2(aspect,1.),0.,1.)*65535.);order[i]=uvec2(spread(p.x)|(spread(p.y)<<1u),i);}
        else order[i]=uvec2(NIL);return;
    }
    if(mode==1) {
        uint other=i^stride;if(other<=i || other>=count) return;
        uvec2 a=order[i],b=order[other];if(greater(a,b)==((i&span)==0u)) {order[i]=b;order[other]=a;}return;
    }
    if(mode==2) {
        uint node=leaves-1u+i,id=order[i].y;
        vec4 b=id<segment_count?segments[id].bounds:vec4(1e30,1e30,-1e30,-1e30);
        drawing[4u+2u*node]=floatBitsToUint(b);drawing[5u+2u*node]=uvec4(id,nextNode(node),id<segment_count?segments[id].ids.x:NIL,id);return;
    }
    if(mode==3) {
        uint node=level-1u+i,left=2u*node+1u,right=left+1u;
        vec4 a=uintBitsToFloat(drawing[4u+2u*left]),b=uintBitsToFloat(drawing[4u+2u*right]);
        drawing[4u+2u*node]=floatBitsToUint(vec4(min(a.xy,b.xy),max(a.zw,b.zw)));
        uvec2 ka=drawing[5u+2u*left].zw,kb=drawing[5u+2u*right].zw;
        drawing[5u+2u*node]=uvec4(NIL,nextNode(node),greater(ka,kb)?kb:ka);return;
    }
    if(mode==4) {
        if(i<chain_count) {
            uvec4 h=paths[2u*i],key=paths[2u*i+1u],r=ranges[i];float length=0.;
            if(r.w>0u) {Segment s=segments[r.z+r.w-1u];length=s.control.z+s.control.w;}
            drawing[metadata+2u*i]=uvec4(h.y,floatBitsToUint(length),key.x,key.z);
            drawing[metadata+2u*i+1u]=uvec4(key.w&0x7fffffffu,i,h.z,h.w);
            order[i]=uvec2(h.y,i);
        } else order[i]=uvec2(NIL);return;
    }
    if(mode==5) {uint n=order[i].y<chain_count?order[i].x:0u;scan[i]=uvec2(n,uint(n>0u));return;}
    if(mode==6) {
        uint length=order[i].x;if(order[i].y>=chain_count || length==0u) return;
        uint cumulative=prefix[i].x+length;
        const uvec3 percentages[3]=uvec3[3](uvec3(25,50,75),uvec3(20,50,75),uvec3(10,40,70));
        for(uint p=0u;p<3u;++p) for(uint k=0u;k<3u;++k)
            if(cumulative>threshold(total_pixels,percentages[p][k])) atomicMin(drawing[p+1u][k],length);
    }
}
