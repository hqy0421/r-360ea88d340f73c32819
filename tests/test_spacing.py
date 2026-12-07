import copy
import unittest

from glyphsplice.design.project import SAMPLE, load
from glyphsplice.instances.renderer import Instance
from glyphsplice.outlines.extents import ink_bounds
from glyphsplice.proofing.placement import layout
from glyphsplice.spacing.advisor import (
    apply_plan,
    gap_bands,
    plan_spacing,
    profile,
)


class SpacingAdviceTests(unittest.TestCase):
    def setUp(self):
        self.font = load(SAMPLE)

    def test_real_ink_gap_exceeds_whole_rectangle_gap_for_slanted_pair(self):
        instance = Instance(self.font, .5)
        left, right = profile(instance, "A"), profile(instance, "V")
        box_a = ink_bounds(instance.resolve("A").contours)
        box_v = ink_bounds(instance.resolve("V").contours)
        rectangle_gap = left.advance - box_a.right + box_v.left
        bands = gap_bands(left, right)
        self.assertTrue(bands)
        self.assertGreater(min(b.gap for b in bands), rectangle_gap)
        # Every reported band is a height where both glyphs actually have ink.
        v_levels = {row.middle for row in right.rows}
        for band in bands:
            self.assertTrue(any(abs(band.middle - level) < 1e-6 for level in v_levels))

    def test_suggested_adjustment_leaves_exact_clearance_at_tightest_row(self):
        plan = plan_spacing(self.font, .5, "AVT", 40)
        self.assertTrue(plan.feasible)
        av = next(item for item in plan.advice if (item.left, item.right) == ("A", "V"))
        self.assertAlmostEqual(av.natural_gap + av.suggested, 40, places=6)
        for item in plan.advice:
            self.assertGreaterEqual(item.natural_gap + item.suggested + 1e-7, item.clearance)

    def test_measuring_does_not_change_project_or_live_layout(self):
        before = copy.deepcopy(self.font.kerning)
        proof_before = layout(Instance(self.font, .5), "AVT")
        plan_spacing(self.font, .5, "AVT", 40)
        self.assertEqual(self.font.kerning, before)
        proof_after = layout(Instance(self.font, .5), "AVT")
        self.assertEqual([p.x for p in proof_before.placements],
                         [p.x for p in proof_after.placements])

    def test_locked_pair_keeps_value_and_reports_conflict_height(self):
        natural = min(b.gap for b in gap_bands(profile(Instance(self.font, .5), "A"),
                                               profile(Instance(self.font, .5), "V")))
        blocked = plan_spacing(self.font, .5, "AVT", natural + 50,
                               locked=frozenset({("A", "V")}))
        av = next(item for item in blocked.advice if (item.left, item.right) == ("A", "V"))
        self.assertTrue(av.locked)
        self.assertEqual(av.suggested, av.current)
        self.assertFalse(av.feasible)
        self.assertFalse(blocked.feasible)
        self.assertEqual(av.conflict_bottom, av.blocking_bands[0].bottom)
        self.assertEqual(av.conflict_top, av.blocking_bands[-1].top)
        with self.assertRaisesRegex(ValueError, "Locked pairs"):
            apply_plan(self.font, blocked)
        self.assertNotIn(("V", "T"), self.font.kerning)

    def test_locked_pair_that_already_clears_does_not_block(self):
        plan = plan_spacing(self.font, .5, "AVT", 20, locked=frozenset({("A", "V")}))
        av = next(item for item in plan.advice if (item.left, item.right) == ("A", "V"))
        self.assertTrue(av.locked and av.feasible)
        self.assertTrue(plan.feasible)

    def test_accept_writes_whole_string_and_changes_live_run(self):
        plan = plan_spacing(self.font, .5, "AVT", 40)
        changed = apply_plan(self.font, plan)
        self.assertEqual(set(changed), {("A", "V"), ("V", "T")})
        for pair in changed:
            light, heavy = self.font.kerning[pair]
            self.assertEqual(light, heavy)
        proof = layout(Instance(self.font, .5), "AVT")
        av = next(item for item in plan.advice if (item.left, item.right) == ("A", "V"))
        self.assertAlmostEqual(proof.placements[1].kern, av.suggested, places=5)
        re_measured = plan_spacing(self.font, .5, "AVT", 40)
        self.assertTrue(all(abs(item.delta) < 1e-6 for item in re_measured.advice))

    def test_line_break_resets_neighbourhood(self):
        plan = plan_spacing(self.font, .5, "AV\nTA", 40)
        self.assertEqual([(i.left, i.right) for i in plan.advice], [("A", "V"), ("T", "A")])

    def test_missing_and_unresolved_glyphs_are_reported_not_raised(self):
        missing = plan_spacing(self.font, .5, "A?", 40)
        self.assertTrue(missing.problems)
        self.assertFalse(missing.feasible)
        broken = plan_spacing(self.font, .4, "AQV", 40)
        self.assertTrue(any("Q" in note for note in broken.problems))
        with self.assertRaises(ValueError):
            apply_plan(self.font, missing)

    def test_space_has_no_shared_ink_and_needs_no_move(self):
        plan = plan_spacing(self.font, .5, "A V", 40)
        for item in plan.advice:
            self.assertIsNone(item.natural_gap)
            self.assertEqual(item.suggested, item.current)
        self.assertTrue(plan.feasible)

    def test_clearance_and_probe_inputs_are_validated(self):
        with self.assertRaises(ValueError):
            plan_spacing(self.font, .5, "AVT", -5)
        with self.assertRaises(ValueError):
            plan_spacing(self.font, .5, "  ", 40)
        with self.assertRaises(ValueError):
            profile(Instance(self.font, .5), "A", probes=2)

    def test_repeated_pair_gets_one_consistent_suggestion(self):
        plan = plan_spacing(self.font, 0, "AVA", 40)
        self.assertEqual([(i.left, i.right) for i in plan.advice],
                         [("A", "V"), ("V", "A")])
        apply_plan(self.font, plan)
        again = plan_spacing(self.font, 0, "AVA", 40)
        self.assertTrue(all(abs(item.delta) < 1e-6 for item in again.advice))
        self.assertEqual(apply_plan(self.font, again), ())

    def test_advice_at_endpoint_weight_round_trips_through_project(self):
        plan = plan_spacing(self.font, 1, "AVT", 30)
        apply_plan(self.font, plan)
        heavy = Instance(self.font, 1)
        for item in plan.advice:
            self.assertAlmostEqual(heavy.kern(item.left, item.right), item.suggested, places=6)
        light = Instance(self.font, 0)
        self.assertAlmostEqual(light.kern("A", "V"), plan.advice[0].suggested, places=6)


if __name__ == "__main__":
    unittest.main()
