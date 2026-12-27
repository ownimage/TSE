"""Explicit file transfers, lossless GPU reopen and transactional failures."""
from dataclasses import replace
from pathlib import Path
import json
import struct
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from tse_gpu.drawing_file import save_drawing,read_drawing,upload_drawing
from tse_gpu.transforms import CannyEdge,ChainStyle,Rotate
from tests import test_editor as editor_tests
from tests import test_pixel_graph as graph_tests


class DrawingFileTests(unittest.TestCase):
    setUpClass=editor_tests.EditorTests.__dict__['setUpClass']
    tearDownClass=editor_tests.EditorTests.__dict__['tearDownClass']
    setUp=editor_tests.EditorTests.setUp
    tearDown=editor_tests.EditorTests.tearDown
    finish=editor_tests.EditorTests.finish
    inject=editor_tests.EditorTests.inject
    run_editor=editor_tests.EditorTests.run_editor
    open=editor_tests.EditorTests.open
    image=editor_tests.EditorTests.image
    pick=editor_tests.EditorTests.pick

    def roundtrip(self,node,result,path):
        from tse_gpu.renderer import Renderer
        save_drawing(path,node,result)
        package=read_drawing(path)
        other=Renderer(self.ctx)
        try:
            other.upload(self.r.texture.size,self.r.texture.read())
            node,restored=upload_drawing(other,package)
            other.commit_canny(node,restored);restored.release()
            actual=other.export_rgba((93,71),(node,Rotate(turns=.17)),3)
            self.assertEqual(other.neighborhood.counters.input_runs,0)
            self.assertEqual(other.pixel_graphs.counters.builds,0)
            self.assertEqual(other.pixel_graphs.counters.line_builds,0)
            self.assertEqual(other.drawing_io['loads'],1)
            return actual
        finally:other.release();self.target.use()

    def test_generated_drawings_reopen_in_fresh_renderer_with_exact_pixels_and_geometry(self):
        self.r.upload((3,2),bytes((255,0,0,255,0,255,0,96,0,0,255,0,
            20,80,160,128,190,70,30,255,60,40,220,192)))
        with tempfile.TemporaryDirectory() as folder:
            for name in ('empty','straight','diagonal','junction','loop','arc','border','bristle','detector-default','detector-normalized'):
                with self.subTest(name=name):
                    fixture=graph_tests.load(name);ref=fixture.get('input') or fixture['raw_map']
                    node=CannyEdge(show_pixels=True,pixel_color=(.7,.1,.3,.4),background=(.2,.3,.4,.6),show_shadow=True)
                    result=self.finish(self.inject(node.drawing_id,ref['edges'],(ref['width'],ref['height']),legacy_build=False))
                    self.r.commit_canny(node,result)
                    expected=self.r.export_rgba((93,71),(node,Rotate(turns=.17)),3);self.target.use()
                    self.assertEqual(self.roundtrip(node,result,Path(folder)/'test.tsecanny'),expected)
                    self.r.remove_canny(node.drawing_id)

    def test_authored_constraints_styles_and_identities_survive_relocation_and_continue_editing(self):
        s=self.open([(x,y) for y in (8,20) for x in range(4,26)],(48,32))
        selected=self.pick((12.5,8.5));s.vertex(selected,(12.5,8.5));self.run_editor()
        s.chain_command([],1,'style',chosen=self.pick((12.5,8.5)),operation=0,color=(1.,.2,.1,.65));self.run_editor()
        s.begin_stroke(0,.5,(25.5,20.5));s.move_stroke((32.5,20.5));s.end_stroke();self.run_editor()
        assets=[];s.make_asset(assets.append);self.run_editor();asset=assets[0]
        node=replace(s.preview_node,show_pixels=True,background=(.4,.5,.7,.3),show_shadow=True,white_fade=.2)
        self.r.commit_canny(node,asset)
        expected=self.r.export_rgba((93,71),(node,Rotate(turns=.17)),3);self.target.use()
        try:
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/'authored.tsecanny'
                self.assertEqual(self.roundtrip(node,asset,path),expected)
                self.r.editors.close();self.run_editor()
                # Restore alongside existing live records, forcing address relocation.
                loaded,restored=upload_drawing(self.r,read_drawing(path))
                try:
                    for name in asset.planes:
                        self.assertEqual(asset.texture(name).read(),restored.texture(name).read())
                    self.assertNotEqual(asset.editor_root,restored.editor_root)
                    self.assertEqual(asset.content_id,restored.content_id)
                    for i in range(asset.statistics['chains']):self.assertEqual(asset.chain_info(i),restored.chain_info(i))
                    self.session=self.r.editors.open(loaded,restored);self.run_editor()
                    self.assertEqual(restored.texture('editor_constraints').read(),self.image('constraints'))
                    self.session.begin_stroke(2,.5,(32.5,20.5));self.session.end_stroke();self.run_editor()
                    self.assertFalse(self.session.error)
                finally:restored.release()
        finally:asset.release()

    def test_corruption_version_bounds_and_atomic_save_failure_preserve_drawing(self):
        s=self.open([(x,8) for x in range(4,26)])
        result=self.r.canny_result(self.node)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'valid.tsecanny';save_drawing(path,self.node,result);original=path.read_bytes()
            with patch('tse_gpu.drawing_file.os.replace',side_effect=OSError('test write failure')):
                with self.assertRaises(OSError):save_drawing(path,self.node,result)
            self.assertEqual(path.read_bytes(),original)
            self.assertEqual(len(list(Path(folder).iterdir())),1)
            with zipfile.ZipFile(path) as archive:members={name:archive.read(name) for name in archive.namelist()}
            for kind in ('version','size','checksum','metric'):
                changed=dict(members);m=json.loads(changed['drawing.json'])
                if kind=='version':m['version']=999
                elif kind=='metric':m['coordinates']['image_origin']='bottom-left'
                elif kind=='size':m['graph']['settings']['size']=[99999,99999]
                else:
                    name=m['graph']['planes']['cleaned']['file'];changed[name]=b'\xff'+changed[name][1:]
                changed['drawing.json']=json.dumps(m)
                bad=Path(folder)/(kind+'.tsecanny')
                with zipfile.ZipFile(bad,'w') as archive:
                    for name,value in changed.items():archive.writestr(name,value)
                with self.assertRaises(ValueError):read_drawing(bad)
                self.assertIs(self.r.canny_result(self.node),result)

    def test_memory_failure_is_transactional_and_provenance_survives_source_replacement(self):
        self.open([(x,8) for x in range(4,26)])
        node=self.node;result=self.r.canny_result(node)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'drawing.tsecanny';save_drawing(path,node,result);package=read_drawing(path,node.drawing_id)
            before=self.r.neighborhood.counters.allocated_bytes;budget=self.r.neighborhood.memory_budget
            self.r.neighborhood.memory_budget=before
            with self.assertRaisesRegex(ValueError,'budget'):upload_drawing(self.r,package)
            self.assertEqual(before,self.r.neighborhood.counters.allocated_bytes)
            self.assertIs(self.r.canny_result(node),result)
            self.r.neighborhood.memory_budget=budget
            loaded,restored=upload_drawing(self.r,package)
            try:
                self.r.commit_canny(loaded,restored)
                self.assertFalse(self.r.canny_stale(loaded,()))
                self.r.upload((1,1),bytes([255,0,0,255]));self.assertTrue(self.r.canny_stale(loaded,()))
                self.r.keep_canny(loaded,());save_drawing(path,loaded,self.r.canny_result(loaded))
                _,again=upload_drawing(self.r,read_drawing(path,loaded.drawing_id))
                try:
                    self.r.commit_canny(loaded,again);self.assertFalse(self.r.canny_stale(loaded,()))
                    self.assertEqual(again.provenance,restored.provenance)
                finally:again.release()
            finally:restored.release()

    def test_partial_gpu_load_failure_releases_allocations_and_keeps_accepted_version(self):
        self.open([(x,8) for x in range(4,26)])
        accepted=self.r.canny_result(self.node)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'drawing.tsecanny';save_drawing(path,self.node,accepted)
            package=read_drawing(path,self.node.drawing_id)
            before=self.r.neighborhood.counters.allocated_bytes
            for point in ('_Plane','_restore_index'):
                with self.subTest(failure=point),patch('tse_gpu.drawing_file.'+point,side_effect=ValueError('test restore failure')):
                    with self.assertRaisesRegex(ValueError,'test restore'):upload_drawing(self.r,package)
                self.assertEqual(self.r.neighborhood.counters.allocated_bytes,before)
                self.assertIs(self.r.canny_result(self.node),accepted)
