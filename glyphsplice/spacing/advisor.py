"""Measure real ink-to-ink gaps and propose per-pair adjustments.

A glyph profile stores the covered x-ranges of a glyph on a set of
horizontal probes.  Rows without ink contribute nothing, so two slanted
side-bearings are never judged by heights only one of them occupies.

All distances are design units at one instance weight.  A pair adjustment
is the kern value added to the natural advance gap::

    visible gap at a shared-ink row = natural gap + adjustment

so the smallest adjustment that honours the clearance everywhere ink faces
ink is ``clearance - minimum natural gap``.
"""

from dataclasses import dataclass

from glyphsplice.design.fields import real
from glyphsplice.instances.renderer import Instance, Unavailable
from glyphsplice.outlines.curves import Contour
from glyphsplice.outlines.extents import ink_bounds
from glyphsplice.outlines.ink import ranges

DEFAULT_PROBES = 96
MIN_PROBES = 8
MAX_PROBES = 240


@dataclass(frozen=True)
class Row:
    """One horizontal probe: its band edges and the covered local x-ranges."""

    bottom: float
    top: float
    spans: tuple[tuple[float, float], ...]

    @property
    def middle(self):
        return (self.bottom + self.top) / 2


@dataclass(frozen=True)
class Profile:
    key: str
    advance: float
    bottom: float
    top: float
    rows: tuple[Row, ...]
    issue: str = ""


@dataclass(frozen=True)
class GapBand:
    """One height band where both neighbours carry ink."""

    bottom: float
    top: float
    gap: float

    @property
    def middle(self):
        return (self.bottom + self.top) / 2


@dataclass(frozen=True)
class PairAdvice:
    """Suggested adjustment for one directed neighbour pair."""

    left: str
    right: str
    current: float
    suggested: float
    locked: bool
    natural_gap: float | None
    clearance: float
    bands: tuple[GapBand, ...]

    @property
    def delta(self):
        return self.suggested - self.current

    @property
    def feasible(self):
        """True when the value that will be used keeps the clearance."""
        if self.natural_gap is None:
            return True
        return self.natural_gap + self.suggested + 1e-7 >= self.clearance

    @property
    def blocking_bands(self):
        """Shared-ink bands that stay inside the clearance."""
        if self.feasible:
            return ()
        return tuple(band for band in self.bands
                     if band.gap + self.suggested + 1e-7 < self.clearance)

    @property
    def conflict_bottom(self):
        bands = self.blocking_bands
        return bands[0].bottom if bands else None

    @property
    def conflict_top(self):
        bands = self.blocking_bands
        return bands[-1].top if bands else None


@dataclass(frozen=True)
class SpacingPlan:
    text: str
    weight: float
    units: int
    clearance: float
    probes: int
    advice: tuple[PairAdvice, ...]
    problems: tuple[str, ...]

    @property
    def feasible(self):
        return not self.problems and all(item.feasible for item in self.advice)

    @property
    def blockers(self):
        return tuple(item for item in self.advice if not item.feasible)


def _polylines(contours, em):
    return [ring.polyline(em / 85) for ring in contours if isinstance(ring, Contour)]


def profile(instance: Instance, key: str, probes: int = DEFAULT_PROBES) -> Profile:
    """Covered x-ranges of one resolved glyph across horizontal probes."""
    if type(probes) is not int or not MIN_PROBES <= probes <= MAX_PROBES:
        raise ValueError(f"Choose {MIN_PROBES} through {MAX_PROBES} probe rows.")
    advance = instance.advance(key)
    try:
        shape = instance.resolve(key)
    except Unavailable as error:
        return Profile(key, advance, 0.0, 0.0, (), str(error))
    box = ink_bounds(shape.contours)
    if box is None or box.height <= 0 or box.width <= 0:
        return Profile(key, advance, 0.0, 0.0, ())
    paths = [path for path in _polylines(shape.contours, instance.project.units) if len(path) > 2]
    if not paths:
        return Profile(key, advance, box.bottom, box.top, ())
    count = min(probes, max(MIN_PROBES, int(round(box.height * probes / instance.project.units))))
    step = box.height / count
    rows = []
    for index in range(count):
        bottom = box.bottom + index * step
        top = bottom + step
        spans = ranges(paths, (bottom + top) / 2)
        if spans:
            rows.append(Row(bottom, top, spans))
    return Profile(key, advance, box.bottom, box.top, tuple(rows))


def gap_bands(left: Profile, right: Profile) -> tuple[GapBand, ...]:
    """Natural ink-to-ink gap at every height both glyphs occupy.

    The right glyph starts at the left advance, so its ink sits at
    ``advance + local x``.  A band's gap is the open distance between the
    rightmost ink of the left glyph and the leftmost ink of the right one.
    Probe grids differ between glyphs, so rows are matched when their
    height bands overlap.
    """
    if left.issue or right.issue or not left.rows or not right.rows:
        return ()
    bands = []
    for left_row in left.rows:
        for right_row in right.rows:
            bottom = max(left_row.bottom, right_row.bottom)
            top = min(left_row.top, right_row.top)
            if top <= bottom:
                continue
            left_ink = max(end for _, end in left_row.spans)
            right_ink = left.advance + min(start for start, _ in right_row.spans)
            bands.append(GapBand(left_row.bottom, left_row.top, right_ink - left_ink))
            break
    return tuple(bands)


def _keys_for(project, text: str):
    lookup = {glyph.char: key for key, glyph in project.glyphs.items() if glyph.char is not None}
    keys = []
    problems = []
    for index, char in enumerate(text):
        if char == "\n":
            keys.append(None)
            continue
        key = lookup.get(char)
        if key is None:
            problems.append(f"No glyph at U+{ord(char):04X} (position {index + 1}).")
        keys.append(key)
    return keys, problems


def plan_spacing(project, weight: float, text: str, clearance: float,
                 locked: frozenset[tuple[str, str]] = frozenset(),
                 probes: int = DEFAULT_PROBES) -> SpacingPlan:
    """Build whole-string spacing advice at one instance weight.

    ``locked`` holds directed ``(left, right)`` glyph pairs whose current
    adjustment must not change.  A locked pair that cannot keep the
    clearance is reported as a blocking conflict with its shared-ink
    height band instead of being silently moved.
    """
    clearance = real(clearance, "Clearance", 0, project.units)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Enter at least one test character.")
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
        raise ValueError("The test string contains an unsupported character.")
    instance = Instance(project, weight)
    keys, problems = _keys_for(project, text)

    resolved: dict[str, Profile] = {}
    advice = []
    previous_key = None
    for key in keys:
        if key is None:
            previous_key = None
            continue
        if key not in resolved:
            sample = profile(instance, key, probes)
            resolved[key] = sample
            if sample.issue:
                problems.append(f"{key} is unresolved at this weight: {sample.issue}")
        if previous_key is not None:
            pair = (previous_key, key)
            left_sample, right_sample = resolved[previous_key], resolved[key]
            bands = gap_bands(left_sample, right_sample)
            current = instance.kern(*pair)
            is_locked = pair in locked
            natural = min((band.gap for band in bands), default=None)
            wanted = current if is_locked else (clearance - natural if natural is not None else current)
            advice.append(PairAdvice(pair[0], pair[1], current, wanted, is_locked,
                                     natural, clearance, bands))
        previous_key = key

    problems = tuple(dict.fromkeys(problems))
    return SpacingPlan(text, weight, project.units, clearance, probes, tuple(advice), problems)


def apply_plan(project, plan: SpacingPlan) -> tuple[tuple[str, str], ...]:
    """Write a feasible plan into the project's pair kerning at both masters.

    Returns the directed pairs that changed.  A plan blocked by a locked
    pair is refused outright, so the live string never adopts an
    infeasible suggestion.
    """
    if plan.problems:
        raise ValueError("Resolve the reported glyph problems before applying spacing.")
    blockers = [f"{item.left}/{item.right} at heights {item.conflict_bottom:g}–{item.conflict_top:g}"
                for item in plan.blockers]
    if blockers:
        raise ValueError("Locked pairs keep this string from clearing the ink: " + "; ".join(blockers))
    changed = []
    for item in plan.advice:
        pair = (item.left, item.right)
        existing = project.kerning.get(pair, (0.0, 0.0))
        value = round(item.suggested, 6)
        if any(abs(master_value - value) > 1e-9 for master_value in existing):
            project.kerning[pair] = (value, value)
            changed.append(pair)
    return tuple(changed)
