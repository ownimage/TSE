"""GLSL for the implemented nodes; values always remain uniforms."""
from dataclasses import fields
from pathlib import Path
import re

from .transforms import (Wrap, Crop, Border, CircleMask, Rotate, Polar,
    SquarePolar, SoftSquarePolar, LayerCake, QuadSpace, VariableStretch3, RuleOfThirds,
    Y_UP_TRANSFORMS, CannyEdge, PARAMETERS)


CODE = {
    CannyEdge: '''
        if (@ready) {
            if (@show_pixels && uv.y >= 0.0 && uv.y <= 1.0) {
                ivec2 size = textureSize(@map,0);
                // Legacy point lookup: integer truncation in native Y-up,
                // horizontal repeat, bounded Y, and a closed top boundary.
                ivec2 p = ivec2(vec2(uv.x,1.0-uv.y)*vec2(size));
                p.x = ((p.x % size.x)+size.x)%size.x;
                p.y = min(p.y,size.y-1);
                if ((texelFetch(@map,p,0).r & 1u) != 0u) add_layer(acc,@pixel_color);
            }
            if (@show_lines) add_layer(acc,@query(uv,false));
            if (@show_shadow) {
                // Native Y-up offsets; retain Java's lower-bound query clamp.
                vec2 native=max(vec2(uv.x,1.0-uv.y)-vec2(@shadow_x,@shadow_y)/1000.0,vec2(0.));
                add_layer(acc,@query(vec2(native.x,1.0-native.y),true));
            }
        }
        if (@white_fade>0.) add_layer(acc,vec4(1.,1.,1.,@white_fade));
        if (@ready) add_layer(acc,@background);
    ''',
    Wrap: 'uv.x = fract(uv.x + @offset);',
    Crop: 'uv = @bounds.xy + uv * (@bounds.zw - @bounds.xy);',
    Border: '''
        if (uv.x < @bounds.x || uv.x > @bounds.z || uv.y < @bounds.y || uv.y > @bounds.w)
            add_layer(acc, @color);
        uv = (uv - @bounds.xy) / (@bounds.zw - @bounds.xy);
    ''',
    CircleMask: '''
        float radius = @diameter * 0.5;
        float inner = radius * @blend;
        float r = length(uv - 0.5);
        if (r > radius) add_layer(acc, @color);
        else if (r > inner) {
            float d = 1.0 - (r-inner)/(radius-inner);
            // Java's blend constructor divides RGB by 256, and replaces alpha.
            vec4 layer = floor(vec4(@color.rgb * (255.0/256.0), sigma(d))*255.0+0.5)/255.0;
            add_layer(acc, layer);
        }
    ''',
    Rotate: '''
        float turns = @turns;
        if (@preset == 1) turns = 0.0;
        else if (@preset == 2) turns = 0.25;
        else if (@preset == 3) turns = 0.75;
        else if (@preset == 4) turns = 0.5;
        if (@point) {
            float c = cos(turns * TAU), s = sin(turns * TAU);
            vec2 delta = uv - 0.5;
            if (@extend) delta *= max(abs(c-s), abs(c+s));
            uv = 0.5 + vec2(delta.x*c-delta.y*s, delta.y*c+delta.x*s);
            // Point.isInsideUnitSquare has an exclusive lower y boundary.
            if (uv.x < 0.0 || uv.x > 1.0 || uv.y <= 0.0 || uv.y > 1.0)
                add_layer(acc, @color);
        } else uv.x = fract(uv.x + turns);
    ''',
    Polar: '''
        vec2 delta = uv - 0.5;
        float radius = 2.0 * length(delta);
        if (radius >= 1.0) add_layer(acc, @color);
        else uv = vec2(dot(delta,delta) == 0.0 ? 0.0 : fract(@rotate + theta(delta)/TAU), radius);
    ''',
    SquarePolar: '''
        vec2 delta = uv - 0.5;
        float radius = 2.0 * max(abs(delta.x), abs(delta.y));
        if (radius >= 1.0) add_layer(acc, @color);
        else uv = vec2(dot(delta,delta) == 0.0 ? 0.0 : fract(theta(delta)/TAU + @rotate/360.0), radius);
    ''',
    SoftSquarePolar: 'uv = soft_square(uv, @rotate, @power);',
    LayerCake: '''
        float x = @half_width ? 0.5*uv.x : uv.x;
        float y;
        if (uv.y <= @cutoff) y = uv.y / @cutoff;
        else {
            y = (1.0-uv.y)/(1.0-@cutoff);
            if (@mirror) x = 1.0-x;
            if (@half_turn) x += 0.5;
        }
        uv = vec2(fract(x), y);
    ''',
    QuadSpace: '''
        vec4 dividers = vec4(@one, @two, @three, @four);
        // Sorting network preserves Java's sorting of the four controls.
        sort_pair(dividers.x, dividers.y); sort_pair(dividers.z, dividers.w);
        sort_pair(dividers.x, dividers.z); sort_pair(dividers.y, dividers.w);
        sort_pair(dividers.y, dividers.z);
        int segment = uv.x < 0.25 ? 0 : uv.x < 0.5 ? 1 : uv.x < 0.75 ? 2 : 3;
        float start = dividers[segment];
        float end = segment == 3 ? dividers.x + 1.0 : dividers[segment+1];
        uv.x = fract(mix(start, end, (uv.x - 0.25*float(segment))*4.0));
    ''',
    VariableStretch3: '''
        float m = (@high-@low)/(@highest-@lowest);
        float y = uv.y;
        if (uv.y > @highest) {
            float t = uv.y-@highest;
            float a = (@cutoff-@high-m*(1.0-@highest))/pow(1.0-@highest, 2.0);
            y = @high + m*t + a*t*t;
        } else if (uv.y > @lowest) y = @low + m*(uv.y-@lowest);
        else {
            float a = (m*@lowest-@low)/(@lowest*@lowest);
            y = a*uv.y*uv.y + (2.0*@low/@lowest-m)*uv.y;
        }
        if (@restrict_width) {
            float x = min(abs(uv.x-@center), min(abs(@center-uv.x+1.0), abs(@center-uv.x-1.0)));
            if (x >= @width) {
                if (x < @width+@blend) y = mix(uv.y, y, sigma((x-@width)/@blend));
                else y = uv.y;
            }
        }
        uv.y = y;
    ''',
    RuleOfThirds: '''
        vec2 p = @pq.xy, q = @pq.zw, s = @sr.xy, r = @sr.zw;
        float ty = clamp((uv.y-1.0/3.0)*3.0, 0.0, 1.0);
        float tx = clamp((uv.x-1.0/3.0)*3.0, 0.0, 1.0);
        float x = s_spline(uv.x, mix(p.x,s.x,ty), mix(q.x,r.x,ty), @gradient);
        float y = s_spline(uv.y, mix(p.y,q.y,tx), mix(s.y,r.y,tx), @gradient);
        uv = mix(mix(@ab.xy, @ab.zw, x), mix(@dc.xy, @dc.zw, x), y);
    ''',
}


def uniforms(node):
    if isinstance(node,CannyEdge):
        return dict(enabled=node.enabled,use_authored_styles=node.use_authored_styles,**{name:getattr(node,name) for name in PARAMETERS[CannyEdge]})
    if isinstance(node, (Crop, Border)):
        values = dict(enabled=node.enabled, bounds=(node.left, node.top, node.right, node.bottom))
        if isinstance(node, Border):
            values['color'] = node.color
        return values
    if isinstance(node, RuleOfThirds):
        (a,b,c,d), (p,q,r,s) = node.geometry
        return dict(enabled=node.enabled, gradient=node.gradient, ab=a+b, dc=d+c, pq=p+q, sr=s+r)
    values = {field.name: getattr(node, field.name) for field in fields(node)}
    if isinstance(node, Wrap):
        values['offset'] %= 1.
    return values


def shader_node(index, node, canny_slot=0):
    prefix = f'node_{index}_'
    declarations = []
    if isinstance(node,CannyEdge):
        declarations += [f'uniform usampler2D {prefix}map;',f'uniform bool {prefix}ready;']
    for name, value in uniforms(node).items():
        kind = 'bool' if isinstance(value, bool) else 'int' if isinstance(value, int) else (
            f'vec{len(value)}' if isinstance(value, tuple) else 'float')
        # Integer-looking numbers in numeric parameters still need float uniforms.
        if kind == 'int' and name != 'preset' and PARAMETERS[type(node)].get(name,None).kind!='choice':
            kind = 'float'
        declarations.append(f'uniform {kind} {prefix}{name};')
    if isinstance(node,CannyEdge):
        template=(Path(__file__).with_name('shaders')/'canny_evaluate.glsl').read_text()
        for name,value in (('SEGMENT_BINDING',3*canny_slot),('DATA_BINDING',3*canny_slot+1),('STYLE_BINDING',3*canny_slot+2)):
            template=template.replace(name,str(value))
        declarations.append(re.sub(r'@(\w+)',lambda m:prefix+m[1],template))
    code = re.sub(r'@(\w+)', lambda match: prefix + match[1], CODE[type(node)])
    if type(node) in Y_UP_TRANSFORMS:
        # Top-left image -> Java's Y-up formula -> top-left source coordinate.
        # Keeping this inside each node also preserves mixed-stack semantics.
        code = 'uv.y = 1.0-uv.y;\n' + code + '\nuv.y = 1.0-uv.y;'
    # Every node has a private scope; only uv and the premultiplied accumulator
    # cross node boundaries. Opaque samples terminate before reaching the source.
    return declarations, f'if ({prefix}enabled) {{\n' + code + '\n}\nif (acc.a >= 1.0) return acc;'
