"""Immutable control state, independent of Qt widgets and GL resources.

Stacks run from source to output; inverse sampling visits them in reverse.
All coordinates use the application's top-left unit square.
"""
from dataclasses import dataclass
import math
from typing import ClassVar


@dataclass(frozen=True)
class Wrap:
    title: ClassVar[str] = 'Horizontal wrap'
    offset: float = 0.0

    def __post_init__(self):
        if not math.isfinite(self.offset):
            raise ValueError('Offset must be finite.')


@dataclass(frozen=True)
class Crop:
    title: ClassVar[str] = 'Crop'
    left: float = 0.1
    top: float = 0.1
    right: float = 0.9
    bottom: float = 0.9

    def __post_init__(self):
        if not (0 <= self.left < self.right <= 1 and
                0 <= self.top < self.bottom <= 1):
            raise ValueError('Crop requires 0 ≤ left < right ≤ 1 and 0 ≤ top < bottom ≤ 1.')


TRANSFORM_TYPES = (Wrap, Crop)
