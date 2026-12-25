"""Independent inspections of retained GPU geometry; readbacks are test-only."""
from dataclasses import replace
import math,struct,unittest
from tests import test_pixel_graph as graph_tests
from tse_gpu.raster_canny import _Buffer


class CurveFittingTests(unittest.TestCase):
    setUpClass=graph_tests.PixelGraphTests.__dict__['setUpClass']
    tearDownClass=graph_tests.PixelGraphTests.__dict__['tearDownClass']
    setUp=graph_tests.PixelGraphTests.setUp
    tearDown=graph_tests.PixelGraphTests.tearDown
    finish=graph_tests.PixelGraphTests.finish
    inject=graph_tests.PixelGraphTests.inject

    def records(self,result,name='fit_segments'):
        n=result.statistics['fit_segments' if name=='fit_segments' else 'fit_lines']
        data=result.buffer(name).read(size=96*n) if n else b''
        return [struct.unpack_from('4I16f4I',data,96*i) for i in range(n)]

    def test_legacy_straight_and_quadratic_geometry(self):
        for name in ('empty','straight','diagonal','arc','loop','junction','bristle','border','detector-default','detector-normalized'):
            with self.subTest(name=name):
                ref=graph_tests.load(name);source=ref.get('input') or ref['raw_map']
                result=self.finish(self.inject(name,source['edges'],(source['width'],source['height']),legacy_build=name.startswith('detector')))
                records=self.records(result)
                expected=[s for c in ref['stages'][-1]['map']['chains'] for s in c['segments']]
                # Stable chain keys need not have the Java collection's dense order.
                def key(s):return tuple(round(v,5) for v in (*s['p0'],*s['p2']))
                actual={tuple(round(v,5) for v in r[4:8]):r for r in records}
                self.assertEqual(len(records),len(expected),name)
                for s in expected:
                    self.assertIn(key(s),actual)
                    r=actual[key(s)];self.assertEqual(r[3],int(s['kind']=='quadratic'))
                    if r[3]:
                        for a,b in zip(r[8:10],s['p1']):self.assertAlmostEqual(a,b,places=5)
                    self.assertAlmostEqual(r[10],s['length'],places=5)
                    self.assertAlmostEqual(r[11],s['start_position'],places=5)
                self.g.release_node(name)

    def test_refit_preserves_graph_and_cancellation_checkpoint(self):
        points=[(x,10+(x-16)**2//32) for x in range(4,29)]
        result=self.finish(self.inject('fit',points,legacy_build=False))
        pin=self.g.pin(result);graph=result.buffer('chain_pixels');texture=result.texture('graph')
        counters=self.r.neighborhood.counters
        runs=(counters.input_runs,counters.convolution_runs,counters.gradient_runs)
        changed=self.finish(self.g.request('fit',(),replace(result.settings,line_tolerance=.3,curve_preference=2.4)))
        self.assertIs(changed.buffer('chain_pixels'),graph);self.assertIs(changed.texture('graph'),texture)
        self.assertEqual(runs,(counters.input_runs,counters.convolution_runs,counters.gradient_runs))
        data=changed.buffer('fit_segments').read()
        again=self.finish(self.g.request('fit',(),replace(result.settings,line_tolerance=.3,curve_preference=2.4)))
        self.assertIs(again,changed);self.assertEqual(data,again.buffer('fit_segments').read())
        restored=self.g.restore('fit',pin)
        self.assertIs(restored.buffer('fit_segments'),pin.buffer('fit_segments'))
        pending=self.g.request('fit',(),replace(result.settings,curve_preference=4.))
        self.g.advance(self.target,1);pending.cancel();self.finish(pending,'cancelled')
        self.assertIs(self.g.entries['fit'].result,restored);pin.release()

    def test_two_incidence_merge_and_conflicting_adjacent_merges(self):
        # Authored structural nodes can preserve degree-two splits. Inject their
        # exact GPU records to exercise merging independently of pixel cleanup.
        result=self.finish(self.inject('merge',[],legacy_build=False))
        paths=[list(range(3,10)),list(range(9,16)),list(range(15,22))]
        native=[x+10*32 for path in paths for x in path]
        heads=[]
        for i,path in enumerate(paths):heads.extend([i*7,7,i,i+1,0,0,path[0]*32+10,3])
        nodes=[3+320,0,0,1,9+320,0,1,2,15+320,0,3,2,21+320,0,5,1]
        adjacency=[0,0,0,1,1,0,1,1,2,0,2,1]
        for name,values in (('chains',heads),('chain_pixels',native),('nodes',nodes),('node_chains',adjacency)):
            result.buffers[name].release();result.buffers[name]=_Buffer(self.g.raster,len(values)*4)
            result.buffer(name).write(struct.pack(f'{len(values)}I',*values))
        result.statistics=dict(result.statistics,chains=3,ordered_pixels=21,nodes=4,seeds=6)
        fitted=self.finish(self.g.request('merge',(),replace(result.settings,line_tolerance=2.)))
        self.assertEqual(fitted.statistics['fit_merges'],2)
        self.assertEqual(fitted.statistics['fit_ordered_pixels'],19)
        self.assertEqual(fitted.statistics['fit_lines'],3)
        records=self.records(fitted)
        self.assertEqual(records[0][4:6],(3.5/32,10.5/32))
        self.assertEqual(records[-1][6:8],(21.5/32,10.5/32))
        points=struct.unpack('19I',fitted.buffer('line_pixels').read(size=19*4))
        self.assertEqual(points,tuple(x+320 for x in range(3,22)))

    def test_preference_reuses_lines_and_refits_are_deterministic(self):
        ref=graph_tests.load('arc');source=ref['input']
        a=self.finish(self.inject('arc',source['edges'],legacy_build=False))
        line=a.buffer('line_segments');vertices=a.buffer('line_vertices');before=line.read();original=self.records(a)
        builds=self.g.counters.line_builds
        b=self.finish(self.g.request('arc',(),replace(a.settings,curve_preference=.5)))
        self.assertIs(b.buffer('line_segments'),line);self.assertIs(b.buffer('line_vertices'),vertices)
        self.assertEqual(before,line.read());self.assertEqual(builds,self.g.counters.line_builds)
        c=self.finish(self.g.request('arc',(),a.settings))
        self.assertEqual(original,self.records(c))

    def test_merge_reverses_endpoint_directions_and_preserves_a_closed_path(self):
        for closed in (False,True):
            with self.subTest(closed=closed):
                a=[(x,8) for x in range(4,13)]
                b=([(12,y) for y in range(8,17)]+[(x,16) for x in range(11,3,-1)]+
                   [(4,y) for y in range(15,7,-1)]) if closed else [(x,8) for x in range(12,23)]
                # Both input arrays point towards their shared node.
                b=b[::-1]
                result=self.finish(self.inject('reverse',[],legacy_build=False))
                pa=[x+y*32 for x,y in a];pb=[x+y*32 for x,y in b]
                # Node 0 is the join, so the deterministic first merge reverses A.
                heads=[0,len(a),1,0,0,0,0,0,len(a),len(b),1 if closed else 2,0,0,0,0,0]
                adjacency=[0,1,1,1,0,0,1,0]
                nodes=[pa[-1],0,0,2,pa[0],0,2,2 if closed else 1]
                if not closed:nodes.extend([pb[0],0,3,1])
                for buffer,values in (('chains',heads),('chain_pixels',pa+pb),('nodes',nodes),('node_chains',adjacency)):
                    result.buffers[buffer].release();result.buffers[buffer]=_Buffer(self.g.raster,len(values)*4)
                    result.buffer(buffer).write(struct.pack(f'{len(values)}I',*values))
                result.statistics=dict(result.statistics,chains=2,ordered_pixels=len(a)+len(b),nodes=2 if closed else 3,seeds=4)
                fitted=self.finish(self.g.request('reverse',(),replace(result.settings,line_tolerance=.9)))
                self.assertEqual(fitted.statistics['fit_merges'],1)
                n=len(a)+len(b)-1
                values=struct.unpack(f'{n}I',fitted.buffer('line_pixels').read(size=4*n))
                self.assertEqual(values,tuple(pa+pb[::-1][1:]))
                if closed:self.assertEqual(values[0],values[-1])
                self.g.release_node('reverse')

    def test_non_square_corner_s_curve_repeated_points_and_error_records(self):
        def distance(p,a,b,c):
            # Independent double-precision oracle: bracket minima with a dense
            # grid, then golden-section refinement. No shader root formulas.
            def d(t):
                q=[(1-t)**2*a[k]+2*t*(1-t)*b[k]+t*t*c[k] for k in (0,1)]
                return sum((p[k]-q[k])**2 for k in (0,1))
            values=[d(i/256) for i in range(257)];best=min(values)
            for i in range(1,256):
                if values[i]>values[i-1] or values[i]>values[i+1]:continue
                lo,hi=(i-1)/256,(i+1)/256
                for _ in range(45):
                    u=lo+(hi-lo)*.3819660112501051;v=lo+(hi-lo)*.6180339887498949
                    if d(u)<d(v):hi=v
                    else:lo=u
                best=min(best,d((lo+hi)*.5))
            return math.sqrt(best)
        cases={
            'corner':[(x,8) for x in range(4,24)]+[(23,y) for y in range(9,26)],
            's':[(x,round(18+8*math.sin((x-4)/39*2*math.pi))) for x in range(4,44)],
            'repeated':[(12,15)]*8,
            'singleton':[(5,5)],
        }
        for name,points in cases.items():
            with self.subTest(name=name):
                result=self.finish(self.inject(name,[],(64,32),legacy_build=False))
                native=[x+y*64 for x,y in points];n=len(points)
                for buffer,values in (
                    ('chains',[0,n,0,1,0,0,0,0]),('chain_pixels',native),
                    ('nodes',[native[0],0,0,1,native[-1],0,1,1]),('node_chains',[0,0,0,1])):
                    result.buffers[buffer].release();result.buffers[buffer]=_Buffer(self.g.raster,max(16,4*len(values)))
                    result.buffer(buffer).write(struct.pack(f'{len(values)}I',*values))
                result.statistics=dict(result.statistics,chains=1,ordered_pixels=n,nodes=2,seeds=2)
                fit=self.finish(self.g.request(name,(),replace(result.settings,line_tolerance=.7,curve_preference=1.8)))
                previous=0.;maximum=0.
                for r in self.records(fit):
                    self.assertTrue(all(math.isfinite(v) for v in r[4:20]))
                    self.assertAlmostEqual(r[11],previous,places=5);previous+=r[10]
                    a,b,c=r[4:6],r[8:10],r[6:8]
                    if not r[3]:b=tuple((a[k]+c[k])/2 for k in (0,1))
                    errors=[distance(((x+.5)/32,(y+.5)/32),a,b,c) for x,y in points[r[1]:r[2]+1]]
                    self.assertAlmostEqual(max(errors),r[16],delta=2e-5)
                    maximum=max(maximum,max(errors)*32)
                    for t in (i/32 for i in range(33)):
                        q=[(1-t)**2*a[k]+2*t*(1-t)*b[k]+t*t*c[k] for k in (0,1)]
                        self.assertTrue(r[12]-1e-6<=q[0]<=r[14]+1e-6 and r[13]-1e-6<=q[1]<=r[15]+1e-6)
                self.assertAlmostEqual(maximum,fit.statistics['fit_max_error'],delta=.001)

    def test_fit_guard_budget_and_settings_validation(self):
        result=self.finish(self.inject('guard',[(x,10) for x in range(4,25)],legacy_build=False))
        pinned=self.g.pin(result);bytes_before=pinned.buffer('fit_segments').read()
        failed=self.g.request('guard',(),replace(result.settings,line_tolerance=.9,max_fit_batches=1))
        self.finish(failed,'failed')
        self.assertEqual(self.g.entries['guard'].result.buffer('fit_segments').read(),bytes_before)
        self.g.raster.memory_budget=self.g.raster.counters.allocated_bytes+16
        failed=self.g.request('guard',(),replace(result.settings,line_tolerance=.8))
        self.finish(failed,'failed');self.assertEqual(pinned.buffer('fit_segments').read(),bytes_before)
        pinned.release()
        for change in ({'line_tolerance':float('nan')},{'curve_preference':0},{'max_fit_batches':0}):
            with self.assertRaises(ValueError):replace(result.settings,**change)

    def test_review_views_preserve_geometry_transfers_and_export(self):
        ref=graph_tests.load('arc')
        result=self.finish(self.inject('review',ref['input']['edges'],legacy_build=False))
        counts=(self.g.counters.dispatches,self.r.upload_count,self.r.readback_count)
        geometry=result.buffer('fit_segments');data=geometry.read()
        framebuffer=self.ctx.simple_framebuffer((256,256))
        try:
            for stage in ('fit_lines','fit_curves','fit_controls','fit_compare'):
                self.r.draw_canny_stage(framebuffer,(256,256),result,stage)
                image=framebuffer.read(components=3)
                self.assertTrue(any(image))
                # Legacy endpoint (7.5,10.5)/32 is Y-up; the red marker must
                # appear there in this independent framebuffer observation.
                color=image[(60+84*256)*3:(60+84*256)*3+3]
                self.assertGreater(color[0],200);self.assertLess(color[1],120)
                self.r.draw_canny_stage(framebuffer,(256,256),result,stage,(.1,.2,.9,.8))
            self.assertIs(geometry,result.buffer('fit_segments'));self.assertEqual(data,geometry.read())
            self.assertEqual(counts,(self.g.counters.dispatches,self.r.upload_count,self.r.readback_count))
        finally:self.target.use();framebuffer.release()


if __name__=='__main__':unittest.main()
