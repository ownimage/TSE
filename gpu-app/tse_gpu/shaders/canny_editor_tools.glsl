#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Heap {uvec4 heap[];};
layout(std430,binding=1) buffer Selected {uint selected[];};
layout(std430,binding=2) buffer State {uint state[32];};
layout(std430,binding=3) buffer Values {uvec2 values[];};
layout(std430,binding=4) readonly buffer Prefix {uvec2 prefix[];};
layout(std430,binding=5) buffer Work {uint work[];};
uniform usampler2D cache_flags,cache_labels;
uniform ivec2 size,origin,extent;
uniform vec4 line,color;
uniform vec2 point_native;
uniform vec3 thresholds;
uniform float radius;
uniform uint count,base,root,epoch,styles,output_styles,descriptor,component,chain,native;
uniform uvec4 remap;
uniform int mode,operation,equalize,assignment;
uniform bool whole,keep;
// EDITOR_COMMON
bool chosen(uint address){uint bit=address/2u;return (selected[bit/32u]&(1u<<(bit%32u)))!=0u;}
void choose(uint address){if(address!=ENIL){uint bit=address/2u;atomicOr(selected[bit/32u],1u<<(bit%32u));}}
uint membersAt(uint index,out uint found[8],out uint view){
    ivec2 p=ivec2(index%uint(size.x),index/uint(size.x));view=eview(root,texelFetch(cache_labels,p,0).r);
    if(view==ENIL || (texelFetch(cache_flags,p,0).r&1u)==0u)return 0u;
    return emembers(heap[heap[view].x+1u].y,index,size,found);
}
void main(){
    uint i=base+gl_GlobalInvocationID.x;if(i>=count)return;
    if(mode==0){selected[i]=0u;if(i<32u)state[i]=0u;return;}
    if(mode==1){
        ivec2 p=origin+ivec2(i/uint(extent.y),i%uint(extent.y));vec2 q=vec2(p)+.5,d=line.zw-line.xy;
        float t=dot(d,d)>0.?clamp(dot(q-line.xy,d)/dot(d,d),0.,1.):0.;d=q-mix(line.xy,line.zw,t);
        if(dot(d,d)>radius*radius)return;uint found[8],view;uint n=membersAt(uint(p.x+p.y*size.x),found,view);
        for(uint k=0u;k<n;++k)choose(estyle(view,found[k]));return;
    }
    if(mode==2){
        uint found[8],view;uint n=membersAt(i,found,view);bool hit=false;
        for(uint k=0u;k<n;++k)if(chosen(estyle(view,found[k])))hit=true;
        ivec2 p=ivec2(i%uint(size.x),i/uint(size.x));bool edge=(texelFetch(cache_flags,p,0).r&1u)!=0u;
        values[i]=uvec2(uint(edge && (keep?!hit:hit)),0u);return;
    }
    if(mode==3){if(values[i].x!=0u)work[prefix[i].x]=i;return;}
    if(mode==4 || mode==5){
        bool hit=whole||chosen(styles+2u*i);
        if(operation==5)hit=hit && (heap[styles+2u*i].w&0x80000000u)!=0u;
        if(mode==5){if(hit)atomicAdd(state[0],1u);return;}
        uvec4 record=heap[styles+2u*i],rgba=heap[styles+2u*i+1u],before=record,old_color=rgba;
        if(hit){
            if(operation==0)rgba=floatBitsToUint(color);
            if(operation==1)rgba=floatBitsToUint(vec4(0,0,0,-1));
            if(operation==2)record.w=uint(assignment);
            if(operation==3)record.w=0u;
            if(operation==5){record.w=0u;rgba=floatBitsToUint(vec4(0,0,0,-1));}
            if(operation==4){
                uint b=heap[descriptor+1u].y,id=eword(heap[b+3u].x,2u*(heap[descriptor].y+i)+1u),g=heap[b].y;
                float length=float(heap[g+4u+2u*heap[g].x+2u*id].x);
                vec3 t=equalize==0?thresholds:vec3(heap[root+1u+uint(equalize)].xyz);
                uint kind=length<t.x?0u:length<t.y?1u:length<t.z?2u:3u;
                if((record.w&255u)>0u)kind=(record.w&255u)-1u;
                record.w=remap[kind];
            }
            record.w&=255u;
            if(any(notEqual(record,before)) || any(notEqual(rgba,old_color))){heap[output_styles+2u*i]=record;heap[output_styles+2u*i+1u]=rgba;atomicAdd(state[0],1u);}
        }
        if((record.w&0x80000000u)!=0u)atomicAdd(state[1],1u);return;
    }
    if(mode==6){
        if(i!=0u)return;for(uint k=0u;k<32u;++k)state[k]=ENIL;state[0]=epoch;state[3]=0u;
        ivec2 center=ivec2(floor(point_native));float best=radius*radius;uint index=ENIL;
        for(int y=-6;y<=6;++y)for(int x=-6;x<=6;++x){ivec2 p=center+ivec2(x,y);if(any(lessThan(p,ivec2(0)))||any(greaterThanEqual(p,size)))continue;
            if((texelFetch(cache_flags,p,0).r&1u)==0u)continue;vec2 d=vec2(p)+.5-point_native;float error=dot(d,d);uint candidate=uint(p.x+p.y*size.x);
            if(error<best || (error==best && candidate<index)){best=error;index=candidate;}}
        state[1]=index;if(index==ENIL)return;
        state[2]=texelFetch(cache_labels,ivec2(index%uint(size.x),index/uint(size.x)),0).r;
        uint found[8],view;uint n=membersAt(index,found,view);state[3]=n;
        for(uint k=0u;k<n;++k)state[4u+k]=found[k];state[12]=view;return;
    }
    if(mode==7){
        if(i!=0u)return;uint view=eview(root,component),b=heap[heap[view].x+1u].y;uvec4 h=heap[heap[b+2u].x+2u*chain];
        state[0]=epoch;state[16]=0u;state[17]=ENIL;state[18]=0u;state[19]=floatBitsToUint(1e30);state[20]=ENIL;state[21]=0u;state[22]=h.y;state[26]=ENIL;return;
    }
    if(mode==8){
        if(i!=0u)return;uint view=eview(root,component),b=heap[heap[view].x+1u].y;uvec4 h=heap[heap[b+2u].x+2u*chain],r=heap[heap[b+2u].z+chain];
        for(int j=0;j<128 && state[16]<h.y;++j){uint k=state[16]++;if(epath(b,chain,k)==native && state[17]==ENIL)state[17]=k;}
        for(int j=0;j<128 && state[18]<r.w;++j){uint s=heap[b].x+6u*(r.z+state[18]++);uvec4 ids=heap[s];vec4 ends=uintBitsToFloat(heap[s+1u]);
            for(int k=0;k<2;++k){vec2 p=(k==0?ends.xy:ends.zw)*float(size.y),d=p-point_native;float error=dot(d,d);uint v=k==0?ids.y:ids.z;
                if(error<uintBitsToFloat(state[19]) || (error==uintBitsToFloat(state[19]) && v<state[20])){state[19]=floatBitsToUint(error);state[20]=v;state[26]=epath(b,chain,v);}}}
        state[21]=uint(state[16]>=h.y && state[18]>=r.w);return;
    }
    if(mode==9){if(i==0u){uint view=eview(root,component);if(view!=ENIL)choose(estyle(view,chain));}return;}
}
