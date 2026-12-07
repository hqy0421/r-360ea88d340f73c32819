"""Ink-to-ink spacing advice for a short string of test glyphs.

Whole-glyph bounding boxes lie: two slanted glyphs (for example A and V)
can "touch" by their enclosing rectangles while no height actually carries
ink on both sides.  The advisor therefore probes horizontal rows and only
measures a gap where *both* neighbours have ink at the same height.  Each
probe returns the pair adjustment (kerning value) that leaves the requested
clearance everywhere ink faces ink.

The advice is a proposal only.  Nothing here writes back to a project; the
desktop desk applies an accepted whole string in one step.
"""

from glyphsplice.spacing.advisor import (
    GapBand,
    PairAdvice,
    SpacingPlan,
    apply_plan,
    plan_spacing,
    profile,
)

__all__ = [
    "GapBand",
    "PairAdvice",
    "SpacingPlan",
    "apply_plan",
    "plan_spacing",
    "profile",
]
