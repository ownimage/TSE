"""Real-GPU comparisons against the legacy scalar formulas, test-only on CPU."""
from dataclasses import replace
import unittest

import moderngl
from PIL import Image

from tse_gpu.renderer import Renderer
from tse_gpu.transforms import (TRANSFORM_TYPES, Wrap, Crop, Border, CircleMask,
    Rotate, Polar, SquarePolar, SoftSquarePolar, LayerCake, QuadSpace,
    VariableStretch3, RuleOfThirds)
from tse_gpu.output_settings import OUTPUT_PRESETS
from tests.reference_transforms import mapping, reference_image, rule_setup


class TransformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The registry now includes real SSBO-based Canny geometry. The separate
        # renderer suite continues to exercise the coordinate pipeline on 3.3.
        cls.ctx = moderngl.create_standalone_context(require=430)

    @classmethod
    def tearDownClass(cls):
        cls.ctx.release()

    def setUp(self):
        self.renderer = Renderer(self.ctx)
        self.image = Image.new('RGBA',(8,7))
        self.image.putdata([(x*29+3,y*33+11,x*11+y*17,(255,128,0)[(x+y)%3])
                            for y in range(7) for x in range(8)])
        self.renderer.upload(self.image.size,self.image.tobytes())

    def tearDown(self):
        self.assertEqual(self.ctx.error, 'GL_NO_ERROR')
        self.renderer.release()

    def rendered(self, nodes, size=(11,9), samples=1):
        data = self.renderer.export_rgba(size,nodes,samples)
        return list(Image.frombytes('RGBA',size,data,'raw','RGBA',0,-1).get_flattened_data())

    def compare(self, nodes, size=(11,9), samples=1, tolerance=2):
        actual = self.rendered(nodes,size,samples)
        expected = reference_image(self.image,size,nodes,samples)
        errors = [abs(a-b) for ca,cb in zip(actual,expected) for a,b in zip(ca,cb)]
        self.assertLessEqual(max(errors),tolerance, (nodes,size,samples,max(errors)))

    def test_every_default_matches_legacy_formulas(self):
        for kind in TRANSFORM_TYPES:
            with self.subTest(kind=kind.title):
                self.compare((kind(),))
                self.compare((kind(),), samples=4)

    def test_parameterized_coordinate_mappings(self):
        cases = (
            Rotate(turns=.127,extend=True,color=(.2,.6,.1,.4)),
            Rotate(point=False,turns=.81), Rotate(preset=1), Rotate(preset=2),
            Rotate(preset=3), Rotate(preset=4),
            Polar(rotate=.17,color=(.4,.2,.8,.3)), SquarePolar(rotate=93.),
            SoftSquarePolar(rotate=.127,power=2.7),
            LayerCake(cutoff=.27,mirror=False,half_turn=False,half_width=False),
            LayerCake(cutoff=.71,mirror=True,half_turn=False,half_width=True),
            QuadSpace(one=.8,two=.1,three=.1,four=.6),
            VariableStretch3(restrict_width=False),
            VariableStretch3(center=.02,width=.1,blend=.2,cutoff=.95,lowest=.13,highest=.77),
            VariableStretch3(width=0,blend=0),
            RuleOfThirds(gradient=0), RuleOfThirds(gradient=1),
            RuleOfThirds(px=.32,py=.33,qx=.65,qy=.31,rx=.69,ry=.66,sx=.36,sy=.68,
                         tl=.85,tr=.78,bl=.17,br=.23,lt=.19,lb=.25,rt=.83,rb=.77),
        )
        for node in cases:
            with self.subTest(node=node):
                self.compare((node,))
                self.compare((node,),samples=3)

    def test_mask_alpha_order_and_downstream_coordinates(self):
        cases = (
            (Border(left=.2,top=.15,right=.9,bottom=.85,color=(1.,0.,.5,.35)),),
            (CircleMask(diameter=.85,blend=.2,color=(.7,.2,.8,.4)),),
            (CircleMask(diameter=0),), (CircleMask(diameter=1,blend=1),),
            (CircleMask(diameter=1,blend=0),),
            (Border(left=.2,color=(1.,0.,0.,.5)), Border(top=.2,color=(0.,1.,0.,.5))),
            (CircleMask(diameter=.9),Crop(.1,.2,.8,.9),Wrap(.23)),
            (Wrap(.23),Crop(.1,.2,.8,.9),CircleMask(diameter=.9)),
            (Rotate(turns=.18,color=(.2,.3,.4,.35)),Polar(color=(.8,.5,.1,.5))),
        )
        for nodes in cases:
            with self.subTest(nodes=nodes):
                self.compare(nodes,samples=4)

    def test_rotate_quarters_and_preset_override(self):
        image = Image.new('RGBA',(2,2))
        pixels = [(255,0,0,255),(0,255,0,255),(0,0,255,255),(255,255,255,255)]
        image.putdata(pixels)
        self.renderer.upload(image.size,image.tobytes())
        self.assertEqual(self.rendered((Rotate(turns=.1,preset=2),),(2,2)),
                         [pixels[2],pixels[0],pixels[3],pixels[1]])
        self.assertEqual(self.rendered((Rotate(turns=.1,preset=1),),(2,2)),pixels)

    def test_rule_of_thirds_controls_land_on_third_intersections(self):
        node = RuleOfThirds()
        for uv,expected in (((1/3,1/3),(.3,.3)),((2/3,1/3),(.7,.3)),
                            ((2/3,2/3),(.7,.7)),((1/3,2/3),(.3,.7))):
            actual,_ = mapping(node,uv)
            for a,b in zip(actual,expected):
                self.assertAlmostEqual(a,b)
        skew = RuleOfThirds(tl=.83,tr=.79,bl=.15,br=.21,lt=.18,lb=.25,rt=.8,rb=.76)
        expected = rule_setup(skew)
        for group_a,group_b in zip(skew.geometry,expected):
            for point_a,point_b in zip(group_a,group_b):
                for a,b in zip(point_a,point_b):
                    self.assertAlmostEqual(a,b)

    def test_all_nodes_compose_in_one_shader_and_reuse_source(self):
        stack = tuple(kind() for kind in TRANSFORM_TYPES)
        self.compare(stack,samples=2)
        self.compare(tuple(reversed(stack)),samples=2)
        self.assertEqual(self.renderer.upload_count,1)

    def test_parameter_edits_reuse_programs_and_write_dirty_uniforms(self):
        updates = {Wrap:dict(offset=.1), Crop:dict(left=.2), Border:dict(left=.1),
                   CircleMask:dict(blend=.25), Rotate:dict(turns=.2), Polar:dict(rotate=.2),
                   SquarePolar:dict(rotate=45.), SoftSquarePolar:dict(power=2.),
                   LayerCake:dict(cutoff=.6), QuadSpace:dict(one=.2),
                   VariableStretch3:dict(cutoff=.9), RuleOfThirds:dict(gradient=.7)}
        target = self.ctx.simple_framebuffer((17,13))
        try:
            for kind,changes in updates.items():
                with self.subTest(kind=kind):
                    node = kind()
                    self.renderer.draw(target,(17,13),(node,))
                    builds,writes = self.renderer.program_build_count,self.renderer.uniform_writes
                    self.renderer.draw(target,(17,13),(replace(node,**changes),))
                    self.assertEqual(self.renderer.program_build_count,builds)
                    self.assertEqual(self.renderer.uniform_writes-writes,1)
            self.assertEqual(self.renderer.upload_count,1)
            self.assertEqual(self.renderer.readback_count,0)
        finally:
            target.release()

    def test_invalid_and_singular_controls_rejected(self):
        for kind,values in ((Border,dict(left=.5,right=.5)),
                            (VariableStretch3,dict(lowest=0)),
                            (VariableStretch3,dict(highest=1)),
                            (VariableStretch3,dict(low=.6,high=.5)),
                            (RuleOfThirds,dict(tl=.2,tr=.2)),
                            (RuleOfThirds,dict(px=1)),
                            (SoftSquarePolar,dict(power=0)),
                            (CircleMask,dict(color=(1,0,0,float('nan'))))):
            with self.subTest(kind=kind,values=values), self.assertRaises(ValueError):
                kind(**values)

    def test_output_presets_physical_and_pixel_dimensions(self):
        self.assertEqual(len(OUTPUT_PRESETS),12)
        self.assertEqual(OUTPUT_PRESETS[0].pixels(300),(2480,3507))
        self.assertEqual(OUTPUT_PRESETS[1].pixels(300),(3507,2480))
        self.assertEqual(OUTPUT_PRESETS[6].pixels(30),(1920,1080))
        self.assertEqual(OUTPUT_PRESETS[6].pixels(1000),(1920,1080))
        self.assertEqual(OUTPUT_PRESETS[8].pixels(300),(3980,2160))


if __name__ == '__main__':
    unittest.main()
