"""Test-only GPU inspections against Java snapshots and topology invariants."""
from dataclasses import replace
from pathlib import Path
import gzip,json,struct,time,unittest
import random
from collections import Counter
import moderngl
from tse_gpu.renderer import Renderer
from tse_gpu.pixel_graph import GraphSettings


FOLDER=Path(__file__).with_name('fixtures')/'canny'


def load(name):
    with gzip.open(FOLDER/(name+'.json.gz'),'rt') as f:return json.load(f)


def canonical(points):
    points=tuple(map(tuple,points))
    if points[0]!=points[-1]:return min(points,points[::-1])
    ring=points[:-1];variants=[]
    for seq in (ring,ring[::-1]):
        i=min(range(len(seq)),key=lambda k:seq[k]);variants.append(seq[i:]+seq[:i])
    return min(variants)


class PixelGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.ctx=moderngl.create_standalone_context(require=430)
    @classmethod
    def tearDownClass(cls):cls.ctx.release()
    def setUp(self):
        self.r=Renderer(self.ctx);self.r.upload((1,1),bytes([0,0,0,255]))
        self.target=self.ctx.simple_framebuffer((16,16));self.target.use()
        self.g=self.r.pixel_graphs
    def tearDown(self):
        self.r.release();self.target.release()
        self.assertEqual(self.ctx.error,'GL_NO_ERROR')
        self.assertEqual(self.r.neighborhood.counters.allocated_bytes,0)
    def finish(self,job,expect='ready',*,timeout=30):
        deadline=time.monotonic()+timeout
        while self.g.busy or self.r.neighborhood.busy:
            self.r.neighborhood.advance(self.target,64)
            try:self.g.advance(self.target,64)
            except (RuntimeError,ValueError):
                if expect=='ready':raise
            if time.monotonic()>deadline:self.fail(job.stage_name)
            time.sleep(.0001)
        self.assertEqual(job.status,expect,job.error)
        return job.result
    def inject(self,name,points,size=(32,32),**settings):
        job=self.g.request(name,(),GraphSettings(size,**settings))
        while self.r.neighborhood.busy:self.r.neighborhood.advance(self.target,64)
        mask=[0]*(size[0]*size[1])
        for x,y in points:mask[x+y*size[0]]=1
        job.raster_job.result.texture('edges').write(struct.pack(f'{len(mask)}I',*mask))
        return job
    def image(self,result,name):
        self.ctx.memory_barrier(moderngl.TEXTURE_UPDATE_BARRIER_BIT)
        n=result.settings.size[0]*result.settings.size[1]
        return struct.unpack(f'{n}I',result.texture(name).read())
    def buffer(self,result,name,count,components=1):
        self.ctx.memory_barrier(moderngl.BUFFER_UPDATE_BARRIER_BIT)
        return struct.unpack(f'{count*components}I',result.buffer(name).read(size=count*components*4)) if count else ()
    def chains(self,result):
        c=result.statistics['chains'];p=result.statistics['ordered_pixels'];w=result.settings.size[0]
        heads=self.buffer(result,'chains',c,8);pixels=self.buffer(result,'chain_pixels',p)
        return [[(i%w,i//w) for i in pixels[heads[k*8]:heads[k*8]+heads[k*8+1]]] for k in range(c)]

    def test_captured_cleanup_and_ordered_chains(self):
        stages=('thin','nodes','bridges','bristles','cleaned')
        for name in ('empty','straight','diagonal','junction','loop','border','bristle','arc','detector-default','detector-normalized'):
            with self.subTest(name=name):
                ref=load(name);source=ref.get('input') or ref['raw_map']
                result=self.finish(self.inject(name,source['edges'],(source['width'],source['height']),legacy_build=name.startswith('detector')))
                for i,stage in enumerate(stages,1):
                    expected=ref['stages'][i]['map'];values=self.image(result,stage);w=source['width']
                    self.assertEqual({(k%w,k//w) for k,v in enumerate(values) if v&1},set(map(tuple,expected['edges'])),stage)
                    self.assertEqual({(k%w,k//w) for k,v in enumerate(values) if v&2},set(map(tuple,expected['nodes'])),stage+' nodes')
                expected=ref['stages'][7]['map']['chains']
                self.assertEqual(Counter(canonical(c) for c in self.chains(result)),Counter(canonical(c['pixels']) for c in expected))
                self.g.release_node(name)

    def invariants(self,result):
        w,h=result.settings.size;s=result.statistics
        flags=self.image(result,'graph');edges={i for i,v in enumerate(flags) if v&1}
        points=lambda i:(i%w,i//w)
        pixels=self.buffer(result,'pixels',s['active_pixels'],4)
        ids=pixels[::4];self.assertEqual(len(set(ids)),len(edges));self.assertEqual(set(ids),edges)
        self.assertEqual(list(ids),sorted(ids,key=lambda i:(i%w,i//w)))
        directions=((-1,-1),(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0))
        links=set();contacts=set()
        for k,i in enumerate(ids):
            x,y=points(i);mask=0
            for d,(dx,dy) in enumerate(directions):
                a,b=x+dx,y+dy;j=a+b*w
                if 0<=a<w and 0<=b<h and j in edges:
                    mask|=1<<d
                    (contacts if flags[i]&2 and flags[j]&2 else links).add(tuple(sorted((i,j))))
            self.assertEqual(pixels[4*k+1],mask)
        self.assertEqual(len(contacts),s['node_contacts'])
        chains=self.chains(result);found=[]
        for chain in chains:
            native=[x+y*w for x,y in chain]
            self.assertTrue(flags[native[0]]&2);self.assertTrue(flags[native[-1]]&2)
            self.assertTrue(all(not flags[i]&2 for i in native[1:-1]))
            self.assertEqual(len(set(native)),len(native)-int(native[0]==native[-1]))
            found.extend(tuple(sorted((a,b))) for a,b in zip(native,native[1:]))
        self.assertEqual(len(found),len(set(found)));self.assertEqual(set(found),links)
        heads=self.buffer(result,'chains',s['chains'],8)
        nodes=self.buffer(result,'nodes',s['nodes'],4);adj=self.buffer(result,'node_chains',s['seeds'],2)
        for node in range(s['nodes']):
            offset,count=nodes[4*node+2:4*node+4]
            for k in range(offset,offset+count):
                chain,side=adj[2*k:2*k+2]
                self.assertLess(chain,s['chains']);self.assertIn(side,(0,1))
                self.assertEqual(heads[8*chain+2+side],node)
        # Independent connected components over the retained bounded graph.
        remaining=set(edges);component=self.image(result,'components')
        while remaining:
            start=remaining.pop();group={start};queue=[start]
            while queue:
                i=queue.pop();x,y=points(i)
                for dx,dy in directions:
                    a,b=x+dx,y+dy;j=a+b*w
                    if 0<=a<w and 0<=b<h and j in remaining:remaining.remove(j);group.add(j);queue.append(j)
            key=min(x*h+y for x,y in map(points,group))
            self.assertTrue(all(component[i]==key for i in group))

    def test_long_winding_path_and_scan_across_partial_tiles(self):
        w,h=519,263;points=set()
        for row,y in enumerate(range(1,h-1,4)):
            points.update((x,y) for x in range(1,w-1))
            x=w-2 if row%2==0 else 1
            points.update((x,yy) for yy in range(y,min(y+5,h-1)))
        # 34k ordered pixels require ~15k fitting dispatches. Measured hardware
        # WSLg/D3D12 takes 37 s; retain the guard and every structural assertion.
        result=self.finish(self.inject('long',points,(w,h),legacy_build=False),timeout=90)
        self.assertEqual(result.statistics['chains'],1)
        self.assertGreater(result.statistics['ordered_pixels'],30000)
        self.invariants(result)
        self.assertEqual(self.r.readback_count,0)

    def test_graph_invariants_on_junctions_dense_contacts_and_disconnected_maps(self):
        rng=random.Random(914)
        cases=[{(x,16) for x in range(5,27)}|{(16,y) for y in range(5,17)},
               {(x,x) for x in range(4,28)}|{(31-x,x) for x in range(4,28)},
               {(x,y) for x in range(8,22) for y in range(8,22)},
               {(0,y) for y in range(3,29)}|{(31,y) for y in range(3,29)},
               {(x,y) for x in range(32) for y in range(32) if rng.random()<.22},
               {(2,2),(5,5),(6,5),(9,9),(10,10),(11,11)},
               {(x,y) for x in (5,7) for y in range(3,29)}]
        for i,points in enumerate(cases):
            with self.subTest(case=i):
                result=self.finish(self.inject(str(i),points,legacy_build=False));self.invariants(result)
                self.g.release_node(str(i))

    def test_interleaved_jobs_and_preview_restore_every_dispatch_binding(self):
        old=self.finish(self.inject('old',load('straight')['input']['edges'],legacy_build=False))
        a=self.inject('a',load('loop')['input']['edges'],legacy_build=False)
        b=self.inject('b',load('junction')['input']['edges'],legacy_build=False)
        deadline=time.monotonic()+20
        while self.g.busy:
            self.g.advance(self.target,1)
            self.r.draw_canny_stage(self.target,(16,16),old,'histogram')
            self.assertLess(time.monotonic(),deadline)
        self.assertEqual(a.status,b.status,'ready')
        for job in (a,b):self.invariants(job.result)
        for name,job in (('loop',a),('junction',b)):
            expected=load(name)['stages'][7]['map']['chains']
            self.assertEqual(Counter(canonical(c) for c in self.chains(job.result)),Counter(canonical(c['pixels']) for c in expected))

    def test_checkpoints_restore_exact_payload_and_identity_across_branches(self):
        a=self.finish(self.inject('history',load('straight')['input']['edges'],legacy_build=False))
        allocated=self.r.neighborhood.counters.allocated_bytes
        checkpoint_a=self.g.checkpoint('history')
        self.assertEqual(allocated,self.r.neighborhood.counters.allocated_bytes)
        def payload(r):
            self.ctx.memory_barrier(moderngl.ALL_BARRIER_BITS)
            return ({k:p.texture.read() for k,p in r.planes.items()}, {k:b.buffer.read() for k,b in r.buffers.items()})
        original=payload(checkpoint_a)
        b=self.finish(self.g.request('history',(),replace(a.settings,radius=2.)))
        checkpoint_b=self.g.checkpoint('history');second=payload(checkpoint_b)
        for checkpoint,expected in ((checkpoint_a,original),(checkpoint_b,second),(checkpoint_a,original)):
            before=self.g.counters.dispatches
            restored=self.g.restore('history',checkpoint)
            self.assertEqual(restored.revision,checkpoint.revision)
            self.assertIs(restored.buffer('chain_pixels'),checkpoint.buffer('chain_pixels'))
            self.assertEqual(payload(restored),expected)
            self.assertEqual(before,self.g.counters.dispatches)
        self.r.upload((1,1),bytes([255]*4))
        self.assertFalse(restored.valid);self.assertTrue(checkpoint_a.valid);self.assertEqual(payload(checkpoint_a),original)
        checkpoint_a.release();checkpoint_b.release()
        self.assertEqual(self.r.neighborhood.counters.allocated_bytes,0)

    def test_cancellation_budget_and_work_guard_keep_accepted_graph(self):
        settings=GraphSettings((32,32))
        accepted=self.finish(self.g.request('failure',(),settings))
        pending=self.g.request('failure',(),replace(settings,radius=2.))
        while not pending.submitted:
            self.r.neighborhood.advance(self.target,64);self.g.advance(self.target,1)
        pending.cancel();self.finish(pending,'cancelled')
        self.assertTrue(accepted.valid)
        failed=self.g.request('failure',(),replace(settings,max_graph_batches=1))
        self.finish(failed,'failed');self.assertTrue(accepted.valid);self.assertIsNone(failed.result)
        allocated=self.r.neighborhood.counters.allocated_bytes
        self.r.neighborhood.memory_budget=allocated+16
        failed=self.g.request('failure',(),replace(settings,max_graph_batches=2))
        self.finish(failed,'failed');self.assertTrue(accepted.valid)
        self.assertIn('memory budget',failed.error)
        self.assertEqual(self.r.neighborhood.counters.allocated_bytes,allocated)


if __name__=='__main__':unittest.main()
