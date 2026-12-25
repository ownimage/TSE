#version 430
struct Segment {uvec4 ids;vec4 ends;vec4 control;vec4 bounds;vec4 metrics;uvec4 flags;};
layout(std430,binding=0) readonly buffer Geometry {Segment segments[];};
uniform vec2 output_size;
uniform vec4 region;
uniform float aspect;
uniform int mode;
out vec4 color;
out vec2 disc;
vec2 view(vec2 p) {p.x/=aspect;return (p-region.xy)/(region.zw-region.xy);}
vec2 bezier(vec2 a,vec2 b,vec2 c,float t) {return mix(mix(a,b,t),mix(b,c,t),t);}
void main() {
    Segment s=segments[gl_InstanceID];vec2 p0=view(s.ends.xy),p2=view(s.ends.zw),p1=view(s.control.xy);
    const vec2 corners[6]=vec2[6](vec2(0,-1),vec2(1,-1),vec2(1,1),vec2(0,-1),vec2(1,1),vec2(0,1));
    vec2 corner=corners[gl_VertexID%6],p;disc=vec2(0.);
    color=s.ids.w==1u?vec4(.12,.95,.77,1):vec4(1.,.68,.12,1.);
    if(mode==2) {
        int marker=gl_VertexID/6;p=marker==0?p0:marker==1?p2:p1;
        if(marker==2 && s.ids.w==0u) {gl_Position=vec4(2.,2.,0.,1.);return;}
        disc=vec2(corner.x*2.-1.,corner.y);p+=disc*3.5/output_size;
        color=marker==2?vec4(.9,.35,1.,1.):vec4(1.,.3,.18,1.);
    } else {
        int piece=gl_VertexID/6;vec2 a,b;
        if(mode==1) {
            a=piece==0?p0:p1;b=piece==0?p1:p2;color=vec4(.65,.48,.85,1.);
            if(s.ids.w==0u) {gl_Position=vec4(2.,2.,0.,1.);return;}
        } else {
            float t=float(piece)/48.,u=float(piece+1)/48.;
            a=s.ids.w==1u?bezier(p0,p1,p2,t):mix(p0,p2,t);
            b=s.ids.w==1u?bezier(p0,p1,p2,u):mix(p0,p2,u);
        }
        vec2 d=(b-a)*output_size,n=dot(d,d)>1e-12?normalize(vec2(-d.y,d.x)):vec2(1.,0.);
        p=mix(a,b,corner.x)+n*corner.y*(mode==1?.65:1.25)/output_size;
    }
    gl_Position=vec4(p*2.-1.,0.,1.);
}
