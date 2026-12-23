"""Screen-space regression fixtures, independent of the ported formula oracle.

Java PictureType.getColor/setColor reverse rows, and JavaFX GrafittiImp maps
numeric height h to screen y=1-h. These expectations test the complete adapter,
not just the algebra of a transform with the same wrongly oriented inputs.
"""
import unittest

import moderngl
from PIL import Image

from tse_gpu.renderer import Renderer
from tse_gpu.overlay_controls import guides, drag_changes
from tse_gpu.transforms import (Wrap, Crop, Border, CircleMask, Rotate, Polar,
    SquarePolar, SoftSquarePolar, LayerCake, QuadSpace, VariableStretch3, RuleOfThirds)


class OrientationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = moderngl.create_standalone_context(require=330)

    @classmethod
    def tearDownClass(cls):
        cls.ctx.release()

    def setUp(self):
        self.renderer = Renderer(self.ctx)

    def tearDown(self):
        self.assertEqual(self.ctx.error,'GL_NO_ERROR')
        self.renderer.release()

    def result(self,size,nodes):
        raw = self.renderer.export_rgba(size,nodes,1)
        return Image.frombytes('RGBA',size,raw,'raw','RGBA',0,-1)

    def vertical_ramp(self):
        self.renderer.upload((1,80),bytes(c for y in range(80) for c in (0,3*y,0,255)))

    def test_stretch_cutoff_and_anchor_heights_increase_upward(self):
        node = VariableStretch3(cutoff=.9,highest=.8,high=.75,low=.35,lowest=.2)
        before = {g.key:g.points[0][1] for g in guides(node,'before')}
        after = {g.key:g.points[0][1] for g in guides(node,'after')}
        for name,screen_y in dict(cutoff=.1,high=.25,low=.65).items():
            self.assertAlmostEqual(before[name],screen_y)
        self.assertAlmostEqual(after['highest'],.2)
        self.assertAlmostEqual(after['lowest'],.8)
        self.assertEqual(drag_changes(node,'cutoff','before',(.4,.1),(.4,.2)),dict(cutoff=.8))
        self.assertEqual(drag_changes(node,'highest','after',(.4,.2),(.4,.15)),dict(highest=.85))

    def test_stretch_vertical_ramp_samples_the_upper_crop_at_the_top(self):
        self.vertical_ramp()
        node = VariableStretch3(cutoff=.9,highest=.75,high=.65,low=.25,lowest=.25,restrict_width=False)
        # Four top-to-bottom source Y positions: .2375, .45, .65, .8625.
        result = self.result((1,4),(node,))
        for row,green in enumerate((56,107,155,206)):
            self.assertLessEqual(abs(result.getpixel((0,row))[1]-green),1)

    def test_layercake_cutoff_and_asymmetric_layers_use_height(self):
        self.vertical_ramp()
        node = LayerCake(cutoff=.75,mirror=False,half_turn=False,half_width=False)
        cutoff = next(g for g in guides(node,'after') if g.key == 'cutoff')
        self.assertEqual(cutoff.points[0][1],.25)
        result = self.result((1,4),(node,))
        for row,green in enumerate((119,39,119,199)):
            self.assertLessEqual(abs(result.getpixel((0,row))[1]-green),1)

    def test_rotate_presets_match_actual_clockwise_screen_direction(self):
        image = Image.new('RGBA',(2,2))
        red,green,blue,yellow = (255,0,0,255),(0,255,0,255),(0,0,255,255),(255,255,0,255)
        image.putdata((red,green,blue,yellow))
        self.renderer.upload(image.size,image.tobytes())
        self.assertEqual(list(self.result((2,2),(Rotate(preset=2),)).get_flattened_data()),
                         [blue,red,yellow,green])
        self.assertEqual(list(self.result((2,2),(Rotate(preset=3),)).get_flattened_data()),
                         [green,yellow,red,blue])
        handle = next(g for g in guides(Rotate(turns=.25),'after') if g.handle)
        self.assertAlmostEqual(handle.points[0][0],.5)
        self.assertAlmostEqual(handle.points[0][1],.9)

    def test_polar_cardinal_angles_and_radial_rows(self):
        red = (0,10,40,70,100,140,200,250)
        self.renderer.upload((8,8),bytes(c for y in range(8) for x in range(8) for c in (red[x],32*y,0,255)))
        # Zero rotation starts at the TOP, then runs clockwise. Radius increases
        # from the bottom source row towards the top source row.
        for node in (Polar(rotate=0),SquarePolar(rotate=0)):
            with self.subTest(node=node):
                result = self.result((3,3),(node,))
                for pixel,expected_red in (((1,0),125),((2,1),25),((1,2),85),((0,1),170)):
                    self.assertLessEqual(abs(result.getpixel(pixel)[0]-expected_red),1)
                    self.assertLessEqual(abs(result.getpixel(pixel)[1]-69),1)

    def test_polar_family_centers_start_at_source_bottom(self):
        self.vertical_ramp()
        for node in (Polar(),SquarePolar(),SoftSquarePolar()):
            with self.subTest(node=node):
                self.assertEqual(self.result((1,1),(node,)).getpixel((0,0)),(0,237,0,255))

    def test_rule_anchor_and_edge_handles_use_legacy_y_up(self):
        node = RuleOfThirds(px=.31,py=.29,qx=.68,qy=.34,rx=.72,ry=.69,sx=.28,sy=.74)
        items = {g.key:g for g in guides(node,'before') if g.handle}
        for key,x,y in (('p',.31,.71),('q',.68,.66),('r',.72,.31),('s',.28,.26),
                         ('tl',0,.2),('tr',1,.2),('lb',.2,1),('lt',.2,0)):
            self.assertAlmostEqual(items[key].points[0][0],x)
            self.assertAlmostEqual(items[key].points[0][1],y)
        self.assertEqual(drag_changes(node,'p','before',(.31,.71),(.32,.7)),dict(px=.32,py=.3))
        self.assertEqual(drag_changes(node,'tl','before',(0,.2),(0,.1)),dict(tl=.9))

    def test_rule_points_land_at_the_correct_screen_thirds(self):
        self.renderer.upload((128,128),bytes(c for y in range(128) for x in range(128)
                                             for c in (2*x,2*y,0,255)))
        node = RuleOfThirds(px=.31,py=.29,qx=.68,qy=.34,rx=.72,ry=.69,sx=.28,sy=.74)
        for x,y,anchor in ((1/3,1/3,'s'),(2/3,1/3,'r'),(1/3,2/3,'p'),(2/3,2/3,'q')):
            sample = Crop(x-.01,y-.01,x+.01,y+.01)
            color = self.result((1,1),(node,sample)).getpixel((0,0))
            expected = (2*(getattr(node,anchor+'x')*128-.5),
                        2*((1-getattr(node,anchor+'y'))*128-.5))
            for actual,value in zip(color,expected):
                self.assertLessEqual(abs(actual-value),1)

    def test_audit_crop_border_circle_wrap_and_quad_keep_top_left_sampling(self):
        image = Image.new('RGBA',(8,4))
        image.putdata([(x*30,y*60,0,255) for y in range(4) for x in range(8)])
        self.renderer.upload(image.size,image.tobytes())
        for node in (Wrap(.25),QuadSpace(),CircleMask(diameter=1,blend=1)):
            result = self.result(image.size,(node,))
            self.assertEqual(result.getpixel((3,0))[1],0)
            self.assertEqual(result.getpixel((3,3))[1],180)
        cropped = self.result((8,2),(Crop(0,.25,1,.75),))
        self.assertEqual(cropped.getpixel((3,0))[1],60)
        self.assertEqual(cropped.getpixel((3,1))[1],120)
        bordered = self.result(image.size,(Border(top=.25,bottom=.75),))
        self.assertEqual(bordered.getpixel((3,0)),(255,255,255,255))
        self.assertEqual(bordered.getpixel((3,3)),(255,255,255,255))
        self.assertEqual(bordered.getpixel((3,1))[1],30)
        self.assertEqual(bordered.getpixel((3,2))[1],150)
