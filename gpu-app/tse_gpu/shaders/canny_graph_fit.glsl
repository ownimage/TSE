#version 430
layout(local_size_x=64) in;
// FIT_MATH
struct Task {
    uvec4 a; // phase,start,end,best endpoint
    uvec4 b; // line vertices,scan,corner,control candidate
    uvec4 c; // output count,valid best,corner candidate,unused
    vec4 error; // candidate max,sum,best corner score,midpoint min
    vec4 cp; // current control, best control
};
struct Segment { uvec4 ids;vec4 ends;vec4 control;vec4 bounds;vec4 metrics;uvec4 flags; };
layout(std430,binding=0) readonly buffer Chains { uvec4 chains[]; };
layout(std430,binding=1) readonly buffer Pixels { uint pixels[]; };
layout(std430,binding=2) buffer Tasks { Task tasks[]; };
layout(std430,binding=3) buffer Vertices { uvec4 vertices[]; };
layout(std430,binding=4) buffer Segments { Segment segments[]; };
layout(std430,binding=5) buffer LineCounts {uint line_counts[];};
layout(std430,binding=6) buffer State { uint state[]; };
uniform uint count,base;
uniform ivec2 size;
uniform float tolerance,preference;
uniform int mode;
uniform bool lines_only;
uniform bool constraints_enabled;
uniform usampler2D authored_constraints;
// Keep continuation mutations private to lane zero. Publish whole vectors at
// event boundaries: component stores into a shared struct are miscompiled by
// Mesa's D3D12 path (one component overwrites the complete shared vector).
Task t;
shared uvec4 taskA,taskB,taskC;
shared vec4 taskError,taskCP;
void publishTask(){taskA=t.a;taskB=t.b;taskC=t.c;taskError=t.error;taskCP=t.cp;}
void receiveTask(){t.a=taskA;t.b=taskB;t.c=taskC;t.error=taskError;t.cp=taskCP;}
shared uvec4 head;
shared bool reversed;
shared float sums[64],maxima[64],minima[64];
vec2 point(uint i) { uint p=pixels[head.x+(reversed?head.y-1u-i:i)];return vec2(p%uint(size.x),p/uint(size.x))+.5; }
uint constraint(uint i){return constraints_enabled?texelFetch(authored_constraints,ivec2(point(i)),0).r:0u;}
int direction(uint a,uint b) {
    ivec2 d=ivec2(int(b%uint(size.x))-int(a%uint(size.x)),int(b/uint(size.x))-int(a/uint(size.x)));
    if(d.y<0) return d.x+1;if(d.x>0) return d.y+3;if(d.y>0) return 6-d.x;return 7;
}
vec2 tangent(uint i) { return point(min(i+3u,head.y-1u))-point(i>3u?i-3u:0u); }
bool intersection(vec2 p,vec2 a,vec2 q,vec2 b,out vec2 result) {
    float det=cross2(a,b);
    if(abs(det)<1e-7*max(1.,length(a)*length(b))) return false;
    result=p+a*(cross2(q-p,b)/det);return !any(isnan(result)) && !any(isinf(result));
}
void emitSegment(uint chain,uint end,vec2 cp,uint kind) {
    if(end<=t.a.y || end>=head.y || t.c.x>=head.y-1u) { atomicOr(state[1],1u);t.a.x=9u;return; }
    Segment s;s.ids=uvec4(chain,t.a.y,end,kind);s.ends=vec4(point(t.a.y),point(end));
    float length=kind==1u?length(cp-s.ends.xy)+length(s.ends.zw-cp):length(s.ends.zw-s.ends.xy);
    float start=t.c.x>0u?segments[head.x+t.c.x-1u].control.z+segments[head.x+t.c.x-1u].control.w:0.;
    s.control=vec4(cp,length,start);s.bounds=vec4(0.);s.metrics=vec4(0.);s.flags=uvec4(uint(reversed),constraint(t.a.y)&1u,constraint(end)&1u,0u);
    segments[head.x+t.c.x++]=s;t.a.y=end;t.a.w=end;t.c.y=0u;
}
void nextCorner() {
    if(t.b.z+2u>=t.b.x) { t.a.x=10u;t.b.y=1u;t.error.z=0.;return; }
    uint a=vertices[head.x+t.b.z].x,b=vertices[head.x+t.b.z+1u].x,c=vertices[head.x+t.b.z+2u].x;
    if((constraint(b)&1u)!=0u){t.a.x=15u;return;}
    t.c.z=(a+b)/2u+1u;t.a.x=2u;t.b.y=a;t.error=vec4(0.,0.,0.,1e30);
}
void curveCandidate(uint chain) {
    if(t.a.z>=head.y || t.a.z>t.c.w) {
        uint end=t.a.w,kind=t.c.y;
        if(kind==0u) {
            end=t.c.w;
            if(t.c.x>0u) for(uint i=0u;i<t.b.x;++i) if(vertices[head.x+i].y>t.a.y) {end=vertices[head.x+i].y;break;}
        }
        end=min(end,t.c.w);
        if(t.c.x>0u && head.y-t.a.y-1u==1u) kind=0u;
        emitSegment(chain,end,t.cp.zw,kind);
        if(t.a.y==head.y-1u || t.a.x==9u) {t.a.x=8u;t.b.y=0u;return;}
        t.a.z=t.a.y+1u;t.b.w=0u;t.a.x=constraints_enabled?12u:5u;t.b.y=t.a.y+1u;t.error.w=float(head.y-1u);t.c.w=head.y-1u;return;
    }
    if((constraint(t.a.z)&2u)!=0u && t.a.z<head.y-1u){++t.a.z;t.b.w=0u;return;}
    vec2 p0=point(t.a.y),p2=point(t.a.z),cp;bool valid=false;
    if(t.c.x==0u) {
        vec2 ab=p2-p0,n=vec2(-ab.y,ab.x),c,e;
        if(intersection(p2,tangent(t.a.z),p0+.25*ab,n,c) && intersection(p2,tangent(t.a.z),p0+.75*ab,n,e)) {
            uint j=t.b.w;float fraction=float(10+((j&1u)==0u?int((j+1u)/2u):-int((j+1u)/2u)))/20.;
            cp=mix(c,e,fraction);valid=true;
        }
    } else {
        Segment previous=segments[head.x+t.c.x-1u];
        vec2 dir=previous.ids.w==1u?previous.ends.zw-previous.control.xy:previous.ends.zw-previous.ends.xy;
        valid=intersection(p2,tangent(t.a.z),p0,dir,cp);
    }
    vec2 a=p0-2.*cp+p2,lower=min(min(p0,p2),cp),upper=max(max(p0,p2),cp);
    valid=valid && dot(a,a)>1e-10*max(1.,dot(p2-p0,p2-p0)) && lower.x>0. && upper.x<float(size.x) && lower.y>0. && lower.y<float(size.y);
    if(valid) { t.cp.xy=cp;t.b.y=t.a.y;t.error=vec4(0.,0.,t.error.z,1e30);t.a.x=6u; }
    else {if(t.c.x==0u && t.b.w<20u) ++t.b.w;else {++t.a.z;t.b.w=0u;}}
}
void main() {
    uint chain=base+gl_WorkGroupID.x,lane=gl_LocalInvocationID.x;if(chain>=count) return;
    if(lane==0u) { head=chains[2u*chain];t=tasks[chain];
        reversed=head.y>0u && chains[2u*chain+1u].y!=0u && (chains[2u*chain+1u].w&0x80000000u)==0u && direction(pixels[head.x],pixels[head.x+head.y-2u])<direction(pixels[head.x],pixels[head.x+1u]);
        if(mode==0 || mode==2 || mode==3) {t.a=uvec4(mode==0?1u:mode==3?10u:4u,0u,1u,0u);t.b=uvec4(mode==0?1u:line_counts[chain],mode==3?1u:0u,0u,0u);t.c=uvec4(0u);t.error=vec4(0.);t.cp=vec4(0.);if(mode==0 && head.y>0u) vertices[head.x]=uvec4(0u);if(head.y<=1u) {t.a.x=9u;t.b.x=head.y;if(mode==0) line_counts[chain]=head.y;}}
    }
    if(lane==0u)publishTask();barrier();receiveTask();
    if(mode!=1) {if(lane==0u) tasks[chain]=t;return;}
    for(int event=0;event<1024;++event) {
        if(t.a.x==9u) break;
        uint phase=t.a.x;
        if(phase==1u || phase==2u || phase==3u || phase==6u || phase==7u || phase==8u || phase==12u) {
            float sum=0.,mx=0.,mn=1e30;uint i=t.b.y+lane,stop=0u;
            if(phase==1u || phase==6u) stop=t.a.z;
            if(phase==2u || phase==3u) stop=vertices[head.x+t.b.z+2u].x;
            if(phase==7u) stop=head.y-1u;
            if(phase==8u) stop=segments[head.x+t.c.z].ids.z;
            if(phase==12u){stop=head.y-1u;mn=float(stop);}
            if(i<=stop) {
                float d=0.;
                if(phase==1u) d=lineDistance2(point(i),point(t.a.y),point(t.a.z));
                if(phase==2u || phase==3u) {
                    uint a=vertices[head.x+t.b.z].x,b=vertices[head.x+t.b.z+1u].x;
                    uint join=phase==2u?b:t.c.z;
                    d=i<=join?lineDistance2(point(i),point(a),point(b)):lineDistance2(point(i),point(join),point(stop));
                    // Both legacy sums include the join pixel.
                    if(i==join) d+=lineDistance2(point(i),point(join),point(stop));
                }
                if(phase==6u) d=quadraticDistance2(point(i),point(t.a.y),t.cp.xy,point(t.a.z));
                if(phase==7u) { vec2 delta=point(i)-bezier(point(t.a.y),t.cp.xy,point(t.a.z),.5);mn=dot(delta,delta); }
                if(phase==8u) {Segment s=segments[head.x+t.c.z];d=s.ids.w==1u?quadraticDistance2(point(i),s.ends.xy,s.control.xy,s.ends.zw):lineDistance2(point(i),s.ends.xy,s.ends.zw);}
                if(phase==12u && i>t.a.y && (constraint(i)&1u)!=0u)mn=float(i);
                mx=d;sum=d;
            }
            sums[lane]=sum;maxima[lane]=mx;minima[lane]=mn;barrier();
            for(uint stride=32u;stride>0u;stride>>=1u) {if(lane<stride) {sums[lane]+=sums[lane+stride];maxima[lane]=max(maxima[lane],maxima[lane+stride]);minima[lane]=min(minima[lane],minima[lane+stride]);}barrier();}
            if(lane==0u) {
                t.error.x=max(t.error.x,maxima[0]);t.error.y+=sums[0];t.error.w=min(t.error.w,minima[0]);t.b.y+=64u;
                bool complete=t.b.y>stop;
                if(phase==1u && (complete || t.error.x>tolerance*tolerance)) {
                    bool good=t.error.x<=tolerance*tolerance;
                    bool omitted=(constraint(t.a.z)&2u)!=0u && t.a.z<head.y-1u;
                    if(good && !omitted) t.a.w=t.a.z;
                    if((!good || t.a.z==head.y-1u || (constraint(t.a.z)&1u)!=0u) && !omitted) {
                        if(t.a.w<=t.a.y && constraints_enabled)t.a.w=t.a.z;
                        if(t.a.w<=t.a.y) {atomicOr(state[1],2u);t.a.x=9u;}
                        else {vertices[head.x+t.b.x++]=uvec4(t.a.w,t.a.w,0u,0u);t.a.y=t.a.w;
                            if(t.a.y==head.y-1u) {t.b.z=0u;nextCorner();}else t.a.z=t.a.y+1u;}
                    } else ++t.a.z;
                    if(t.a.x==1u) {t.b.y=t.a.y;t.error.x=0.;t.error.y=0.;}
                }
                if((phase==2u || phase==3u) && complete) {
                    uint a=vertices[head.x+t.b.z].x,b=vertices[head.x+t.b.z+1u].x,c=vertices[head.x+t.b.z+2u].x;
                    if(phase==2u) {t.error.z=t.error.y;vertices[head.x+t.b.z+1u].y=b;}
                    else if((constraint(t.c.z)&2u)==0u && t.error.y<t.error.z) {t.error.z=t.error.y;vertices[head.x+t.b.z+1u].y=t.c.z;}
                    if(phase==3u) ++t.c.z;
                    if((a+b)/2u>=b || (b+c)/2u<=b || t.c.z>=(b+c)/2u) {++t.b.z;nextCorner();}
                    else {t.a.x=3u;t.b.y=vertices[head.x+t.b.z].y;t.error.x=0.;t.error.y=0.;}
                }
                if(phase==6u && (complete || t.error.x>tolerance*tolerance*preference*preference)) {
                    if(t.error.x<=tolerance*tolerance*preference*preference) {
                        if(t.c.x==0u) {t.c.y=1u;t.a.w=t.a.z;t.cp.zw=t.cp.xy;++t.a.z;t.b.w=0u;t.a.x=5u;}
                        else {t.a.x=7u;t.b.y=0u;t.error.w=1e30;}
                    } else {t.a.x=5u;if(t.c.x==0u && t.b.w<20u) ++t.b.w;else {++t.a.z;t.b.w=0u;}}
                }
                if(phase==7u && complete) {
                    if(t.error.w<tolerance*tolerance*preference*preference) {t.c.y=1u;t.a.w=t.a.z;t.cp.zw=t.cp.xy;}
                    ++t.a.z;t.a.x=5u;
                }
                if(phase==8u && complete) {
                    Segment s=segments[head.x+t.c.z];s.metrics.xy=vec2(sqrt(t.error.x),t.error.y);segments[head.x+t.c.z]=s;
                    ++t.c.z;
                    if(t.c.z==t.c.x) t.a.x=9u;
                    else {t.b.y=segments[head.x+t.c.z].ids.y;t.error.xy=vec2(0.);}
                }
                if(phase==12u && complete){t.c.w=uint(t.error.w);t.a.z=min(t.a.z,t.c.w);t.a.x=5u;}
            }
        } else if(lane==0u) {
            if(phase==10u) {
                uint j=t.b.y;float len=length(point(vertices[head.x+j].y)-point(vertices[head.x+j-1u].y));
                vertices[head.x+j-1u].zw=floatBitsToUint(vec2(len,t.error.z));t.error.z+=len;
                if(++t.b.y==t.b.x) t.a.x=4u;
            } else if(phase==4u) {
                if(lines_only) {line_counts[chain]=t.b.x;t.a.x=9u;}
                else {
                t.a=uvec4(constraints_enabled?12u:5u,0u,4u,0u);t.c=uvec4(0u,0u,0u,head.y-1u);t.b.w=0u;t.b.y=1u;t.error.w=float(head.y-1u);
                if(head.y<=4u) {
                    for(uint j=1u;j<t.b.x;++j) emitSegment(chain,vertices[head.x+j].y,vec2(0.),0u);
                    t.a.x=8u;t.c.z=0u;t.b.y=0u;t.error.xy=vec2(0.);
                }
                }
            } else if(phase==5u) {
                curveCandidate(chain);
                if(t.a.x==8u) {t.c.z=0u;t.b.y=0u;t.error.xy=vec2(0.);}
            } else if(phase==15u){++t.b.z;nextCorner();
            }
        }
        if(lane==0u)publishTask();barrier();receiveTask();
    }
    if(lane==0u) {tasks[chain]=t;if(t.a.x!=9u) atomicAdd(state[0],1u);}
}
