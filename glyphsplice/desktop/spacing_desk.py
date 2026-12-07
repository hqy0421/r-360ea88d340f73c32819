"""Propose neighbour spacing from real ink, with locked pairs and staged apply.

The desk is a proposal surface: measuring never touches the project.  The
studio string keeps its current pair adjustments until the whole plan is
accepted, and a plan blocked by a locked pair cannot be accepted at all.
"""

import tkinter as tk
from tkinter import ttk

from glyphsplice.instances.renderer import Instance
from glyphsplice.proofing.exports import csv_text
from glyphsplice.spacing import advisor
from .controls import INK, PAPER, DataTable, action, choose_save, field, line, number
from .drawing import spacing_diagram


class SpacingDesk(ttk.Frame):
    def __init__(self, parent, room):
        super().__init__(parent, padding=12)
        self.room = room
        self.plan = None
        self.locked: set[tuple[str, str]] = set()
        initial = room.project.sample_text.split("\n")[0].strip()[:3] or "AVT"
        self.trial = tk.StringVar(self, initial)
        self.clearance = tk.StringVar(self, "40")
        self.probes = tk.StringVar(self, str(advisor.DEFAULT_PROBES))
        self.lock_left = tk.StringVar(self)
        self.lock_right = tk.StringVar(self)
        self.summary = tk.StringVar(self, "Measure a three-glyph trial at the studio weight.")
        self._build()

    def _build(self):
        controls = line(self)
        field(controls, "Test glyphs", self.trial, 14, command=self.measure)
        field(controls, "Net clearance", self.clearance, 10, command=self.measure)
        field(controls, "Probe rows", self.probes, 8, command=self.measure)
        action(controls, "Measure spacing", self.measure)
        action(controls, "Use studio specimen", self.inherit)

        locks = line(self)
        glyphs = tuple(self.room.project.glyphs)
        self.lock_left_box = field(locks, "Lock pair left", self.lock_left, 12, glyphs)
        self.lock_right_box = field(locks, "Lock pair right", self.lock_right, 12, glyphs)
        self.lock_left.set(glyphs[0])
        self.lock_right.set(glyphs[1] if len(glyphs) > 1 else glyphs[0])
        action(locks, "Lock selected pair", self.add_lock)
        action(locks, "Unlock selected pair", self.remove_lock)
        self.lock_table = DataTable(locks, (("Locked left", 110), ("Locked right", 110)), height=3)
        self.lock_table.pack(side="left", padx=(14, 0))

        ttk.Label(self, textvariable=self.summary, wraplength=850, foreground=INK).pack(fill="x", pady=(3, 4))
        self.canvas = tk.Canvas(self, background=PAPER, height=190, highlightthickness=0)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _: self.draw())

        self.table = DataTable(self, (("Pair", 110), ("Current", 85), ("Suggested", 95),
                                      ("Move", 80), ("Real gap", 90), ("Shared-ink heights", 175),
                                      ("State", 150)), height=5, selected=self.inspect)
        self.table.pack(fill="both", expand=True, pady=(7, 0))
        self.detail = tk.StringVar(self)
        ttk.Label(self, textvariable=self.detail, wraplength=850, justify="left").pack(fill="x", pady=(4, 0))

        tools = line(self)
        action(tools, "Accept whole string…", self.accept)
        action(tools, "Export spacing CSV…", self.export)

    @property
    def weight(self):
        return self.room.weight

    def inherit(self):
        text = self.room.project.sample_text.split("\n")[0].strip()
        self.trial.set(text[:3] or "AVT")
        self.measure()

    def add_lock(self):
        pair = (self.lock_left.get(), self.lock_right.get())
        if any(key not in self.room.project.glyphs for key in pair):
            self.room.say("Choose both glyphs of the pair to lock.")
            return
        self.locked.add(pair)
        self._fill_locks()
        self.measure()

    def remove_lock(self):
        row = self.lock_table.current()
        if row is not None:
            self.locked.discard(tuple(row))
            self._fill_locks()
            self.measure()

    def _fill_locks(self):
        self.lock_table.update_rows((pair, pair, False) for pair in sorted(self.locked))

    def measure(self):
        def run():
            text = self.trial.get()
            try:
                clearance = float(self.clearance.get())
                probes = int(float(self.probes.get()))
            except ValueError as error:
                raise ValueError("Enter numbers for clearance and probe rows.") from error
            self.plan = advisor.plan_spacing(self.room.project, self.weight, text, clearance,
                                             frozenset(self.locked), probes)
            self._fill_rows()
            self.draw()
            blockers = ", ".join(f"{item.left}/{item.right}" for item in self.plan.blockers)
            if self.plan.problems:
                self.summary.set(" · ".join(self.plan.problems))
            elif blockers:
                self.summary.set(f"Blocked by locked pair(s): {blockers}. "
                                 "The whole string cannot be accepted until the lock moves or clearance changes.")
            else:
                self.summary.set(
                    f"{text} at {self.weight:.0%} · clearance {clearance:g} units measured where both sides carry ink. "
                    "Suggestions are proposals only; the studio string keeps its current spacing until you accept.")
            self.room.say("Spacing measured from actual ink rows, not whole-glyph rectangles.")

        self.room.run(run)

    def _fill_rows(self):
        rows = []
        for item in self.plan.advice:
            heights = "—" if not item.bands else (
                f"{item.bands[0].bottom:g}–{item.bands[-1].top:g} ({len(item.bands)} rows)")
            if item.locked and not item.feasible:
                state = "LOCKED CONFLICT"
            elif item.locked:
                state = "Locked"
            else:
                state = "Proposal"
            warn = item.locked and not item.feasible
            values = (f"{item.left}/{item.right}", number(item.current, 1), number(item.suggested, 1),
                      number(item.delta, 1),
                      "—" if item.natural_gap is None else number(item.natural_gap, 1), heights, state)
            rows.append((item, values, warn))
        self.table.update_rows(rows)

    def inspect(self, item):
        if item is None:
            return
        if item.natural_gap is None:
            self.detail.set(f"{item.left}/{item.right}: no height carries ink on both sides "
                            "(space or empty outline), so no ink clearance is required.")
            return
        worst = min(item.bands, key=lambda band: band.gap)
        message = (f"{item.left}/{item.right} · natural ink gap {item.natural_gap:.2f} units · "
                   f"tightest at y {worst.middle:.1f} (band {worst.bottom:.1f}–{worst.top:.1f}) · "
                   f"clearance target {item.clearance:g}")
        if item.locked and not item.feasible:
            message += (f" · LOCKED at {item.current:g}; the gap stays "
                        f"{item.natural_gap + item.suggested:.1f}, short over heights "
                        f"{item.conflict_bottom:g}–{item.conflict_top:g}")
        elif item.locked:
            message += f" · locked at {item.current:g}, already clear."
        else:
            message += f" · suggested adjustment {item.suggested:.2f} (move {item.delta:+.2f})."
        self.detail.set(message)

    def draw(self):
        if self.plan is not None:
            spacing_diagram(self.canvas, Instance(self.room.project, self.plan.weight), self.plan)

    def accept(self):
        if self.plan is None:
            self.room.say("Measure spacing before accepting a plan.")
            return
        if abs(self.plan.weight - self.weight) > 1e-9:
            self.room.say("The weight moved after measuring. Re-measure at the current weight before accepting.")
            return

        def run():
            if not self.plan.advice:
                raise ValueError("The trial has no neighbour pairs to adjust.")
            changed = advisor.apply_plan(self.room.project, self.plan)
            self.studio_changed()
            pairs = ", ".join(f"{left}/{right}" for left, right in changed) or "no pairs needed changes"
            self.room.say(f"Accepted whole-string spacing: {pairs}. The studio and sheets now use these values.")
            self.measure()

        self.room.run(run)

    def studio_changed(self):
        studio = self.room.studio
        studio.dirty = True
        studio.refresh_all()

    def export(self):
        if self.plan is None:
            return
        records = [{
            "left": item.left, "right": item.right, "current": item.current,
            "suggested": item.suggested, "delta": item.delta, "locked": item.locked,
            "natural_gap": item.natural_gap, "clearance": item.clearance,
            "shared_ink_rows": len(item.bands),
            "conflict_bottom": item.conflict_bottom, "conflict_top": item.conflict_top,
            "feasible": item.feasible,
        } for item in self.plan.advice]

        def run():
            choose_save(self, "spacing-advice.csv",
                        csv_text(("left", "right", "current", "suggested", "delta", "locked",
                                  "natural_gap", "clearance", "shared_ink_rows",
                                  "conflict_bottom", "conflict_top", "feasible"), records), ".csv")

        self.room.run(run)
