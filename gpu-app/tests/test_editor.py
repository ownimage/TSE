"""Real-GPU authoring, sparse changes and exact editor checkpoints."""
import struct,time,unittest
from tse_gpu.transforms import CannyEdge
from tests import test_pixel_graph as graph_tests


class EditorTests(unittest.TestCase):
    setUpClass=graph_tests.PixelGraphTests.__dict__['setUpClass']
    tearDownClass=graph_tests.PixelGraphTests.__dict__['tearDownClass']
    setUp=graph_tests.PixelGraphTests.setUp
    tearDown=graph_tests.PixelGraphTests.tearDown
    finish=graph_tests.PixelGraphTests.finish
    inject=graph_tests.PixelGraphTests.inject
    def run_editor(self):
        deadline=time.monotonic()+30
        while self.r.editors.busy:
            self.r.neighborhood.advance(self.target,32);self.g.advance(self.target,32)
            self.r.editors.advance(self.target,32)
            self.assertLess(time.monotonic(),deadline);time.sleep(.0001)
    def open(self,points=(),size=(32,32)):
        self.node=CannyEdge();result=self.finish(self.inject(self.node.drawing_id,points,size,legacy_build=False))
        self.r.commit_canny(self.node,result)
        self.session=self.r.editors.open(self.node,result);self.run_editor();return self.session
    def image(self,name):
        self.ctx.memory_barrier()
        return self.session.workspace.texture(name).read()
    def pick(self,point):
        from types import SimpleNamespace
        selected=[];self.assertTrue(self.session.pick(point,selected.append));self.run_editor()
        pick=selected[0];self.assertTrue(pick.chains)
        return SimpleNamespace(component=pick.component,chain=pick.chains[0],native=pick.native)
    def style_bytes(self,version):
        return {k:self.r.editors.arena.buffer.read(size=c.styles.bytes,offset=16*c.styles.start) for k,c in version.components.items()}

    def test_open_partitions_without_reading_pixels_and_initial_styled_view_matches(self):
        ref=graph_tests.load('arc');s=self.open(ref['input']['edges'])
        self.assertEqual(len(s.version.components),1)
        self.assertEqual(s.version.segments,self.r.canny_result(self.node).statistics['fit_segments'])
        self.assertEqual(struct.unpack('1024I',self.image('map')),tuple(v&1 for v in struct.unpack('1024I',self.r.canny_result(self.node).texture('cleaned').read())))
        from tse_gpu.editor_versions import PreviewBinding
        original=self.r.export_rgba((128,128),(self.node,),2);self.target.use()
        rendered=self.ctx.simple_framebuffer((128,128))
        try:
            self.r.draw(rendered,(128,128),(s.preview_node,),2,canny_bindings={s.preview_node.drawing_id:PreviewBinding(s)})
            self.assertEqual(original,rendered.read(components=4))
        finally:self.target.use();rendered.release()

    def test_brush_toggle_is_deduplicated_and_history_restores_exact_bytes(self):
        s=self.open();before=self.image('map')
        job=s.begin_stroke(2,.5,(4.5,8.5));s.move_stroke((20.5,8.5));s.move_stroke((4.5,8.5));s.end_stroke()
        self.run_editor();after=self.image('map')
        points=struct.unpack('1024I',after)
        self.assertEqual({(i%32,i//32) for i,v in enumerate(points) if v}, {(x,8) for x in range(4,21)})
        self.assertEqual(len(s.history),1);self.assertEqual(job.result.count,17)
        s.restore(False);self.run_editor();self.assertEqual(before,self.image('map'))
        s.restore(True);self.run_editor();self.assertEqual(after,self.image('map'))
        s.begin_stroke(1,.5,(4.5,8.5));s.move_stroke((20.5,8.5));s.end_stroke(cancel=True);self.run_editor()
        self.assertEqual(after,self.image('map'));self.assertEqual(len(s.history),1)

    def test_repeated_single_pixel_toggles_keep_sparse_undo_and_reuse_other_components(self):
        s=self.open([(x,8) for x in range(4,60)]+[(x,20) for x in range(4,60)],(128,64))
        initial=self.image('map');untouched=s.version.components[min(k for k in s.version.components if k%64==20)]
        runs=(self.r.neighborhood.counters.input_runs,self.r.neighborhood.counters.gradient_runs)
        s.history_budget=512
        for _ in range(12):
            s.begin_stroke(2,.5,(59.5,8.5));s.end_stroke();self.run_editor()
            self.assertIs(s.version.components[untouched.key],untouched)
            self.assertLessEqual(s.history[-1].delta.buffer.bytes,32)
            self.assertLessEqual(s.history[-1].cache.buffer.bytes,64)
            self.assertIsNone(s.history[-1].before_marks);self.assertIsNone(s.history[-1].after_marks)
            self.assertLessEqual(s.history_bytes,512)
        self.assertEqual(initial,self.image('map'))
        self.assertEqual(runs,(self.r.neighborhood.counters.input_runs,self.r.neighborhood.counters.gradient_runs))

    def test_oversized_gesture_rolls_back_without_losing_the_opening_state(self):
        s=self.open();initial={name:self.image(name) for name in ('map','constraints','flags','labels')}
        s.history_budget=16
        s.begin_stroke(0,.5,(4.5,8.5));s.move_stroke((20.5,8.5));s.end_stroke();self.run_editor()
        self.assertIn('undo budget',s.error)
        self.assertFalse(s.history);self.assertFalse(s.dirty)
        for name,expected in initial.items():self.assertEqual(expected,self.image(name))

    def test_geometry_pool_evicts_old_history_and_keeps_exact_recent_undo(self):
        from tse_gpu.editor_arena import Arena
        owner=self.r.editors;owner.arena.release();owner.arena=Arena(owner,128*1024)
        s=self.open([(x,8) for x in range(4,220)],(256,64))
        previous=None
        for i in range(18):
            previous={name:self.image(name) for name in ('map','constraints','flags','labels')}
            s.begin_stroke(2,.5,(219.5,8.5));s.end_stroke();self.run_editor()
            self.assertFalse(s.error)
            self.assertLessEqual(owner.arena.used,128*1024)
        self.assertLess(len(s.history),18)
        s.restore(False);self.run_editor()
        for name,expected in previous.items():self.assertEqual(expected,self.image(name))

    def test_chain_style_is_record_only_and_keep_delete_are_exactly_undoable(self):
        s=self.open([(x,y) for y in (8,20) for x in range(4,26)])
        opening=s.version;before=self.style_bytes(opening);picked=self.pick((10.5,8.5))
        builds=self.g.counters.line_builds
        s.chain_command([],1,'style',chosen=picked,operation=0,color=(1.,0.,.5,.75));self.run_editor()
        colored=s.version
        for key,c in colored.components.items():self.assertIs(c.bank,opening.components[key].bank)
        self.assertNotEqual(before,self.style_bytes(colored));self.assertEqual(builds,self.g.counters.line_builds)
        s.restore(False);self.run_editor();self.assertIs(s.version,opening);self.assertEqual(before,self.style_bytes(s.version))
        s.restore(True);self.run_editor();self.assertIs(s.version,colored)
        pixels=self.image('map');s.chain_command([],1,'keep',chosen=picked);self.run_editor()
        active=struct.unpack('1024I',self.image('map'));self.assertEqual(sum(active),22)
        self.assertEqual({i//32 for i,v in enumerate(active) if v},{8})
        s.restore(False);self.run_editor();self.assertEqual(pixels,self.image('map'));self.assertIs(s.version,colored)
        s.chain_command([((4.5,8.5),(25.5,8.5))],.5,'delete');self.run_editor()
        self.assertEqual(sum(struct.unpack('1024I',self.image('map'))),22)

    def test_authored_vertex_survives_refit_and_local_undo_restores_settings(self):
        s=self.open([(x,8) for x in range(4,26)]);initial=s.version
        selected=self.pick((12.5,8.5));s.vertex(selected,(12.5,8.5));self.run_editor()
        constraints=self.image('constraints');self.assertEqual(struct.unpack_from('I',constraints,4*(12+8*32))[0],1)
        comp=next(iter(s.version.components.values()));bank=comp.bank;raw=self.r.editors.arena.buffer
        data=raw.read(size=bank.chunks['fit_segments'].bytes,offset=16*bank.chunks['fit_segments'].start)
        self.assertTrue(any(struct.unpack_from('4I',data,i+80)[1] or struct.unpack_from('4I',data,i+80)[2] for i in range(0,len(data),96)))
        s.fit_settings(line_tolerance=2.5,curve_preference=1.8);self.run_editor()
        self.assertEqual(constraints,self.image('constraints'));self.assertEqual(s.node.generation.line_tolerance,2.5)
        s.restore(False);self.run_editor();self.assertEqual(s.node.generation.line_tolerance,self.node.generation.line_tolerance)
        selected=self.pick((12.5,8.5));s.vertex(selected,(12.5,8.5),remove=True);self.run_editor()
        self.assertEqual(struct.unpack_from('I',self.image('constraints'),4*(12+8*32))[0],2)
        s.restore(False);self.run_editor();self.assertEqual(constraints,self.image('constraints'))

    def test_manual_update_and_obsolete_pick_do_not_publish_stale_results(self):
        s=self.open([(x,8) for x in range(4,26)]);initial=s.version;before=self.image('map')
        received=[];s.pick((10.5,8.5),received.append);s.epoch+=1;self.run_editor();self.assertFalse(received)
        s.auto_update=False;s.begin_stroke(2,.5,(25.5,8.5));s.end_stroke();self.run_editor()
        self.assertTrue(s.dirty);self.assertIs(s.version,initial)
        with self.assertRaisesRegex(RuntimeError,'Update curves'):s.make_asset(lambda x:None)
        s.refit();self.run_editor();self.assertFalse(s.dirty)
        s.restore(False);self.run_editor();self.assertTrue(s.dirty);self.assertIs(s.version,initial)
        s.restore(False);self.run_editor();self.assertFalse(s.dirty);self.assertEqual(before,self.image('map'))

    def test_component_split_merge_style_conflicts_require_explicit_resolution(self):
        s=self.open([(x,8) for x in (*range(4,15),*range(17,28))])
        for point,kind in (((10.5,8.5),2),((22.5,8.5),4)):
            selected=self.pick(point);s.chain_command([],1,'style',chosen=selected,operation=2,assignment=kind);self.run_editor()
        old=s.version;s.begin_stroke(0,.5,(14.5,8.5));s.move_stroke((17.5,8.5));s.end_stroke();self.run_editor()
        self.assertEqual(len(s.version.components),1)
        self.assertGreater(sum(c.conflicts for c in s.version.components.values()),0)
        with self.assertRaisesRegex(ValueError,'conflicting'):s.make_asset(lambda x:None)
        s.chain_command([],1,'style',operation=5,whole=True);self.run_editor()
        self.assertEqual(sum(c.conflicts for c in s.version.components.values()),0)
        s.restore(False);self.run_editor();self.assertGreater(sum(c.conflicts for c in s.version.components.values()),0)
        s.restore(False);self.run_editor();self.assertIs(s.version,old);self.assertEqual(len(s.version.components),2)

    def test_apply_reopen_analytic_output_and_pinned_upstream_are_exact(self):
        from dataclasses import replace
        from tse_gpu.editor_versions import PreviewBinding
        from tse_gpu.transforms import ChainStyle,Rotate
        s=self.open([(x,8) for x in range(4,26)])
        chosen=self.pick((10.5,8.5));s.chain_command([],1,'style',chosen=chosen,operation=0,color=(1.,.2,.3,.7));self.run_editor()
        created=[];s.make_asset(created.append);self.run_editor();asset=created[0]
        try:
            self.r.commit_canny(self.node,asset)
            key,_,color=asset.chain_info(0);self.assertEqual(color,struct.unpack('4f',struct.pack('4f',1.,.2,.3,.7)))
            expected=self.r.export_rgba((128,96),(self.node,Rotate(turns=.13)),2);self.target.use()
            pinned=self.r.capture_canny((self.node,))
            self.r.editors.close();self.run_editor()
            s=self.r.editors.open(self.node,asset);self.session=s;self.run_editor()
            self.assertIs(s.version,asset.editor_version)
            self.assertEqual(expected,self.r.export_rgba((128,96),(self.node,Rotate(turns=.13)),2));self.target.use()
            s.begin_stroke(1,.5,(25.5,8.5));s.end_stroke();self.run_editor()
            self.assertEqual(expected,self.r.export_rgba((128,96),(self.node,Rotate(turns=.13)),2));self.target.use()
            actual=self.ctx.simple_framebuffer((128,96))
            try:
                self.r.draw(actual,(128,96),(self.node,Rotate(turns=.13)),2,canny_bindings=pinned)
                self.assertEqual(expected,actual.read(components=4))
            finally:actual.release();self.target.use()
            for value in pinned.values():value.release()
            self.r.editors.close();self.run_editor()
            reset=replace(self.node,use_authored_styles=False,chain_styles=(ChainStyle(key,4,None),))
            s=self.r.editors.open(reset,asset);self.session=s;self.run_editor()
            record=next(iter(self.style_bytes(s.version).values()))
            self.assertEqual(struct.unpack_from('4I',record)[3],4);self.assertLess(struct.unpack_from('4f',record,16)[3],0.)
            # Teardown must drain a pending upstream pin before destroying its
            # arena; the inherited teardown asserts zero tracked payload/GL errors.
            from tse_gpu.neighborhood import NeighborhoodSettings
            self.r.neighborhood.request('pending-authored-prefix',(self.node,),NeighborhoodSettings((512,512)))
            self.assertTrue(self.r.neighborhood.busy)
        finally:asset.release()
