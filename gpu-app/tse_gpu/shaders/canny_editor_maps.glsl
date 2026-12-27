#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) buffer Values {uvec2 values[];};
layout(std430,binding=1) readonly buffer Prefix {uvec2 prefix[];};
layout(std430,binding=2) buffer Delta {uint delta[];};
layout(std430,binding=3) buffer Marks {uint marks[];};
layout(std430,binding=4) readonly buffer Heap {uvec4 heap[];};
layout(r32ui,binding=0) uniform uimage2D authored;
layout(r32ui,binding=1) uniform uimage2D constraints;
layout(r32ui,binding=2) uniform uimage2D flags;
layout(rg32ui,binding=3) uniform uimage2D labels;
layout(r32ui,binding=4) writeonly uniform uimage2D output_mask;
uniform usampler2D source_map,source_flags,source_labels,source_constraints;
uniform ivec2 size;
uniform uint count,base,bank,mark_words;
uniform int mode;
uniform bool source_edited,redo;
const uint NIL=0xffffffffu;
ivec2 point(uint i){return ivec2(i%uint(size.x),i/uint(size.x));}
bool marked(uint key){return key!=NIL && (marks[mark_words+key/32u]&(1u<<(key%32u)))!=0u;}
void main(){
    uint i=base+gl_GlobalInvocationID.x;if(i>=count)return;ivec2 p=point(i);
    if(mode==0){
        uint f=texelFetch(source_flags,p,0).r,e=texelFetch(source_map,p,0).r&1u;
        imageStore(authored,p,uvec4(e));imageStore(flags,p,uvec4(f));
        imageStore(constraints,p,uvec4(source_edited?texelFetch(source_constraints,p,0).r:0u));
        uvec2 label=source_edited?texelFetch(source_labels,p,0).rg:uvec2(texelFetch(source_labels,p,0).r,bank);
        imageStore(labels,p,uvec4((f&1u)!=0u?uvec2(label.x,0u):uvec2(NIL,0u),0u,0u));return;
    }
    if(mode==1){
        uvec2 label=imageLoad(labels,p).rg;bool dirty=(marks[i/32u]&(1u<<(i%32u)))!=0u;
        uint e=imageLoad(authored,p).r&1u;imageStore(output_mask,p,uvec4(e!=0u && (dirty||marked(label.x))?1u:0u));return;
    }
    if(mode==2){
        uvec2 before=imageLoad(labels,p).rg;uint after=texelFetch(source_flags,p,0).r;
        uint next=(after&1u)!=0u?texelFetch(source_labels,p,0).r:NIL;
        bool affected=marked(before.x)||(after&1u)!=0u;
        values[i]=uvec2(uint(affected && (imageLoad(flags,p).r!=after || before.x!=next)),0u);return;
    }
    if(mode==3){
        uvec2 before=imageLoad(labels,p).rg;uint after=texelFetch(source_flags,p,0).r;
        uint next=(after&1u)!=0u?texelFetch(source_labels,p,0).r:NIL,previous=imageLoad(flags,p).r;
        if((!marked(before.x) && (after&1u)==0u) || (previous==after && before.x==next))return;
        uint o=4u*prefix[i].x;
        delta[o]=i;delta[o+1u]=(previous&65535u)|((after&65535u)<<16u);delta[o+2u]=before.x;delta[o+3u]=next;
        imageStore(flags,p,uvec4(after));imageStore(labels,p,uvec4(next,0u,0u,0u));return;
    }
    if(mode==4){
        uint o=4u*i,index=delta[o];ivec2 q=point(index);uint packed_flags=delta[o+1u];
        imageStore(flags,q,uvec4(redo?packed_flags>>16u:packed_flags&65535u));
        imageStore(labels,q,uvec4(delta[o+(redo?3u:2u)],0u,0u,0u));return;
    }
    if(mode==5){values[i]=uvec2(uint((marks[mark_words+i/32u]&(1u<<(i%32u)))!=0u),0u);return;}
    if(mode==6){if((marks[mark_words+i/32u]&(1u<<(i%32u)))!=0u)delta[prefix[i].x]=i;return;}
    if(mode==7){imageStore(authored,p,uvec4(texelFetch(source_map,p,0).r));return;}
}
