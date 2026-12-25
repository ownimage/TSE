// All fitting arithmetic uses square pixels; retained records use height units.
float cross2(vec2 a,vec2 b) { return a.x*b.y-a.y*b.x; }
float lineDistance2(vec2 p,vec2 a,vec2 b) {
    vec2 d=b-a;float q=dot(d,d);
    vec2 v=p-(a+(q>0.?clamp(dot(p-a,d)/q,0.,1.):0.)*d);return dot(v,v);
}
vec2 bezier(vec2 a,vec2 b,vec2 c,float t) { return mix(mix(a,b,t),mix(b,c,t),t); }
float polynomial(vec4 c,float t) { return ((c.x*t+c.y)*t+c.z)*t+c.w; }
float quadraticDistance2(vec2 p,vec2 p0,vec2 p1,vec2 p2) {
    vec2 a=p0-2.*p1+p2,b=2.*(p1-p0),d=p0-p;
    if(dot(a,a)<1e-12*max(1.,dot(b,b))) return lineDistance2(p,p0,p2);
    vec4 c=vec4(2.*dot(a,a),3.*dot(a,b),dot(b,b)+2.*dot(a,d),dot(b,d));
    // Isolate every stationary root in monotonic intervals, including endpoints.
    float cuts[4];int n=1;cuts[0]=0.;
    float disc=c.y*c.y-3.*c.x*c.z;
    if(disc>0.) {
        float r=sqrt(disc),u=(-c.y-r)/(3.*c.x),v=(-c.y+r)/(3.*c.x);
        if(u>0. && u<1.) cuts[n++]=u;
        if(v>0. && v<1.) cuts[n++]=v;
    }
    cuts[n++]=1.;float best=min(dot(d,d),dot(p2-p,p2-p));
    for(int i=0;i<n-1;++i) {
        float lo=cuts[i],hi=cuts[i+1],fl=polynomial(c,lo),fh=polynomial(c,hi);
        vec2 delta=bezier(p0,p1,p2,lo)-p;best=min(best,dot(delta,delta));
        if((fl<0. && fh>0.) || (fl>0. && fh<0.)) {
            for(int j=0;j<26;++j) {
                float mid=(lo+hi)*.5,f=polynomial(c,mid);
                if(f==0.) {lo=mid;hi=mid;break;}
                if((fl<0. && f<0.) || (fl>0. && f>0.)) { lo=mid;fl=f; } else hi=mid;
            }
            delta=bezier(p0,p1,p2,(lo+hi)*.5)-p;best=min(best,dot(delta,delta));
        }
    }
    return best;
}
