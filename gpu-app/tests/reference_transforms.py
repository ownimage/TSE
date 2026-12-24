"""Test-only scalar translations of executable Java formulas.

These are correctness oracles, never imported by the application. In particular,
stretch uses the original small linear systems and RuleOfThirds uses Java's
line/projection construction, independently of the application's preparation.
"""
import math

from tse_gpu.transforms import (Wrap, Crop, Border, CircleMask, Rotate, Polar,
    SquarePolar, SoftSquarePolar, LayerCake, QuadSpace, VariableStretch3, RuleOfThirds, CannyEdge)


def solve(matrix, rhs):
    rows = [list(row) + [value] for row, value in zip(matrix, rhs)]
    n = len(rows)
    for col in range(n):
        pivot = max(range(col,n), key=lambda i: abs(rows[i][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        divisor = rows[col][col]
        rows[col] = [v/divisor for v in rows[col]]
        for i in range(n):
            if i != col:
                factor = rows[i][col]
                rows[i] = [v-factor*w for v,w in zip(rows[i], rows[col])]
    return tuple(row[-1] for row in rows)


def subtract(a,b):
    return tuple(x-y for x,y in zip(a,b))


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def intersection(a,b,c,d):
    ab, cd = subtract(b,a), subtract(d,c)
    t,_ = solve(((ab[0],-cd[0]),(ab[1],-cd[1])), subtract(c,a))
    return tuple(x+t*y for x,y in zip(a,ab))


def project(a,b,c,d,p):
    ab, cd = subtract(b,a), subtract(d,c)
    normal = ab[1], -ab[0]
    cross = ab[0]*cd[1]-ab[1]*cd[0]
    if abs(cross) > 1e-10:
        vanishing = intersection(a,b,c,d)
        p = intersection(vanishing,p,a,c)
    return (dot(p,normal)-dot(a,normal))/(dot(c,normal)-dot(a,normal))


def rule_setup(n):
    left, right = ((n.lb,0),(n.lt,1)), ((n.rb,0),(n.rt,1))
    bottom, top = ((0,n.bl),(1,n.br)), ((0,n.tl),(1,n.tr))
    a,b = intersection(*left,*bottom), intersection(*right,*bottom)
    c,d = intersection(*right,*top), intersection(*left,*top)
    points = ((n.px,n.py),(n.qx,n.qy),(n.rx,n.ry),(n.sx,n.sy))
    anchors = tuple((project(a,d,b,c,p), project(a,b,d,c,p)) for p in points)
    return (a,b,c,d), anchors


def spline(value, lo, hi, ratio):
    gradient = (hi-lo)/(2/3-1/3)

    def mixed(x, endpoint):
        at = 1/3
        a = (at*gradient-endpoint)/(2*at**3)
        c = (3*endpoint-at*gradient)/(2*at)
        g = ratio*endpoint/at
        if c >= g:
            return a*x**3+c*x
        dx = (3*endpoint-3*g*at)/(gradient-g)
        x3 = at-dx
        if x < x3:
            return x*g
        a2 = (gradient*dx-g*dx)/(3*dx**3)
        return x3*g + a2*(x-x3)**3 + g*(x-x3)

    if value < 1/3:
        return mixed(value,lo)
    if value < 2/3:
        return lo + (value-1/3)/(2/3-1/3)*(hi-lo)
    return 1-mixed(1-value,1-hi)


def sigma(x):
    return 2*x**3-3*x*x+1


def quantize(x):
    return math.floor(min(1,max(0,x))*255+.5)/255


def mapping(n, point):
    if not n.enabled:
        return point,None
    # Independently reproduce PictureType/GrafittiImp's Y-up boundary, rather
    # than importing the application's transform-orientation registry.
    y_up = isinstance(n,(Rotate,Polar,SquarePolar,SoftSquarePolar,LayerCake,
                         VariableStretch3,RuleOfThirds))
    if y_up:
        point = point[0],1-point[1]
    result,layer = native_mapping(n,point)
    return ((result[0],1-result[1]) if y_up else result),layer


def native_mapping(n, point):
    x,y = point
    layer = None
    if isinstance(n,CannyEdge):
        # These stateless formula tests supply no generated drawing.
        return point,None
    if isinstance(n, Wrap):
        x = (x+n.offset)%1
    elif isinstance(n, (Crop,Border)):
        if isinstance(n, Border):
            if y < n.top or y > n.bottom or x < n.left or x > n.right:
                layer = n.color
            x,y = (x-n.left)/(n.right-n.left), (y-n.top)/(n.bottom-n.top)
        else:
            x,y = n.left+x*(n.right-n.left), n.top+y*(n.bottom-n.top)
    elif isinstance(n, CircleMask):
        r, outer = math.hypot(x-.5,y-.5), n.diameter/2
        inner = outer*n.blend
        if r > outer:
            layer = n.color
        elif r > inner:
            alpha = sigma(1-(r-inner)/(outer-inner))
            layer = tuple(quantize(v*255/256) for v in n.color[:3]) + (quantize(alpha),)
    elif isinstance(n, Rotate):
        turns = (n.turns,0,.25,.75,.5)[n.preset]
        if n.point:
            c,s = math.cos(turns*math.tau), math.sin(turns*math.tau)
            dx,dy = x-.5,y-.5
            if n.extend:
                scale = max(abs(c-s),abs(c+s))
                dx,dy = dx*scale,dy*scale
            x,y = .5+dx*c-dy*s,.5+dy*c+dx*s
            if not (0 <= x <= 1 and 0 < y <= 1):
                layer = n.color
        else:
            x = (x+turns)%1
    elif isinstance(n, (Polar,SquarePolar)):
        dx,dy = x-.5,y-.5
        if dx == dy == 0:
            x,y = 0.,0.  # Explicit stable center for the legacy atan(0/0) case.
        else:
            theta = math.atan2(dx,dy)
            if isinstance(n, Polar):
                r, turn = 2*math.hypot(dx,dy), n.rotate
            else:
                r = math.hypot(dx,dy)/(.5/max(abs(math.sin(theta)),abs(math.cos(theta))))
                turn = n.rotate/360
            if r >= 1:
                layer = n.color
            else:
                x,y = (theta/math.tau+turn)%1,r
    elif isinstance(n, SoftSquarePolar):
        distances = (abs(1-y),abs(1-x),abs(y),abs(x))
        center = math.hypot(x-.5,y-.5)
        if center == 0 or 0 in distances:
            x,y = (n.rotate-.125)%1,0.
        else:
            weights = [1/d**n.power for d in distances]
            wc = 1/center**n.power
            angles = (x*math.pi/2, math.pi/2+(1-y)*math.pi/2,
                      math.pi+(1-x)*math.pi/2, 3*math.pi/2+y*math.pi/2)
            target = (sum(math.sin(a)*w for a,w in zip(angles,weights)),
                      sum(math.cos(a)*w for a,w in zip(angles,weights)))
            x = (math.atan2(*target)/math.tau+n.rotate-.125)%1
            y = (sum(weights)/(sum(weights)+wc))%1
    elif isinstance(n, LayerCake):
        x *= .5 if n.half_width else 1
        if y <= n.cutoff:
            y /= n.cutoff
        else:
            y = (1-y)/(1-n.cutoff)
            if n.mirror:
                x = 1-x
            if n.half_turn:
                x += .5
        x %= 1
    elif isinstance(n, QuadSpace):
        dividers = sorted((n.one,n.two,n.three,n.four))
        dividers.append(dividers[0]+1)
        segment = 0 if x < .25 else 1 if x < .5 else 2 if x < .75 else 3
        ratio = (x-.25*segment)/.25
        x = (dividers[segment]+ratio*(dividers[segment+1]-dividers[segment]))%1
    elif isinstance(n, VariableStretch3):
        m,c = solve(((n.lowest,1),(n.highest,1)), (n.low,n.high))
        lower = solve(((2*n.lowest,1),(n.lowest*n.lowest,n.lowest)), (m,n.low))
        upper = solve(((1,1,1),(2*n.highest,1,0),(n.highest**2,n.highest,1)),
                      (n.cutoff,m,n.high))
        yin = y
        if y > n.highest:
            y = upper[0]*y*y+upper[1]*y+upper[2]
        elif y > n.lowest:
            y = m*y+c
        else:
            y = lower[0]*y*y+lower[1]*y
        if n.restrict_width:
            distance = min(abs(x-n.center),abs(n.center-x+1),abs(n.center-x-1))
            if distance >= n.width:
                if distance < n.width+n.blend:
                    s = sigma((distance-n.width)/n.blend)
                    y = s*y+(1-s)*yin
                else:
                    y = yin
    elif isinstance(n, RuleOfThirds):
        (a,b,c,d),(p,q,r,s) = rule_setup(n)
        ty,tx = min(1,max(0,(y-1/3)*3)), min(1,max(0,(x-1/3)*3))
        mix = lambda a,b,t: a+(b-a)*t
        fx = spline(x,mix(p[0],s[0],ty),mix(q[0],r[0],ty),n.gradient)
        fy = spline(y,mix(p[1],q[1],tx),mix(s[1],r[1],tx),n.gradient)
        x,y = (mix(mix(a[i],b[i],fx),mix(d[i],c[i],fx),fy) for i in (0,1))
    else:
        raise AssertionError(type(n))
    return (x,y),layer


def reference_image(image, size, nodes, samples):
    width,height = image.size

    def fetch(x,y):
        color = tuple(c/255 for c in image.getpixel((x%width,min(height-1,max(0,y)))))
        return tuple(c*color[3] for c in color[:3])+(color[3],)

    def sample(point):
        px,py = point[0]*width-.5,point[1]*height-.5
        ix,iy = math.floor(px),math.floor(py)
        fx,fy = px-ix,py-iy
        colors = (fetch(ix,iy),fetch(ix+1,iy),fetch(ix,iy+1),fetch(ix+1,iy+1))
        weights = ((1-fx)*(1-fy),fx*(1-fy),(1-fx)*fy,fx*fy)
        return tuple(sum(c[i]*w for c,w in zip(colors,weights)) for i in range(4))

    pixels = []
    for row in range(size[1]):
        for col in range(size[0]):
            total = [0.]*4
            for sy in range(samples):
                for sx in range(samples):
                    point = ((col+(sx+.5)/samples)/size[0],(row+(sy+.5)/samples)/size[1])
                    acc = [0.]*4
                    for node in reversed(nodes):
                        point,layer = mapping(node,point)
                        if layer:
                            factor = (1-acc[3])*layer[3]
                            acc = [acc[i]+factor*layer[i] for i in range(3)]+[acc[3]+factor]
                        if acc[3] >= 1:
                            break
                    else:
                        source = sample(point)
                        factor = 1-acc[3]
                        acc = [v+factor*c for v,c in zip(acc,source)]
                    total = [v+c/(samples*samples) for v,c in zip(total,acc)]
            straight = [v/total[3] if total[3] else 0 for v in total[:3]]+[total[3]]
            pixels.append(tuple(round(quantize(v)*255) for v in straight))
    return pixels
