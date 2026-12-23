"""Small control geometry in selected-node input/output coordinates.

These are vector UI guides, never CPU image transformations. The same immutable
parameter classes validate image dragging and numeric control edits.
"""
from dataclasses import dataclass, replace
import math

from .transforms import (PARAMETERS, Wrap, Crop, Border, CircleMask, Rotate, Polar,
    SquarePolar, SoftSquarePolar, LayerCake, QuadSpace, VariableStretch3, RuleOfThirds,
    Y_UP_TRANSFORMS)


@dataclass(frozen=True)
class Guide:
    key: str
    points: tuple
    label: str = ''
    draggable: bool = True
    handle: bool = False


def guides(node, side):
    """Return top-left image positions, including for Y-up height parameters."""
    if node is None or not node.enabled:
        return ()
    items = _native_guides(node,side)
    if type(node) in Y_UP_TRANSFORMS:
        return tuple(replace(item,points=tuple((x,1-y) for x,y in item.points)) for item in items)
    return items


def _native_guides(node, side):
    if node is None:
        return ()
    result = []

    def line(key, points, label='', draggable=True):
        result.append(Guide(key, tuple(points), label, draggable))

    def point(key, position, label):
        result.append(Guide(key, (position,), label, True, True))

    def vertical(key, x, label, draggable=True):
        line(key, ((x,0),(x,1)), label, draggable)

    def horizontal(key, y, label, draggable=True):
        line(key, ((0,y),(1,y)), label, draggable)

    def circle(key, radius, label='', draggable=True):
        line(key, ((.5+radius*math.cos(i*math.tau/96), .5+radius*math.sin(i*math.tau/96))
                   for i in range(97)), label, draggable)

    if (isinstance(node, Crop) and side == 'before') or (isinstance(node, Border) and side == 'after'):
        for name in ('left','right'):
            vertical(name, getattr(node,name), name.capitalize())
        for name in ('top','bottom'):
            horizontal(name, getattr(node,name), name.capitalize())
        for key,x,y in (('left,top',node.left,node.top), ('right,top',node.right,node.top),
                        ('right,bottom',node.right,node.bottom), ('left,bottom',node.left,node.bottom)):
            point(key,(x,y),'')
        point('move',((node.left+node.right)/2,(node.top+node.bottom)/2),'Move')
    elif isinstance(node, CircleMask) and side == 'after':
        radius, inner = node.diameter/2, node.diameter/2*node.blend
        circle('diameter',radius)
        circle('blend',inner)
        point('diameter',(.5+radius,.5),'Diameter')
        if radius > 0:
            point('blend',(.5,.5-inner),'Blend')
    elif isinstance(node, Wrap) or isinstance(node, Rotate) and not node.point:
        turns = node.offset if isinstance(node,Wrap) else (node.turns,0,.25,.75,.5)[node.preset]
        vertical('rotation', turns % 1 if side == 'before' else (-turns) % 1,
                 'Offset' if isinstance(node,Wrap) else 'Rotation',
                 not isinstance(node,Rotate) or node.preset == 0)
    elif isinstance(node, Rotate) and side == 'after':
        turns = (node.turns,0,.25,.75,.5)[node.preset]
        angle = -turns*math.tau
        c,s = math.cos(angle),math.sin(angle)
        end = (.5+.4*c,.5+.4*s)
        line('rotation',((.5,.5),end),'',node.preset == 0)
        if node.preset == 0:
            point('rotation',end,'Rotation')
        scale = max(abs(c-s),abs(c+s)) if node.extend else 1.
        corners = tuple((.5+(x*c-y*s)/scale,.5+(x*s+y*c)/scale)
                        for x,y in ((-.5,-.5),(.5,-.5),(.5,.5),(-.5,.5),(-.5,-.5)))
        line('extent',corners,'Source boundary',False)
    elif isinstance(node,(Polar,SquarePolar,SoftSquarePolar)):
        turns = node.rotate/360 if isinstance(node,SquarePolar) else node.rotate
        offset = .125 if isinstance(node,SoftSquarePolar) else 0.
        if side == 'before':
            vertical('rotation',(turns-offset)%1,'Rotation seam')
        elif not isinstance(node,SoftSquarePolar):
            angle = -turns*math.tau
            dx,dy = math.sin(angle),math.cos(angle)
            radius = .5/max(abs(dx),abs(dy)) if isinstance(node,SquarePolar) else .5
            end = (.5+radius*dx,.5+radius*dy)
            line('rotation',((.5,.5),end))
            point('rotation',end,'Rotation')
            if isinstance(node,Polar):
                circle('extent',.5,draggable=False)
    elif isinstance(node,LayerCake) and side == 'after':
        horizontal('cutoff',node.cutoff,'Cutoff')
    elif isinstance(node,QuadSpace):
        if side == 'before':
            for name in ('one','two','three','four'):
                vertical(name,getattr(node,name),name.capitalize())
        else:
            for i in (1,2,3):
                vertical('quarter',i/4,f'{i}/4',False)
    elif isinstance(node,VariableStretch3):
        if side == 'before':
            for name in ('low','high','cutoff'):
                horizontal(name,getattr(node,name),name.capitalize())
        else:
            for name in ('lowest','highest'):
                horizontal(name,getattr(node,name),name.capitalize())
            if node.restrict_width:
                vertical('center',node.center,'Center')
                for sign in (-1,1):
                    vertical('width',(node.center+sign*node.width)%1,'Width')
                    if node.width+node.blend < .5:
                        vertical('blend',(node.center+sign*(node.width+node.blend))%1,'Blend')
    elif isinstance(node,RuleOfThirds):
        if side == 'before':
            for key,a,b in (('bottom',(0,node.bl),(1,node.br)),('top',(0,node.tl),(1,node.tr)),
                            ('left',(node.lb,0),(node.lt,1)),('right',(node.rb,0),(node.rt,1))):
                line(key,(a,b),'',False)
            for name,position,label in (('bl',(0,node.bl),'Bottom left'),('br',(1,node.br),'Bottom right'),
                    ('tl',(0,node.tl),'Top left'),('tr',(1,node.tr),'Top right'),
                    ('lb',(node.lb,0),'Left at bottom'),('lt',(node.lt,1),'Left at top'),
                    ('rb',(node.rb,0),'Right at bottom'),('rt',(node.rt,1),'Right at top')):
                point(name,position,label)
            positions = tuple((getattr(node,n+'x'),getattr(node,n+'y')) for n in 'pqrs')
            line('anchors',positions+(positions[0],),'',False)
            for name,position in zip('pqrs',positions):
                point(name,position,name.upper())
        else:
            for fraction in (1/3,2/3):
                vertical('third',fraction,'',False)
                horizontal('third',fraction,'',False)
    return tuple(result)


def drag_changes(node, key, side, start, position):
    """Translate top-left image mouse coordinates into parameter values."""
    if not node.enabled:
        return {}
    if type(node) in Y_UP_TRANSFORMS:
        start = start[0],1-start[1]
        position = position[0],1-position[1]
    x,y = position
    changes = {}
    if isinstance(node,(Crop,Border)):
        if key == 'move':
            dx = min(1-node.right,max(-node.left,x-start[0]))
            dy = min(1-node.bottom,max(-node.top,y-start[1]))
            changes = dict(left=node.left+dx,right=node.right+dx,top=node.top+dy,bottom=node.bottom+dy)
        else:
            for name in key.split(','):
                value = x if name in ('left','right') else y
                if name in ('left','top'):
                    value = min(value,getattr(node,'right' if name == 'left' else 'bottom')-.001)
                else:
                    value = max(value,getattr(node,'left' if name == 'right' else 'top')+.001)
                changes[name] = value
    elif isinstance(node,CircleMask):
        radius = math.hypot(x-.5,y-.5)
        changes[key] = 2*radius if key == 'diameter' else radius/(node.diameter/2) if node.diameter else 0.
    elif isinstance(node,Wrap):
        changes['offset'] = x if side == 'before' else (-x)%1
    elif isinstance(node,Rotate):
        if node.preset != 0:
            return {}
        if node.point and math.hypot(x-.5,y-.5) < 1e-6:
            return {}
        changes['turns'] = (-math.atan2(y-.5,x-.5)/math.tau)%1 if node.point else (x if side == 'before' else (-x)%1)
    elif isinstance(node,(Polar,SquarePolar,SoftSquarePolar)):
        if side == 'before':
            turns = (x+(.125 if isinstance(node,SoftSquarePolar) else 0.))%1
        else:
            if math.hypot(x-.5,y-.5) < 1e-6:
                return {}
            turns = (-math.atan2(x-.5,y-.5)/math.tau)%1
        changes['rotate'] = turns*360 if isinstance(node,SquarePolar) else turns
    elif isinstance(node,LayerCake):
        changes['cutoff'] = y
    elif isinstance(node,QuadSpace):
        changes[key] = x
    elif isinstance(node,VariableStretch3):
        if key in ('low','high','cutoff','lowest','highest'):
            changes[key] = y
            if key in ('low','lowest'):
                changes[key] = min(y,getattr(node,'high' if key == 'low' else 'highest')-.001)
            if key in ('high','highest'):
                changes[key] = max(y,getattr(node,'low' if key == 'high' else 'lowest')+.001)
        elif key == 'center':
            changes[key] = x
        else:
            distance = min(abs(x-node.center),abs(node.center-x+1),abs(node.center-x-1))
            changes[key] = distance if key == 'width' else distance-node.width
    elif isinstance(node,RuleOfThirds):
        if key in 'pqrs' and len(key) == 1:
            changes = {key+'x':x,key+'y':y}
        else:
            changes[key] = y if key in ('tl','tr','bl','br') else x
    specs = PARAMETERS[type(node)]
    return {name:round(min(specs[name].maximum,max(specs[name].minimum,value)),3)
            for name,value in changes.items()}


def constrain_changes(node, changes):
    """Stop a fast drag at the valid boundary, including RuleOfThirds geometry."""
    try:
        replace(node,**changes)
        return changes
    except ValueError:
        pass
    lo,hi,best = 0.,1.,{}
    for _ in range(16):
        fraction = (lo+hi)/2
        candidate = {name:round(getattr(node,name)+(value-getattr(node,name))*fraction,3)
                     for name,value in changes.items()}
        try:
            replace(node,**candidate)
        except ValueError:
            hi = fraction
        else:
            lo,best = fraction,candidate
    return best
