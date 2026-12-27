struct CannySegment {uvec4 ids;vec4 ends;vec4 control;vec4 bounds;vec4 metrics;uvec4 flags;};
struct CannyOverride {uvec4 key;vec4 color;};
struct CannyHit {vec4 color;uvec2 priority;};
double cannyPolynomial(dvec4 c,double t) {return ((c.x*t+c.y)*t+c.z)*t+c.w;}
dvec2 cannyBezier(dvec2 a,dvec2 b,dvec2 c,double t) {return mix(mix(a,b,t),mix(b,c,t),t);}
vec2 cannyClosest(vec2 point,CannySegment s) {
    dvec2 p=dvec2(point),p0=dvec2(s.ends.xy),p2=dvec2(s.ends.zw),p1=dvec2(s.control.xy);
    dvec2 a=p0-2.0*p1+p2,b=2.0*(p1-p0),d=p0-p;
    if(s.ids.w==0u || dot(a,a)<1e-24*max(1.0,dot(b,b))) {
        dvec2 delta=p2-p0;double q=dot(delta,delta),t=q>0.0?clamp(dot(p-p0,delta)/q,0.0,1.0):0.0;
        delta=p0+t*delta-p;return vec2(t,dot(delta,delta));
    }
    dvec4 c=dvec4(2.0*dot(a,a),3.0*dot(a,b),dot(b,b)+2.0*dot(a,d),dot(b,d));
    double cuts[4];int n=1;cuts[0]=0.0;
    double disc=c.y*c.y-3.0*c.x*c.z;
    if(disc>0.0) {
        double q=-c.y-(c.y>=0.0?1.0:-1.0)*sqrt(disc);
        double u=q/(3.0*c.x),v=q!=0.0?c.z/q:u;
        if(u>v) {double temp=u;u=v;v=temp;}
        if(u>0.0 && u<1.0) cuts[n++]=u;
        if(v>0.0 && v<1.0) cuts[n++]=v;
    }
    cuts[n++]=1.0;double best=dot(d,d),bestT=0.0;
    dvec2 delta=p2-p;double end=dot(delta,delta);if(end<best) {best=end;bestT=1.0;}
    for(int i=0;i<n-1;++i) {
        double lo=cuts[i],hi=cuts[i+1],fl=cannyPolynomial(c,lo),fh=cannyPolynomial(c,hi);
        delta=cannyBezier(p0,p1,p2,lo)-p;double distance=dot(delta,delta);
        if(distance<best) {best=distance;bestT=lo;}
        if((fl<0.0 && fh>0.0) || (fl>0.0 && fh<0.0)) {
            for(int j=0;j<36;++j) {
                double mid=(lo+hi)*0.5,f=cannyPolynomial(c,mid);
                if(f==0.0) {lo=mid;hi=mid;break;}
                if((fl<0.0 && f<0.0) || (fl>0.0 && f>0.0)) {lo=mid;fl=f;}else hi=mid;
            }
            double t=(lo+hi)*0.5;delta=cannyBezier(p0,p1,p2,t)-p;distance=dot(delta,delta);
            if(distance<best) {best=distance;bestT=t;}
        }
    }
    return vec2(bestT,best);
}
bool cannyKeyLess(uvec3 a,uvec3 b) {return a.x<b.x || (a.x==b.x && (a.y<b.y || (a.y==b.y && a.z<b.z)));}
