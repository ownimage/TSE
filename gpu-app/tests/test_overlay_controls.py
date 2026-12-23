"""Control-space semantics and constraints, independent of Qt pixel rendering."""
from dataclasses import replace
import math
import unittest

from tse_gpu.overlay_controls import guides, drag_changes, constrain_changes
from tse_gpu.transforms import (TRANSFORM_TYPES, Crop, Border, CircleMask, Wrap, Rotate, Polar,
    SquarePolar, SoftSquarePolar, LayerCake, QuadSpace, VariableStretch3, RuleOfThirds)


class OverlayControlTests(unittest.TestCase):
    def changes(self,node,key,side,start,end):
        return constrain_changes(node,drag_changes(node,key,side,start,end))

    def test_guides_use_selected_input_or_output_space(self):
        cases = ((Crop(),'before'),(Border(),'after'),(CircleMask(),'after'),
                 (Rotate(),'after'),(LayerCake(),'after'),(RuleOfThirds(),'before'))
        for node,side in cases:
            with self.subTest(node=node):
                self.assertTrue(any(item.draggable for item in guides(node,side)))
                self.assertFalse(any(item.draggable for item in guides(node,'after' if side == 'before' else 'before')))
        self.assertFalse(guides(SoftSquarePolar(),'after'))
        self.assertTrue(all(not item.draggable for item in guides(QuadSpace(),'after')))

    def test_crop_corner_move_and_crossing_constraints(self):
        node = Crop()
        self.assertEqual(self.changes(node,'left,top','before',(.1,.1),(.2,.3)),dict(left=.2,top=.3))
        moved = replace(node,**self.changes(node,'move','before',(.5,.5),(.8,.9)))
        self.assertAlmostEqual(moved.right-moved.left,.8)
        self.assertAlmostEqual(moved.bottom-moved.top,.8)
        self.assertEqual((moved.right,moved.bottom),(1.,1.))
        self.assertEqual(self.changes(node,'left','before',(.1,.5),(1,.5)),dict(left=.899))
        border = Border(left=.2)
        edited = replace(border,**self.changes(border,'move','after',(.6,.5),(0,.5)))
        self.assertGreaterEqual(edited.right,.5)

    def test_wrap_before_and_after_offsets_are_inverse(self):
        self.assertEqual(self.changes(Wrap(.2),'rotation','before',(.2,.5),(.3,.5)),dict(offset=.3))
        self.assertEqual(self.changes(Wrap(.2),'rotation','after',(.8,.5),(.3,.5)),dict(offset=.7))

    def test_rotation_and_polar_angles_follow_inverse_sampling(self):
        self.assertEqual(self.changes(Rotate(),'rotation','after',(.5,.1),(.5,.9)),dict(turns=.25))
        self.assertEqual(self.changes(Polar(),'rotation','after',(.5,1),(1,.5)),dict(rotate=.75))
        self.assertEqual(self.changes(SquarePolar(),'rotation','before',(.5,.5),(.25,.5)),dict(rotate=90.))
        self.assertEqual(self.changes(SoftSquarePolar(),'rotation','before',(.375,.5),(.5,.5)),dict(rotate=.625))
        self.assertFalse(self.changes(Rotate(),'rotation','after',(.5,.1),(.5,.5)))
        self.assertFalse(self.changes(Rotate(preset=2),'rotation','after',(.5,.1),(1,.5)))
        self.assertFalse(any(item.draggable for item in guides(Rotate(preset=2),'after')))

    def test_mask_radius_and_blend_are_distinct(self):
        node = CircleMask(diameter=.6)
        self.assertEqual(self.changes(node,'diameter','after',(.8,.5),(.9,.5)),dict(diameter=.8))
        self.assertEqual(self.changes(node,'blend','after',(.5,.365),(.5,.35)),dict(blend=.5))

    def test_layer_quad_and_stretch_handles(self):
        self.assertEqual(self.changes(LayerCake(),'cutoff','after',(.5,.5),(.5,0)),dict(cutoff=.833))
        self.assertEqual(self.changes(QuadSpace(),'two','before',(.375,.5),(.2,.5)),dict(two=.2))
        node = VariableStretch3(center=.02,width=.1)
        self.assertEqual(self.changes(node,'width','after',(.92,.5),(.87,.5)),dict(width=.15))
        self.assertEqual(self.changes(node,'blend','after',(.795,.5),(.77,.5)),dict(blend=.15))
        self.assertEqual(self.changes(node,'lowest','after',(.5,.8),(.5,.1)),dict(lowest=.599))
        before = {item.key for item in guides(node,'before')}
        after = {item.key for item in guides(node,'after')}
        self.assertEqual(before,{'low','high','cutoff'})
        self.assertTrue({'lowest','highest','center','width','blend'} <= after)

    def test_rule_anchor_edits_are_atomic_and_stop_at_crop(self):
        node = RuleOfThirds()
        self.assertEqual(self.changes(node,'p','before',(.3,.7),(.32,.66)),dict(px=.32,py=.34))
        boundary = self.changes(node,'p','before',(.3,.7),(1,0))
        edited = replace(node,**boundary)
        self.assertLess(edited.px,edited.qx)
        self.assertLess(edited.py,edited.sy)
        self.assertGreater(edited.px,node.px)
        self.assertEqual(self.changes(node,'tl','before',(0,.2),(0,.18)),dict(tl=.82))

    def test_all_guide_coordinates_are_finite(self):
        for node in (Crop(),Border(),CircleMask(diameter=0),CircleMask(blend=1),
                     Rotate(),Polar(),SquarePolar(),SoftSquarePolar(),LayerCake(),
                     QuadSpace(),VariableStretch3(),RuleOfThirds()):
            for side in ('before','after'):
                for item in guides(node,side):
                    self.assertTrue(all(math.isfinite(value) for point in item.points for value in point))

    def test_disabled_nodes_have_no_active_guides_or_drag_edits(self):
        for kind in TRANSFORM_TYPES:
            node = kind(enabled=False)
            for side in ('before','after'):
                self.assertFalse(guides(node,side))
                self.assertEqual(drag_changes(node,'unused',side,(.2,.3),(.4,.5)),{})
