#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Work {uint work[];};
layout(std430,binding=1) buffer Values {uvec2 values[];};
layout(std430,binding=2) readonly buffer Prefix {uvec2 prefix[];};
layout(std430,binding=3) buffer State {uint state[];};
layout(std430,binding=4) buffer Stack {uvec2 stack[];};
layout(std430,binding=5) buffer Old {uvec2 old[];};
layout(std430,binding=6) buffer Visits {uvec2 visits[];};
layout(std430,binding=7) buffer Marks {uint marks[];};
layout(r32ui,binding=0) coherent uniform uimage2D authored;
layout(r32ui,binding=1) coherent uniform uimage2D constraints;
uniform usampler2D cache_flags;
uniform usampler2D cache_labels;
uniform ivec2 size,origin,extent;
uniform vec4 line;
uniform float radius;
uniform uint count,base,work_count,mark_words;
uniform int mode,operation;
uniform bool redo;
const uint NIL=0xffffffffu;
const ivec2 offsets[8]=ivec2[8](ivec2(-1,-1),ivec2(0,-1),ivec2(1,-1),ivec2(1,0),ivec2(1,1),ivec2(0,1),ivec2(-1,1),ivec2(-1,0));
ivec2 point(uint i){return ivec2(i%uint(size.x),i/uint(size.x));}
uint index(ivec2 p){return any(lessThan(p,ivec2(0)))||any(greaterThanEqual(p,size))?NIL:uint(p.x+p.y*size.x);}
uint neighbour(uint i,int d){return index(point(i)+offsets[d]);}
bool edge(uint i){return i!=NIL && (imageLoad(authored,point(i)).r&1u)!=0u;}
void markComponent(uint i){
    if(i==NIL)return;
    if((texelFetch(cache_flags,point(i),0).r&1u)!=0u){uint c=texelFetch(cache_labels,point(i),0).r;if(c!=NIL)atomicOr(marks[mark_words+c/32u],1u<<(c%32u));}
}
void remember(uint i){
    if(visits[i].y==0u){visits[i].y=1u;old[i]=uvec2(uint(edge(i)),imageLoad(constraints,point(i)).r);}
    atomicOr(marks[i/32u],1u<<(i%32u));markComponent(i);for(int d=0;d<8;++d)markComponent(neighbour(i,d));
}
bool eliminable(uint i){
    if(!edge(i))return false;
    return (edge(neighbour(i,5))&&edge(neighbour(i,3))&&!edge(neighbour(i,0))) ||
           (edge(neighbour(i,3))&&edge(neighbour(i,1))&&!edge(neighbour(i,6))) ||
           (edge(neighbour(i,1))&&edge(neighbour(i,7))&&!edge(neighbour(i,4))) ||
           (edge(neighbour(i,7))&&edge(neighbour(i,5))&&!edge(neighbour(i,2)));
}
void push(uint i){if(state[1]>=uint(size.x*size.y)){state[4]=1u;return;}stack[state[1]++]=uvec2(i,0u);}
void thin(uint i){if(eliminable(i)){remember(i);imageStore(authored,point(i),uvec4(0u));imageStore(constraints,point(i),uvec4(0u));memoryBarrierImage();push(i);}}
void main(){
    uint k=base+gl_GlobalInvocationID.x;if(k>=count)return;
    if(mode==0){visits[k]=uvec2(0u);if(k<16u)state[k]=0u;return;}
    if(mode==1){
        ivec2 p=origin+ivec2(k/uint(extent.y),k%uint(extent.y));vec2 q=vec2(p)+.5,ab=line.zw-line.xy;
        float t=dot(ab,ab)>0.?clamp(dot(q-line.xy,ab)/dot(ab,ab),0.,1.):0.;vec2 d=q-mix(line.xy,line.zw,t);
        values[k]=uvec2(uint(dot(d,d)<=radius*radius),0u);return;
    }
    if(mode==2){if(values[k].x!=0u){ivec2 p=origin+ivec2(k/uint(extent.y),k%uint(extent.y));work[prefix[k].x]=index(p);}return;}
    if(mode==3){if(k==0u){state[0]=0u;state[1]=0u;state[2]=0u;state[4]=0u;}return;}
    if(mode==4){
        if(k!=0u)return;
        // Same depth-first neighbour order as legacy setEdge/thin. Classification
        // is derived later; it does not affect these edge-only predicates.
        for(int event=0;event<4096;++event){
            if(state[4]!=0u || state[2]!=0u)return;
            if(state[1]>0u){
                uint top=state[1]-1u;uvec2 f=stack[top];
                if(f.y<8u){stack[top].y++;thin(neighbour(f.x,int(f.y)));continue;}
                if(f.y==8u){stack[top].y++;thin(f.x);continue;}
                --state[1];continue;
            }
            if(state[0]>=work_count){state[2]=1u;return;}
            uint i=work[state[0]++];
            if(visits[i].x!=0u && operation==2)continue;visits[i].x=1u;
            if(operation>=3){
                if(!edge(i))continue;uint value=operation==3?1u:operation==4?2u:0u;
                if(imageLoad(constraints,point(i)).r!=value){remember(i);imageStore(constraints,point(i),uvec4(value));memoryBarrierImage();}continue;
            }
            bool before=edge(i),after=operation==0?true:operation==1?false:!before;
            if(before==after)continue;remember(i);imageStore(authored,point(i),uvec4(uint(after)));
            if(!after)imageStore(constraints,point(i),uvec4(0u));memoryBarrierImage();push(i);
        }return;
    }
    if(mode==5){values[k]=uvec2(uint(visits[k].y!=0u),0u);return;}
    if(mode==6){
        if(visits[k].y==0u)return;uint o=8u*prefix[k].x;
        work[o]=k;work[o+1u]=old[k].x;work[o+2u]=uint(edge(k));work[o+3u]=old[k].y;
        work[o+4u]=imageLoad(constraints,point(k)).r;work[o+5u]=0u;work[o+6u]=0u;work[o+7u]=0u;return;
    }
    if(mode==7){uint o=8u*k,i=work[o];imageStore(authored,point(i),uvec4(work[o+(redo?2u:1u)]));imageStore(constraints,point(i),uvec4(work[o+(redo?4u:3u)]));return;}
    if(mode==8 && visits[k].y!=0u){imageStore(authored,point(k),uvec4(old[k].x));imageStore(constraints,point(k),uvec4(old[k].y));}
}
