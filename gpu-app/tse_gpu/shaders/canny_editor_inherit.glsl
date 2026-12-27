#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Heap {uvec4 heap[];};
layout(std430,binding=1) buffer Tasks {uvec4 tasks[];};
layout(std430,binding=2) buffer State {uint state[];};
uniform usampler2D cache_labels;
uniform ivec2 size;
uniform uint count,base,bank,descriptor,styles,old_root;
uniform int mode;
// EDITOR_COMMON
void main(){
    uint i=base+gl_GlobalInvocationID.x;if(i>=count)return;
    uvec4 desc=heap[descriptor];uint chain=eword(heap[bank+3u].x,2u*(desc.y+i)+1u),n=heap[heap[bank+2u].x+2u*chain].y;
    if(mode==0){tasks[3u*i]=uvec4(1u,n>0u?n-1u:0u,0u,0u);tasks[3u*i+1u]=uvec4(0u);tasks[3u*i+2u]=floatBitsToUint(vec4(0,0,0,-1));return;}
    uvec4 t=tasks[3u*i];if(t.z==2u)return;
    for(int step=0;step<128 && t.x<t.y;++step,++t.x){
        uint native=epath(bank,chain,t.x);ivec2 p=ivec2(native%uint(size.x),native/uint(size.x));uint comp=texelFetch(cache_labels,p,0).r;
        uint view=eview(old_root,comp);if(view==ENIL)continue;uint source_bank=heap[heap[view].x+1u].y,members[8];uint found=emembers(source_bank,native,size,members);
        for(uint k=0u;k<found;++k){uint a=estyle(view,members[k]);if(a==ENIL)continue;
            uvec4 value=heap[a],color=heap[a+1u];value.xyz=uvec3(0u);
            if(t.z==0u){tasks[3u*i+1u]=value;tasks[3u*i+2u]=color;t.z=1u;}
            else if(any(notEqual(value,tasks[3u*i+1u])) || any(notEqual(color,tasks[3u*i+2u])))t.w=1u;
        }
    }
    if(t.x>=t.y){
        if(t.w!=0u){heap[styles+2u*i].w=0x80000000u;heap[styles+2u*i+1u]=floatBitsToUint(vec4(0,0,0,-1));atomicAdd(state[1],1u);}
        else if(t.z==1u){heap[styles+2u*i].w=tasks[3u*i+1u].w;heap[styles+2u*i+1u]=tasks[3u*i+2u];}
        t.z=2u;
    }else atomicAdd(state[0],1u);
    tasks[3u*i]=t;
}
