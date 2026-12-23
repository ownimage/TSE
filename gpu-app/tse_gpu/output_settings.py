"""Legacy OutputTransform presets; physical dimensions use truncation as Java does."""
from dataclasses import dataclass


@dataclass(frozen=True)
class OutputPreset:
    title: str
    width: float
    height: float
    millimeters: bool = False

    def pixels(self, dpi):
        factor = dpi / 25.4 if self.millimeters else 1.
        return int(self.width * factor), int(self.height * factor)


OUTPUT_PRESETS = (
    OutputPreset('A4 portrait', 210, 297, True),
    OutputPreset('A4 landscape', 297, 210, True),
    OutputPreset('A3 portrait', 297, 420, True),
    OutputPreset('A3 landscape', 420, 297, True),
    OutputPreset('A4 square', 210, 210, True),
    OutputPreset('A3 square', 297, 297, True),
    OutputPreset('HD · 1920×1080', 1920, 1080),
    OutputPreset('QHD · 2560×1440', 2560, 1440),
    OutputPreset('Legacy 4K · 3980×2160', 3980, 2160),
    OutputPreset('20×16 landscape · 6000×4800', 6000, 4800),
    OutputPreset('20×16 portrait · 4800×6000', 4800, 6000),
    OutputPreset('1000×500 mm', 1000, 500, True),
)
