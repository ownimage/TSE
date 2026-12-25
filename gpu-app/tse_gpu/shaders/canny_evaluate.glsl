layout(std430,binding=SEGMENT_BINDING) readonly buffer @Segments {CannySegment @segments[];};
layout(std430,binding=DATA_BINDING) readonly buffer @Drawing {uvec4 @drawing[];};
layout(std430,binding=STYLE_BINDING) readonly buffer @Styles {CannyOverride @styles[];};
uniform uint @override_count;
vec4 @query(vec2 uv,bool shadow) {
    uvec4 header=@drawing[0];if(header.z==0u) return vec4(0.);
    vec2 grid=vec2(textureSize(@map,0));
    vec2 p=vec2(uv.x*grid.x/grid.y,1.-uv.y);
    float multiplier=shadow?@shadow_width:1.;
    float radius=max(@thin_width,max(@medium_width,@thick_width))*multiplier/grid.y;
    uint node=0u,winner=0xffffffffu,winnerSegment=0xffffffffu;
    vec4 hit=vec4(0.);
    while(node<header.x) {
        vec4 bounds=uintBitsToFloat(@drawing[4u+2u*node]);uvec4 info=@drawing[5u+2u*node];
        if(info.z>winner || (info.z==winner && info.w>=winnerSegment)) {node=info.y;continue;}
        if(any(lessThan(p+radius,bounds.xy)) || any(greaterThan(p-radius,bounds.zw))) {node=info.y;continue;}
        if(node<header.y) {node=2u*node+1u;continue;}
        node=info.y;uint id=info.x;if(id>=header.z) continue;
        CannySegment s=@segments[id];uint chain=s.ids.x;
        if(chain>winner || (chain==winner && id>=winnerSegment)) continue;
        uint offset=4u+2u*header.x+2u*chain;
        uvec4 chainData=@drawing[offset],identity=@drawing[offset+1u];
        vec3 thresholds=@equalize==0?vec3(@short_length,@medium_length,@long_length):vec3(@drawing[@equalize].xyz);
        float length=float(chainData.x);
        uint thickness=length<thresholds.x?0u:length<thresholds.y?1u:length<thresholds.z?2u:3u;
        uvec3 key=uvec3(chainData.zw,identity.x);uint lo=0u,hi=@override_count;
        while(lo<hi) {uint mid=(lo+hi)/2u;if(cannyKeyLess(@styles[mid].key.xyz,key)) lo=mid+1u;else hi=mid;}
        vec4 selected=shadow?@shadow_color:@line_color;
        if(lo<@override_count && all(equal(@styles[lo].key.xyz,key))) {
            if(@styles[lo].key.w>0u) thickness=@styles[lo].key.w-1u;
            if(@styles[lo].color.a>=0.) selected=@styles[lo].color;
        }
        if(thickness==0u || (shadow && thickness!=3u)) continue;
        float width=(thickness==1u?@thin_width:thickness==2u?@medium_width:@thick_width)*multiplier/grid.y;
        if(width<=0.) continue;
        vec2 closest=cannyClosest(p,s);
        float position=s.control.w+closest.x*s.control.z,total=uintBitsToFloat(chainData.y);
        float fraction=1.;
        if(@end_shape!=0 && @end_length_type!=2 && total>0.) {
            float end=max(0.,min(position,total-position));
            fraction=clamp(@end_length_type==0?end/(total*@end_percent*.01):end*grid.y/@end_pixels,0.,1.);
        }
        if(@end_shape!=0) {if(@end_shape==2) fraction=2.*fraction-fraction*fraction;width*=mix(@end_thickness,1.,fraction);}
        if(closest.y<width*width) {winner=chain;winnerSegment=id;hit=selected;}
    }
    hit.a*=shadow?@shadow_opacity:@line_opacity;
    return hit;
}
