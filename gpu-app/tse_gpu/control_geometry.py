"""Small RuleOfThirds control geometry, ported from Line/Quadrilateral.java.

Coordinates here retain Java's Y-up convention. The shader/guide adapters convert
at their image boundaries; do not reflect the cached geometry a second time.
Only four corners and four anchors are prepared on CPU. Image evaluation,
splines, sampling and supersampling execute on the GPU.
"""
import math


def sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def intersect(a, b, c, d):
    ab, cd = sub(b, a), sub(d, c)
    determinant = cross(ab, cd)
    if abs(determinant) < 1e-10:
        raise ValueError('Rule of Thirds crop edges must intersect without collapsing.')
    t = cross(sub(c, a), cd) / determinant
    return a[0] + t * ab[0], a[1] + t * ab[1]


def distance(a, b, c, d, point):
    ab, cd = sub(b, a), sub(d, c)
    length = math.hypot(*ab)
    other_length = math.hypot(*cd)
    if min(length, other_length) < 1e-8:
        raise ValueError('Rule of Thirds crop must have positive area.')
    # Same orientation-sensitive parallel test as Line.isParallel.
    parallel = sum((ab[i]/length - cd[i]/other_length)**2 for i in (0,1)) < 1e-10
    if not parallel:
        vanishing = intersect(a, b, c, d)
        ray = sub(point, vanishing)
        if abs(cross(ray, ab)) < 1e-12:
            return 0.
        point = intersect(vanishing, point, a, c)
    denominator = cross(ab, sub(c, a))
    if abs(denominator) < 1e-10:
        raise ValueError('Rule of Thirds crop must have positive area.')
    return cross(ab, sub(point, a)) / denominator


def rule_geometry(node):
    left = ((node.lb, 0.), (node.lt, 1.))
    right = ((node.rb, 0.), (node.rt, 1.))
    lower = ((0., node.bl), (1., node.br))
    upper = ((0., node.tl), (1., node.tr))
    a = intersect(*left, *lower)
    b = intersect(*right, *lower)
    c = intersect(*right, *upper)
    d = intersect(*left, *upper)
    corners = (a,b,c,d)
    if any(cross(sub(corners[(i+1)%4], corners[i]),
                 sub(corners[(i+2)%4], corners[(i+1)%4])) <= 1e-8 for i in range(4)):
        raise ValueError('Rule of Thirds crop must be a convex, ordered quadrilateral.')
    points = ((node.px,node.py), (node.qx,node.qy), (node.rx,node.ry), (node.sx,node.sy))
    anchors = tuple((distance(a,d,b,c,p), distance(a,b,d,c,p)) for p in points)
    p,q,r,s = anchors
    if not all(.0001 < v < .9999 for point in anchors for v in point):
        raise ValueError('P, Q, R and S must stay inside the crop quadrilateral.')
    if not (p[0] < q[0] and s[0] < r[0] and p[1] < s[1] and q[1] < r[1]):
        raise ValueError('Rule of Thirds anchors must remain ordered P, Q, R, S.')
    return corners, anchors
