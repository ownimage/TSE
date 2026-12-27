"""Immutable control state, independent of Qt widgets and GL resources.

Stacks run from source to output; inverse sampling visits them in reverse.
Image coordinates use the application's top-left unit square. Legacy transforms
with Y-up formulas retain height parameters (0 bottom, 1 top); adapters convert
their input/output coordinates without reflecting the source or final image.
"""
from dataclasses import dataclass, field
from functools import cached_property
import math
from uuid import uuid4
from typing import ClassVar


@dataclass(frozen=True)
class Parameters:
    # Keyword-only preserves the existing positional parameter constructors.
    enabled: bool = field(default=True, kw_only=True)

    def __post_init__(self):
        if type(self.enabled) is not bool:
            raise ValueError('Use transform must be a boolean.')
        for name, spec in PARAMETERS[type(self)].items():
            value = getattr(self, name)
            if spec.kind == 'number':
                if not math.isfinite(value) or not spec.minimum <= value <= spec.maximum:
                    raise ValueError(f'{spec.label} must be between {spec.minimum} and {spec.maximum}.')
            elif spec.kind == 'color':
                if len(value) != 4 or not all(math.isfinite(v) and 0 <= v <= 1 for v in value):
                    raise ValueError('Colors must contain four RGBA values between 0 and 1.')
                object.__setattr__(self, name, tuple(float(v) for v in value))
            elif spec.kind == 'choice' and (type(value) is not int or value not in range(len(spec.choices))):
                raise ValueError(f'Invalid {spec.label}.')
            elif spec.kind == 'bool' and type(value) is not bool:
                raise ValueError(f'{spec.label} must be a boolean.')


@dataclass(frozen=True)
class Wrap(Parameters):
    title: ClassVar[str] = 'Horizontal wrap'
    offset: float = 0.0

    def __post_init__(self):
        if type(self.enabled) is not bool:
            raise ValueError('Use transform must be a boolean.')
        if not math.isfinite(self.offset):
            raise ValueError('Offset must be finite.')


@dataclass(frozen=True)
class Crop(Parameters):
    title: ClassVar[str] = 'Crop'
    left: float = 0.1
    top: float = 0.1
    right: float = 0.9
    bottom: float = 0.9

    def __post_init__(self):
        super().__post_init__()
        if not (0 <= self.left < self.right <= 1 and
                0 <= self.top < self.bottom <= 1):
            raise ValueError('Crop requires 0 ≤ left < right ≤ 1 and 0 ≤ top < bottom ≤ 1.')


@dataclass(frozen=True)
class Border(Parameters):
    title: ClassVar[str] = 'Border'
    left: float = 0.0
    top: float = 0.0
    right: float = 1.0
    bottom: float = 1.0
    color: tuple = (1., 1., 1., 1.)

    def __post_init__(self):
        super().__post_init__()
        if self.left >= self.right or self.top >= self.bottom:
            raise ValueError('Border interior must have positive width and height.')


@dataclass(frozen=True)
class CircleMask(Parameters):
    title: ClassVar[str] = 'Circle Mask'
    diameter: float = .3
    blend: float = .45
    color: tuple = (1., 1., 1., 1.)


@dataclass(frozen=True)
class Rotate(Parameters):
    title: ClassVar[str] = 'Rotate'
    turns: float = .3
    point: bool = True
    extend: bool = False
    preset: int = 0
    color: tuple = (1., 1., 1., 1.)


@dataclass(frozen=True)
class Polar(Parameters):
    title: ClassVar[str] = 'Polar'
    rotate: float = .5
    color: tuple = (1., 1., 1., 1.)


@dataclass(frozen=True)
class SquarePolar(Parameters):
    title: ClassVar[str] = 'Square Polar'
    rotate: float = 180.
    color: tuple = (1., 1., 1., 1.)


@dataclass(frozen=True)
class SoftSquarePolar(Parameters):
    title: ClassVar[str] = 'Soft Square Polar'
    rotate: float = .5
    power: float = 1.


@dataclass(frozen=True)
class LayerCake(Parameters):
    title: ClassVar[str] = 'Layer Cake'
    cutoff: float = .5
    mirror: bool = True
    half_turn: bool = True
    half_width: bool = True


@dataclass(frozen=True)
class QuadSpace(Parameters):
    title: ClassVar[str] = 'Quad Space'
    one: float = .125
    two: float = .375
    three: float = .625
    four: float = .875


@dataclass(frozen=True)
class VariableStretch3(Parameters):
    title: ClassVar[str] = 'Variable Stretch'
    cutoff: float = .8
    highest: float = .6
    high: float = .5
    low: float = .4
    lowest: float = .2
    restrict_width: bool = True
    center: float = .5
    width: float = .25
    blend: float = .125

    def __post_init__(self):
        super().__post_init__()
        if not self.lowest < self.highest or not self.low < self.high:
            raise ValueError('Stretch requires lowest < highest and low < high.')


@dataclass(frozen=True)
class RuleOfThirds(Parameters):
    title: ClassVar[str] = 'Rule of Thirds'
    gradient: float = .5
    px: float = .3
    py: float = .3
    qx: float = .7
    qy: float = .3
    rx: float = .7
    ry: float = .7
    sx: float = .3
    sy: float = .7
    # Java Y-up coordinates retained: P/Q below R/S; tl/tr are the top edge.
    tl: float = .8
    tr: float = .8
    bl: float = .2
    br: float = .2
    lt: float = .2
    lb: float = .2
    rt: float = .8
    rb: float = .8

    def __post_init__(self):
        super().__post_init__()
        self.geometry  # Validate the small control geometry, never image pixels.

    @cached_property
    def geometry(self):
        from .control_geometry import rule_geometry
        return rule_geometry(self)


def _canny_generation():
    # Delayed import keeps immutable transform declarations independent of GL.
    from .pixel_graph import GraphSettings
    return GraphSettings((512,512))


@dataclass(frozen=True)
class ChainStyle:
    key: tuple
    thickness: int = 0  # 0 from length; 1 hidden, 2 thin, 3 medium, 4 thick
    color: object = None

    def __post_init__(self):
        if len(self.key)!=3 or any(type(v) is not int or not 0<=v<=0xffffffff for v in self.key):
            raise ValueError('Chain style needs a three-word stable chain key.')
        object.__setattr__(self,'key',tuple(self.key))
        if type(self.thickness) is not int or self.thickness not in range(5):raise ValueError('Invalid chain thickness.')
        if self.color is not None:
            if len(self.color)!=4 or not all(math.isfinite(v) and 0<=v<=1 for v in self.color):raise ValueError('Invalid chain color.')
            object.__setattr__(self,'color',tuple(float(v) for v in self.color))


@dataclass(frozen=True)
class CannyEdge(Parameters):
    title: ClassVar[str] = 'Canny Edge'
    drawing_id: str = field(default_factory=lambda:uuid4().hex)
    generation: object = field(default_factory=_canny_generation)
    show_pixels: bool = False
    pixel_color: tuple = (0.,0.,0.,1.)
    background: tuple = (1.,1.,1.,1.)
    show_lines: bool = True
    line_color: tuple = (0.,0.,0.,1.)
    line_opacity: float = 1.
    short_length: float = 0.
    medium_length: float = 0.
    long_length: float = 50.
    thin_width: float = .5
    medium_width: float = 1.
    thick_width: float = 1.5
    equalize: int = 0
    end_shape: int = 2  # Square / Straight / Curved
    end_length_type: int = 1  # Percent / Pixels / Off
    end_percent: float = 10.
    end_pixels: float = 50.
    end_thickness: float = .5
    show_shadow: bool = False
    shadow_x: float = 1.
    shadow_y: float = 1.
    shadow_width: float = 1.
    shadow_color: tuple = (1.,1.,1.,1.)
    shadow_opacity: float = 1.
    white_fade: float = 0.
    chain_styles: tuple = ()
    use_authored_styles: bool = True

    def __post_init__(self):
        super().__post_init__()
        from .pixel_graph import GraphSettings
        if not isinstance(self.drawing_id,str) or not self.drawing_id:
            raise ValueError('Canny requires a stable drawing identifier.')
        if not isinstance(self.generation,GraphSettings):
            raise ValueError('Canny requires immutable generation settings.')
        styles=tuple(self.chain_styles)
        if type(self.use_authored_styles) is not bool:raise ValueError('Authored style visibility must be a boolean.')
        if any(not isinstance(s,ChainStyle) for s in styles) or len({s.key for s in styles})!=len(styles):
            raise ValueError('Chain styles must have unique stable keys.')
        object.__setattr__(self,'chain_styles',tuple(sorted(styles,key=lambda s:s.key)))


@dataclass(frozen=True)
class Parameter:
    label: str
    minimum: float = 0.
    maximum: float = 1.
    kind: str = 'number'
    choices: tuple = ()


def number(label, minimum=0., maximum=1.):
    return Parameter(label, minimum, maximum)


def boolean(label):
    return Parameter(label, kind='bool')


def color(label='Color'):
    return Parameter(label, kind='color')


PARAMETERS = {
    Wrap: dict(offset=number('Horizontal offset')),
    Crop: {name: number(name.capitalize()) for name in ('left', 'top', 'right', 'bottom')},
    Border: dict(left=number('Left', 0, .5), top=number('Top', 0, .5),
                 right=number('Right', .5, 1), bottom=number('Bottom', .5, 1), color=color()),
    CircleMask: dict(diameter=number('Diameter'), blend=number('Blend'), color=color()),
    Rotate: dict(turns=number('Rotation (turns)'), point=boolean('Point rotation'),
                 extend=boolean('Extend'), preset=Parameter('Rotation preset', kind='choice',
                 choices=('Free', 'None', 'Clockwise 90°', 'Counterclockwise 90°', '180°')),
                 color=color('Out of bounds')),
    Polar: dict(rotate=number('Rotation (turns)'), color=color('Outside circle')),
    SquarePolar: dict(rotate=number('Rotation (degrees)', 0, 359), color=color('Out of bounds')),
    SoftSquarePolar: dict(rotate=number('Rotation (turns)'), power=number('Power', 1, 3)),
    LayerCake: dict(cutoff=number('Cutoff height', 1/6, 1/1.2), mirror=boolean('Mirror top layer'),
                    half_turn=boolean('180° top layer'), half_width=boolean('Half width')),
    QuadSpace: {name: number(name.capitalize()) for name in ('one', 'two', 'three', 'four')},
    VariableStretch3: dict(cutoff=number('Cutoff'), highest=number('Highest', .001, .999),
        high=number('High'), low=number('Low'), lowest=number('Lowest', .001, .999),
        restrict_width=boolean('Restrict width'), center=number('Center', 0, .999),
        width=number('Width', 0, .5), blend=number('Blend', 0, .25)),
    RuleOfThirds: dict(gradient=number('Gradient ratio'),
        **{name: number(name.upper() + (' (height)' if name.endswith('y') else ''))
           for name in ('px','py','qx','qy','rx','ry','sx','sy')},
        tl=number('Top edge at x=0'), tr=number('Top edge at x=1'),
        bl=number('Bottom edge at x=0'), br=number('Bottom edge at x=1'),
        lt=number('Left edge at top'), lb=number('Left edge at bottom'),
        rt=number('Right edge at top'), rb=number('Right edge at bottom')),
    CannyEdge: dict(show_pixels=boolean('Show pixels'),pixel_color=color('Pixel color'),
        show_lines=boolean('Show lines'),line_color=color('Line color'),line_opacity=number('Line opacity'),
        thin_width=number('Thin radius (pixels)',0,10),medium_width=number('Medium radius (pixels)',0,10),thick_width=number('Thick radius (pixels)',0,10),
        equalize=Parameter('Length distribution',kind='choice',choices=('Custom','25/25/25/25','20/30/25/25','10/30/30/30')),
        short_length=number('Hidden below (pixel count)',0,1000),medium_length=number('Thin below (pixel count)',0,1000),long_length=number('Medium below (pixel count)',0,1000),
        end_shape=Parameter('End shape',kind='choice',choices=('Square','Straight','Curved')),
        end_length_type=Parameter('End length unit',kind='choice',choices=('Percent','Pixels','Off')),
        end_percent=number('End length (%)',1,50),end_pixels=number('End length (pixels)',1,500),end_thickness=number('End radius fraction'),
        show_shadow=boolean('Show shadow'),shadow_x=number('Shadow X (/1000)',-20,20),shadow_y=number('Shadow Y up (/1000)',-20,20),
        shadow_width=number('Shadow radius multiplier',1,10),shadow_color=color('Shadow color'),shadow_opacity=number('Shadow opacity'),
        white_fade=number('White Fade'),background=color('Background')),
}

# PictureType.getColor/setColor and JavaFX GrafittiImp reverse image rows. These
# formulas must be conjugated by Y reflection at each node boundary. Crop/Border
# already expose explicitly adapted top-left bounds; X-only and radial masks are
# invariant under this conversion and keep their existing screen-space controls.
Y_UP_TRANSFORMS = (Rotate, Polar, SquarePolar, SoftSquarePolar, LayerCake,
                   VariableStretch3, RuleOfThirds)

# Keep the first two entries stable for existing documents/tests and controls.
TRANSFORM_TYPES = tuple(PARAMETERS)
