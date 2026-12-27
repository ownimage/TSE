const uint ENIL=0xffffffffu;
uint eword(uint addr,uint i){return heap[addr+i/4u][i%4u];}
uint ekey(uint native,ivec2 size){return native%uint(size.x)*uint(size.y)+native/uint(size.x);}
uint eview(uint root,uint key){
    uvec4 h=heap[root],a=heap[root+1u];uint lo=0u,hi=h.y;
    while(lo<hi){uint mid=(lo+hi)/2u;if(heap[heap[a.x+mid].x].x<key)lo=mid+1u;else hi=mid;}
    return lo<h.y && heap[heap[a.x+lo].x].x==key?a.x+lo:ENIL;
}
uint erank(uint bank,uint native,ivec2 size){
    uint addr=heap[bank].z,key=ekey(native,size),lo=0u,hi=heap[bank+4u].x;
    while(lo<hi){uint mid=(lo+hi)/2u;if(ekey(heap[addr+mid].x,size)<key)lo=mid+1u;else hi=mid;}
    return lo<heap[bank+4u].x && heap[addr+lo].x==native?lo:ENIL;
}
uint emembers(uint bank,uint native,ivec2 size,out uint found[8]){
    uint rank=erank(bank,native,size);if(rank==ENIL)return 0u;
    uvec4 p=heap[heap[bank].z+rank];uint n=0u;
    if(p.z==ENIL){uint raw=eword(heap[bank+3u].w,2u*rank);if(raw!=ENIL)found[n++]=eword(heap[bank+1u].w,raw);}
    else {uvec4 node=heap[heap[bank].w+p.z];
        for(uint j=0u;j<min(node.w,8u);++j){uint raw=eword(heap[bank+1u].x,2u*(node.z+j)),owner=eword(heap[bank+1u].w,raw);bool duplicate=false;
            for(uint k=0u;k<n;++k)if(found[k]==owner)duplicate=true;if(!duplicate)found[n++]=owner;}}
    return n;
}
uint estyle(uint view,uint chain){
    uvec4 v=heap[view],d=heap[v.x];uint bank=heap[v.x+1u].y,order=heap[bank+3u].x,lo=0u,hi=d.z;
    while(lo<hi){uint mid=(lo+hi)/2u;if(eword(order,2u*(d.y+mid)+1u)<chain)lo=mid+1u;else hi=mid;}
    return lo<d.z && eword(order,2u*(d.y+lo)+1u)==chain?v.y+2u*lo:ENIL;
}
uint epath(uint bank,uint chain,uint index){
    uvec4 h=heap[heap[bank+2u].x+2u*chain];uvec4 r=heap[heap[bank+2u].z+chain];bool reverse=r.w>0u && heap[heap[bank].x+6u*r.z+5u].x!=0u;
    return eword(heap[bank+2u].y,h.x+(reverse?h.y-1u-index:index));
}
