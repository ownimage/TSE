#version 430
layout(std430,binding=0) readonly buffer Heap {uvec4 heap[];};
uniform uint root;
uniform int color_mode;
uniform usampler2D pixel_map,flags_map,labels_map,constraints_map;
uniform vec2 output_size,viewport_origin;
uniform vec4 region;
uniform bool show_edges,show_nodes,show_grid,show_constraints;
out vec4 color;
// EDITOR_COMMON
vec3 identityColor(uint key){uint h=key*1664525u+1013904223u;h^=h>>16u;return .2+.8*vec3(h&255u,(h>>8u)&255u,(h>>16u)&255u)/255.;}
void main(){
    vec2 q=(gl_FragCoord.xy-viewport_origin)/output_size,uv=mix(region.xy,region.zw,vec2(q.x,1.-q.y));
    ivec2 size=textureSize(pixel_map,0);vec2 native=vec2(uv.x,1.-uv.y)*vec2(size);
    ivec2 p=clamp(ivec2(native),ivec2(0),size-1);uint f=texelFetch(flags_map,p,0).r;
    vec4 c=vec4(0.);
    if(show_edges && (texelFetch(pixel_map,p,0).r&1u)!=0u)c=vec4(.05,.75,.25,.7);
    if(c.a>0. && color_mode!=0){uint component=texelFetch(labels_map,p,0).r,key=component;
        if(color_mode==2){uint view=eview(root,component),found[8];if(view!=ENIL){uint b=heap[heap[view].x+1u].y,n=emembers(b,uint(p.x+p.y*size.x),size,found);if(n>0u)key=component^((found[0]+1u)*2654435761u);}}
        c=vec4(identityColor(key),1.);}
    if(show_nodes && (f&2u)!=0u)c=vec4((f&4u)!=0u?vec3(0,.8,1):(f&8u)!=0u?vec3(1,.65,.1):vec3(1,.12,.1),.9);
    if(show_constraints && texelFetch(constraints_map,p,0).r==1u)c=vec4(1,.65,0,.9);
    vec2 scale=output_size/(vec2(size)*(region.zw-region.xy));
    if(show_grid && min(scale.x,scale.y)>=8.){
        vec2 d=min(fract(native),1.-fract(native))*scale;
        if(min(d.x,d.y)<.65)c=vec4(.15,.25,.35,.4);
    }
    if(c.a==0.)discard;color=c;
}
