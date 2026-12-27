#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Heap {uvec4 heap[];};
layout(std430,binding=1) readonly buffer Ranges {uvec4 relocation[];};
uniform uint ranges,address,count,first;
uniform int mode;
uint moved(uint value){
    uint lo=0u,hi=ranges;
    while(lo<hi){uint mid=(lo+hi)/2u;uvec4 r=relocation[mid];if(value<r.x)hi=mid;else if(value-r.x>=r.z)lo=mid+1u;else return r.y+value-r.x;}
    return value;
}
void main(){
    uint i=first+gl_GlobalInvocationID.x;if(i>=count)return;
    if(mode==0){for(uint k=0u;k<16u;++k)heap[address+k/4u][k%4u]=moved(heap[address+k/4u][k%4u]);heap[address+5u].w=moved(heap[address+5u].w);}
    if(mode==1)heap[address+4u*i+1u].y=moved(heap[address+4u*i+1u].y);
}
