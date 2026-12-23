const float TAU = 6.283185307179586;

float sigma(float x) { return 2.0*x*x*x - 3.0*x*x + 1.0; }
float theta(vec2 p) { return dot(p,p) == 0.0 ? 0.0 : atan(p.x, p.y); }
void add_layer(inout vec4 acc, vec4 c) {
    acc += (1.0-acc.a) * vec4(c.rgb*c.a, c.a);
}
void sort_pair(inout float a, inout float b) {
    float lo = min(a,b), hi = max(a,b); a = lo; b = hi;
}

vec2 soft_square(vec2 p, float rotate, float power) {
    vec4 distances = abs(vec4(1.0-p.y, 1.0-p.x, p.y, p.x));
    float center = length(p-0.5);
    if (center == 0.0 || any(equal(distances, vec4(0))))
        return vec2(fract(rotate-0.125), 0.0);
    // Normalize reciprocal weights before exponentiation to avoid overflow.
    float scale = min(center, min(min(distances.x,distances.y), min(distances.z,distances.w)));
    vec4 weights = pow(vec4(scale)/distances, vec4(power));
    float wc = pow(scale/center, power);
    vec4 angles = vec4(p.x, 2.0-p.y, 3.0-p.x, 3.0+p.y) * (TAU/4.0);
    vec2 target = vec2(dot(sin(angles), weights), dot(cos(angles), weights));
    float total = dot(weights, vec4(1));
    return fract(vec2(theta(target)/TAU + rotate-0.125, total/(total+wc)));
}

// SSpline.evaluateMixed, including its linear-plus-cubic branch.
float spline_end(float x, float endpoint, float gradient, float ratio) {
    const float at = 1.0/3.0;
    float a = (at*gradient-endpoint)/(2.0*at*at*at);
    float c = (3.0*endpoint-at*gradient)/(2.0*at);
    float g = ratio*endpoint/at;
    if (c >= g) return a*x*x*x+c*x;
    float dx = (3.0*endpoint-3.0*g*at)/(gradient-g);
    float x3 = at-dx;
    if (x < x3) return x*g;
    float t = x-x3;
    float a2 = (gradient-g)/(3.0*dx*dx);
    return x3*g+a2*t*t*t+g*t;
}
float s_spline(float x, float lo, float hi, float ratio) {
    float gradient = (hi-lo)*3.0;
    if (x < 1.0/3.0) return spline_end(x,lo,gradient,ratio);
    if (x < 2.0/3.0) return mix(lo,hi,(x-1.0/3.0)*3.0);
    return 1.0-spline_end(1.0-x,1.0-hi,gradient,ratio);
}
