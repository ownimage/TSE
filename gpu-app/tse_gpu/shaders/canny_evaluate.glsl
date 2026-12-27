layout(std430,binding=SEGMENT_BINDING) readonly buffer @Segments {CannySegment @segments[];};
layout(std430,binding=DATA_BINDING) readonly buffer @Drawing {uvec4 @drawing[];};
layout(std430,binding=STYLE_BINDING) readonly buffer @Styles {CannyOverride @styles[];};
uniform uint @override_count;
uniform uint @editor_root;
CannyHit @query_bank(vec2 uv,bool shadow,uint data_base,uint segment_base,uint filter_component,uint style_base,uint style_count,bool authored) {
    CannyHit hit;hit.color=vec4(0.);hit.priority=uvec2(0xffffffffu);
    uvec4 header=@drawing[data_base];if(header.z==0u) return hit;
    vec2 grid=vec2(textureSize(@map,0));vec2 p=vec2(uv.x*grid.x/grid.y,1.-uv.y);
    float multiplier=shadow?@shadow_width:1.;
    float radius=max(@thin_width,max(@medium_width,@thick_width))*multiplier/grid.y;
    uint node=0u;
    while(node<header.x) {
        vec4 bounds=uintBitsToFloat(@drawing[data_base+4u+2u*node]);uvec4 info=@drawing[data_base+5u+2u*node];
        if(!authored && (info.z>hit.priority.x || (info.z==hit.priority.x && info.w>=hit.priority.y))) {node=info.y;continue;}
        if(any(lessThan(p+radius,bounds.xy)) || any(greaterThan(p-radius,bounds.zw))) {node=info.y;continue;}
        if(node<header.y) {node=2u*node+1u;continue;}
        node=info.y;uint id=info.x;if(id>=header.z)continue;
        CannySegment s=@segments[segment_base/6u+id];uint chain=s.ids.x;
        uint offset=data_base+4u+2u*header.x+2u*chain;
        uvec4 chainData=@drawing[offset],identity=@drawing[offset+1u];
        if(authored && chainData.z!=filter_component)continue;
        uint priority=authored?chainData.w*8u+identity.x:chain;
        if(priority>hit.priority.x || (priority==hit.priority.x && id>=hit.priority.y))continue;
        vec3 thresholds=@equalize==0?vec3(@short_length,@medium_length,@long_length):
            vec3(@drawing[authored?@editor_root+1u+uint(@equalize):data_base+uint(@equalize)].xyz);
        float length=float(chainData.x);
        uint automatic=length<thresholds.x?0u:length<thresholds.y?1u:length<thresholds.z?2u:3u;
        uint thickness=automatic;vec4 global_color=shadow?@shadow_color:@line_color,selected=global_color;
        uvec3 key=uvec3(chainData.zw,identity.x);
        if(authored && @use_authored_styles && style_count>0u) {
            uint lo=0u,hi=style_count;
            while(lo<hi) {uint mid=(lo+hi)/2u;if(cannyKeyLess(@drawing[style_base+2u*mid].xyz,key))lo=mid+1u;else hi=mid;}
            if(lo<style_count && all(equal(@drawing[style_base+2u*lo].xyz,key))) {
                uvec4 record=@drawing[style_base+2u*lo];vec4 color=uintBitsToFloat(@drawing[style_base+2u*lo+1u]);
                uint assigned=record.w&255u;if(assigned>0u)thickness=assigned-1u;if(color.a>=0.)selected=color;
            }
        }
        uint lo=0u,hi=@override_count;
        while(lo<hi) {uint mid=(lo+hi)/2u;if(cannyKeyLess(@styles[mid].key.xyz,key))lo=mid+1u;else hi=mid;}
        if(lo<@override_count && all(equal(@styles[lo].key.xyz,key))) {
            thickness=@styles[lo].key.w>0u?@styles[lo].key.w-1u:automatic;
            selected=@styles[lo].color.a>=0.?@styles[lo].color:global_color;
        }
        if(thickness==0u || (shadow && thickness!=3u))continue;
        float width=(thickness==1u?@thin_width:thickness==2u?@medium_width:@thick_width)*multiplier/grid.y;
        if(width<=0.)continue;
        vec2 closest=cannyClosest(p,s);float position=s.control.w+closest.x*s.control.z,total=uintBitsToFloat(chainData.y),fraction=1.;
        if(@end_shape!=0 && @end_length_type!=2 && total>0.) {
            float end=max(0.,min(position,total-position));
            fraction=clamp(@end_length_type==0?end/(total*@end_percent*.01):end*grid.y/@end_pixels,0.,1.);
        }
        if(@end_shape!=0) {if(@end_shape==2)fraction=2.*fraction-fraction*fraction;width*=mix(@end_thickness,1.,fraction);}
        if(closest.y<width*width) {hit.priority=uvec2(priority,id);hit.color=selected;}
    }
    hit.color.a*=shadow?@shadow_opacity:@line_opacity;return hit;
}
vec4 @query(vec2 uv,bool shadow) {
    if(@editor_root==0u)return @query_bank(uv,shadow,0u,0u,0xffffffffu,0u,0u,false).color;
    uvec4 header=@drawing[@editor_root],addresses=@drawing[@editor_root+1u];
    CannyHit best;best.color=vec4(0.);best.priority=uvec2(0xffffffffu);
    vec2 grid=vec2(textureSize(@map,0)),p=vec2(uv.x*grid.x/grid.y,1.-uv.y);
    float radius=max(@thin_width,max(@medium_width,@thick_width))*(shadow?@shadow_width:1.)/grid.y;
    uint node=0u;
    while(node<header.z) {
        vec4 bounds=uintBitsToFloat(@drawing[addresses.y+2u*node]);uvec4 info=@drawing[addresses.y+2u*node+1u];
        if(info.z>best.priority.x || any(lessThan(p+radius,bounds.xy)) || any(greaterThan(p-radius,bounds.zw))) {node=info.y;continue;}
        if(node<header.w) {node=2u*node+1u;continue;}
        node=info.y;if(info.x>=header.y)continue;
        uvec4 view=@drawing[addresses.x+info.x],description=@drawing[view.x];uint bank=@drawing[view.x+1u].y;
        CannyHit candidate=@query_bank(uv,shadow,@drawing[bank].y,@drawing[bank].x,description.x,view.y,description.z,true);
        if(candidate.priority.x<best.priority.x || (candidate.priority.x==best.priority.x && candidate.priority.y<best.priority.y))best=candidate;
    }
    return best.color;
}
