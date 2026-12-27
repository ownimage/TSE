#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Heap {uvec4 heap[];};
layout(std430,binding=1) buffer Order {uvec2 order[];};
struct Override {uvec4 key;vec4 color;};
layout(std430,binding=2) readonly buffer Overrides {Override overrides[];};
layout(std430,binding=3) buffer Values {uvec2 values[];};
layout(std430,binding=4) readonly buffer Prefix {uvec2 prefix[];};
uniform uint count,base,bank,descriptor,styles,override_count,table,root,nodes,leaves,top,chain_table,stride,span,total_chains,total_pixels;
uniform int mode;
uniform bool use_authored;
const uint NIL=0xffffffffu;
uint word(uint addr,uint i){return heap[addr+i/4u][i%4u];}
uint ordered(float f){uint u=floatBitsToUint(f);return (u&0x80000000u)!=0u?~u:u^0x80000000u;}
float unorder(uint u){return uintBitsToFloat((u&0x80000000u)!=0u?u^0x80000000u:~u);}
bool greater(uvec2 a,uvec2 b){return a.x>b.x || (a.x==b.x && a.y>b.y);}
bool lessKey(uvec3 a,uvec3 b){return a.x<b.x || (a.x==b.x && (a.y<b.y || (a.y==b.y && a.z<b.z)));}
uint nextNode(uint i){while(i>0u){if((i&1u)!=0u)return i+1u;i=(i-1u)/2u;}return NIL;}
uint chainId(uint b,uint rank){uint a=heap[b+3u].x;return word(a,2u*rank+1u);}
uvec3 chainKey(uint b,uint chain){uint g=heap[b].y;uint m=g+4u+2u*heap[g].x+2u*chain;return uvec3(heap[m].zw,heap[m+1u].x);}
void main(){
    uint i=base+gl_GlobalInvocationID.x;if(i>=count)return;
    if(mode==0){
        uvec4 d=heap[descriptor];uint id=chainId(bank,d.y+i);uvec3 key=chainKey(bank,id);
        uvec4 k=uvec4(key,0u);vec4 color=vec4(0,0,0,-1);
        uint lo=0u,hi=override_count;
        while(lo<hi){uint mid=(lo+hi)/2u;if(lessKey(overrides[mid].key.xyz,key))lo=mid+1u;else hi=mid;}
        if(lo<override_count && all(equal(overrides[lo].key.xyz,key))){k.w=overrides[lo].key.w;color=overrides[lo].color;}
        heap[styles+2u*i]=k;heap[styles+2u*i+1u]=floatBitsToUint(color);return;
    }
    if(mode==11){
        uvec4 k=heap[styles+2u*i];vec4 color=uintBitsToFloat(heap[styles+2u*i+1u]);
        if(!use_authored){k.w=0u;color=vec4(0,0,0,-1);}
        uint lo=0u,hi=override_count;
        while(lo<hi){uint mid=(lo+hi)/2u;if(lessKey(overrides[mid].key.xyz,k.xyz))lo=mid+1u;else hi=mid;}
        if(lo<override_count && all(equal(overrides[lo].key.xyz,k.xyz))){k.w=overrides[lo].key.w;color=overrides[lo].color;}
        heap[styles+2u*i]=k;heap[styles+2u*i+1u]=floatBitsToUint(color);return;
    }
    if(mode==1){
        if(i==0u){heap[root]=uvec4(0x54534536u,count,nodes,leaves-1u);heap[root+1u]=uvec4(table,top,chain_table,total_chains);}
        if(i<count){uvec4 v=heap[table+i];uvec4 encoded=heap[v.x+2u];vec4 bounds=vec4(unorder(encoded.x),unorder(encoded.y),unorder(encoded.z),unorder(encoded.w));
            vec2 center=(bounds.xy+bounds.zw)*.5;uvec2 q=uvec2(clamp(center,0.,1.)*65535.);
            uint x=q.x,y=q.y;x=(x|(x<<8u))&0x00ff00ffu;x=(x|(x<<4u))&0x0f0f0f0fu;x=(x|(x<<2u))&0x33333333u;x=(x|(x<<1u))&0x55555555u;
            y=(y|(y<<8u))&0x00ff00ffu;y=(y|(y<<4u))&0x0f0f0f0fu;y=(y|(y<<2u))&0x33333333u;y=(y|(y<<1u))&0x55555555u;order[i]=uvec2(x|(y<<1u),i);
            atomicAdd(heap[root+5u].x,heap[v.x+1u].z);atomicAdd(heap[root+5u].y,heap[v.x+3u].x);
        }return;
    }
    if(mode==2){order[i]=uvec2(NIL);return;}
    if(mode==3){uint other=i^stride;if(other<=i || other>=count)return;uvec2 a=order[i],b=order[other];if(greater(a,b)==((i&span)==0u)){order[i]=b;order[other]=a;}return;}
    if(mode==4){
        uint node=leaves-1u+i,index=order[i].y;vec4 b=vec4(1e30,1e30,-1e30,-1e30);uint priority=NIL;
        if(index<heap[root].y){uvec4 v=heap[table+index],d=heap[v.x],raw=heap[v.x+2u];b=vec4(unorder(raw.x),unorder(raw.y),unorder(raw.z),unorder(raw.w));
            uint owner=heap[v.x+1u].y;if(d.z>0u){uvec3 k=chainKey(owner,chainId(owner,d.y));priority=k.y*8u+k.z;}}
        heap[top+2u*node]=floatBitsToUint(b);heap[top+2u*node+1u]=uvec4(index,nextNode(node),priority,0u);return;
    }
    if(mode==5){
        uint node=span-1u+i,left=2u*node+1u,right=left+1u;
        vec4 a=uintBitsToFloat(heap[top+2u*left]),b=uintBitsToFloat(heap[top+2u*right]);
        heap[top+2u*node]=floatBitsToUint(vec4(min(a.xy,b.xy),max(a.zw,b.zw)));
        heap[top+2u*node+1u]=uvec4(NIL,nextNode(node),min(heap[top+2u*left+1u].z,heap[top+2u*right+1u].z),0u);return;
    }
    if(mode==6){heap[descriptor+4u*i+1u].y=bank;return;}
    if(mode==7){
        uint lo=0u,hi=heap[root].y;
        while(lo+1u<hi){uint mid=(lo+hi)/2u;if(heap[table+mid].w<=i)lo=mid;else hi=mid;}
        uvec4 view=heap[table+lo],d=heap[view.x];uint owner=heap[view.x+1u].y;
        uint chain=chainId(owner,d.y+i-view.w);uvec3 k=chainKey(owner,chain);
        heap[chain_table+i]=uvec4(view.x,chain,2u*(i-view.w),k.y*8u+k.z);
    }
    if(mode==8){
        if(i>=total_chains){order[i]=uvec2(NIL);return;}
        uvec4 c=heap[chain_table+i];uint b=heap[c.x+1u].y,g=heap[b].y;
        order[i]=uvec2(heap[g+4u+2u*heap[g].x+2u*c.y].x,i);return;
    }
    if(mode==9){uint n=order[i].y<total_chains?order[i].x:0u;values[i]=uvec2(n,0u);return;}
    if(mode==10){
        if(order[i].y>=total_chains)return;uint length=order[i].x,cumulative=prefix[i].x+length;
        const uvec3 percentages[3]=uvec3[3](uvec3(25,50,75),uvec3(20,50,75),uvec3(10,40,70));
        for(uint p=0u;p<3u;++p)for(uint k=0u;k<3u;++k){uint q=percentages[p][k],threshold=total_pixels/100u*q+total_pixels%100u*q/100u;
            if(cumulative>threshold)atomicMin(heap[root+2u+p][k],length);}
    }
}
