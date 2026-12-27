#version 430
layout(std430,binding=0) readonly buffer Heap {uvec4 heap[];};
uniform uint descriptor,bank,selected_component,selected_chain;
uniform vec2 output_size;
uniform vec4 region;
uniform float aspect;
uniform int mode;
uniform bool straight;
out vec4 color;
out vec2 disc;
uint word(uint a,uint i){return heap[a+i/4u][i%4u];}
vec2 view(vec2 p){p.x/=aspect;return (p-region.xy)/(region.zw-region.xy);}
vec2 bezier(vec2 a,vec2 b,vec2 c,float t){return mix(mix(a,b,t),mix(b,c,t),t);}
void main(){
    uvec4 d=heap[descriptor];uint id=straight?uint(gl_InstanceID):word(heap[bank+3u].y,2u*(d.w+uint(gl_InstanceID))+1u),a=(straight?heap[bank+5u].w:heap[bank].x)+6u*id;
    uvec4 ids=heap[a],flags=heap[a+5u];vec4 ends=uintBitsToFloat(heap[a+1u]),control=uintBitsToFloat(heap[a+2u]);
    if(straight){uint owner=word(heap[bank+1u].w,ids.x);if(heap[heap[bank+2u].x+2u*owner+1u].x!=d.x){gl_Position=vec4(2.,2.,0.,1.);return;}}
    vec2 p0=view(ends.xy),p2=view(ends.zw),p1=view(control.xy);
    const vec2 corners[6]=vec2[6](vec2(0,-1),vec2(1,-1),vec2(1,1),vec2(0,-1),vec2(1,1),vec2(0,1));
    vec2 corner=corners[gl_VertexID%6],p;disc=vec2(0.);color=vec4(.1,.8,.9,.85);
    if(d.x==selected_component && ids.x==selected_chain)color=vec4(.95,.1,.8,1.);
    if(mode==2){int marker=gl_VertexID/6;p=marker==0?p0:marker==1?p2:p1;
        if(marker==2 && ids.w==0u){gl_Position=vec4(2.,2.,0.,1.);return;}
        disc=vec2(corner.x*2.-1.,corner.y);p+=disc*3.5/output_size;
        color=marker==2?vec4(.8,.2,.9,1.):vec4(1,.15,.08,1.);
        if((marker==0 && flags.y!=0u)||(marker==1 && flags.z!=0u))color=vec4(1.,.65,0.,1.);
    }else{int piece=gl_VertexID/6;vec2 x,y;
        if(mode==1){x=piece==0?p0:p1;y=piece==0?p1:p2;color=vec4(.6,.3,.8,.6);if(ids.w==0u){gl_Position=vec4(2.,2.,0.,1.);return;}}
        else{x=ids.w==1u?bezier(p0,p1,p2,float(piece)/48.):mix(p0,p2,float(piece)/48.);y=ids.w==1u?bezier(p0,p1,p2,float(piece+1)/48.):mix(p0,p2,float(piece+1)/48.);}
        vec2 delta=(y-x)*output_size,n=dot(delta,delta)>1e-12?normalize(vec2(-delta.y,delta.x)):vec2(1,0);
        p=mix(x,y,corner.x)+n*corner.y/output_size;
    }
    gl_Position=vec4(p*2.-1.,0.,1.);
}
