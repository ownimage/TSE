"""GPU raster stages versus captured Java and independent connectivity fixtures."""
from dataclasses import replace
from pathlib import Path
from collections import deque
import gzip
import json
import math
import random
import struct
import time
import unittest
from unittest.mock import patch
import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer
from tse_gpu.raster_canny import CannySettings, threshold
from tse_gpu.neighborhood import f32, gaussian_weights


def connected(magnitude,w,h,low,high):
    """Independent test-only BFS, including branches and border checks."""
    reached={i for i,v in enumerate(magnitude) if v>0 and v>=high}
    queue=deque(reached)
    while queue:
        i=queue.popleft();x,y=i%w,i//w
        for dy in (-1,0,1):
            for dx in (-1,0,1):
                a,b=x+dx,y+dy
                if 0<=a<w and 0<=b<h:
                    j=a+b*w
                    if magnitude[j]>0 and magnitude[j]>=low and j not in reached:
                        reached.add(j);queue.append(j)
    return reached


class RasterCannyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx=moderngl.create_standalone_context(require=430)

    @classmethod
    def tearDownClass(cls):
        cls.ctx.release()

    def setUp(self):
        self.r=Renderer(self.ctx)
        self.r.upload((1,1),bytes([0,0,0,255]))
        self.target=self.ctx.simple_framebuffer((13,11));self.target.use()
        self.s=self.r.neighborhood

    def tearDown(self):
        self.r.release();self.target.release()
        self.assertEqual(self.ctx.error,'GL_NO_ERROR')
        self.assertEqual(self.s.counters.allocated_bytes,0)

    def finish(self,job,expect='ready'):
        deadline=time.monotonic()+20
        failure=None
        while self.s.busy:
            try:self.s.advance(self.target,32)
            except RuntimeError as exc:failure=exc
            if time.monotonic()>deadline:self.fail(f'GPU job timeout at {job.stage_name}')
            time.sleep(.0001)
        self.assertEqual(job.status,expect,job.error)
        if expect=='ready':self.assertIsNone(failure)
        return job.result

    def values(self,result,name,code='f',components=1):
        self.ctx.memory_barrier(moderngl.TEXTURE_UPDATE_BARRIER_BIT)
        n=components*result.settings.size[0]*result.settings.size[1]
        return struct.unpack(f'{n}{code}',result.texture(name).read())

    def injected(self,magnitude,w,h,**values):
        # Inject a known suppressed magnitude only in this test harness. The
        # production path always calculates it on GPU from the upstream prefix.
        job=self.s.request('injected',(),CannySettings((w,h),low_threshold=5,high_threshold=10,**values))
        job.planes['magnitude'].texture.write(struct.pack(f'{len(magnitude)}f',*magnitude))
        job.stage=job.stages.index('classification')
        for name in job.stages[:job.stage]:
            job.done.add(name);job.revisions[name]=0
        return job

    def test_captured_stages_default_and_normalized(self):
        folder=Path(__file__).with_name('fixtures')/'canny'
        for normalize in (False,True):
            name='detector-normalized' if normalize else 'detector-default'
            with gzip.open(folder/(name+'.json.gz'),'rt') as stream:ref=json.load(stream)
            image=Image.open(folder/(name+'-input.png')).convert('RGBA');image.putalpha(255)
            self.r.upload(image.size,image.tobytes())
            result=self.finish(self.s.request('fixture',(),CannySettings(image.size,contrast_normalized=normalize)))
            for stage,oracle in [('luminance','luminance'),('normalized_luminance','normalized_luminance'),
                                 ('convolution_x','xConv'),('convolution_y','yConv')]:
                actual=self.values(result,stage)
                self.assertLessEqual(max(abs(a-b)/(1+abs(b)) for a,b in zip(actual,ref[oracle])),1e-5,stage)
            gradient=self.values(result,'gradient',components=2)
            for axis,oracle in enumerate(('xGradient','yGradient')):
                self.assertLessEqual(max(abs(a-b)/(1+abs(b)) for a,b in zip(gradient[axis::2],ref[oracle])),1e-5,oracle)
            magnitude=self.values(result,'magnitude')
            mismatch=[i for i,(a,b) in enumerate(zip(magnitude,ref['magnitude'])) if a!=b]
            self.assertEqual(mismatch,[],f'{name}: suppression differs at {mismatch[:10]}')
            expected=connected(magnitude,*image.size,1,1)
            edges=self.values(result,'edges','I')
            self.assertEqual({i for i,v in enumerate(edges) if v},expected)
            self.ctx.memory_barrier(moderngl.BUFFER_UPDATE_BARRIER_BIT)
            bins=struct.unpack('512I',result.buffer('histogram').read())
            self.assertEqual(sum(bins[:256]),image.width*image.height)
            remap=[0]*256;hist=[ref['luminance'].count(i) for i in range(256)];total=0;j=0
            for i,v in enumerate(hist):
                total+=v;target=total*255//(image.width*image.height)
                for k in range(j+1,target+1):remap[k]=i
                j=target
            self.assertEqual(list(bins[256:]),remap)
        self.assertEqual(self.r.readback_count,0)
        self.assertGreater(self.s.counters.status_reads,0)
        self.assertEqual(self.s.counters.status_read_bytes,4*self.s.counters.status_reads)

    def test_branch_and_long_winding_path_converge(self):
        for w,h in ((9,9),(260,79)):
            m=[0.]*(w*h)
            if w==9:
                for i in range(1,8):m[4+w*i]=m[i+w*4]=5.
                m[4+w*4]=20.
            else:
                for row,y in enumerate(range(1,h-1,3)):
                    for x in range(1,w-1):m[x+w*y]=5.
                    x=w-2 if row%2==0 else 1
                    for yy in range(y,min(y+4,h-1)):m[x+w*yy]=5.
                m[1+w]=20.
            result=self.finish(self.injected(m,w,h))
            actual={i for i,v in enumerate(self.values(result,'edges','I')) if v}
            self.assertEqual(actual,connected(m,w,h,5,10))
            self.assertEqual(len(actual),13 if w==9 else sum(v>0 for v in m))
            self.s.release_node('injected')

    def test_random_components_and_threshold_boundaries(self):
        rng=random.Random(637)
        for low,high in ((0,0),(0,10),(5,10),(10,5),(100,100)):
            w,h=41,27;m=[rng.choice((0.,0.,1.,4.,5.,9.,10.,50.,100.)) for _ in range(w*h)]
            job=self.injected(m,w,h)
            job.settings=replace(job.settings,low_threshold=low,high_threshold=high)
            result=self.finish(job)
            actual={i for i,v in enumerate(self.values(result,'edges','I')) if v}
            self.assertEqual(actual,connected(m,w,h,threshold(low),threshold(high)))
            self.s.release_node('injected')

    def test_solid_tiny_and_no_strong_edges(self):
        solid=json.loads((Path(__file__).with_name('fixtures')/'canny-raster-solid.json').read_text())
        for intensity in (0,173,255):
            self.r.upload((1,1),bytes([intensity]*3+[255]))
            for size in ((1,1),(2,3),(19,19),(83,71)):
                result=self.finish(self.s.request('solid',(),CannySettings(size,low_threshold=0,high_threshold=0)))
                edges=self.values(result,'edges','I')
                if size==(83,71):
                    # Preserve the demonstrated legacy corner/border candidates
                    # on bright solids rather than silently changing its bounds.
                    expected=next(c['suppressed_nonzero'] for c in solid['cases'] if c['luminance']==intensity)
                    actual=[[i%83,i//83,int(v)] for i,v in enumerate(self.values(result,'magnitude')) if v]
                    self.assertEqual(actual,expected)
                    self.assertEqual({i for i,v in enumerate(edges) if v},{x+y*83 for x,y,_ in expected})
                else:self.assertFalse(any(edges),(intensity,size))
                self.s.release_node('solid')
        m=[5.]*256
        result=self.finish(self.injected(m,16,16))
        self.assertFalse(any(self.values(result,'edges','I')))

    def test_threshold_reuse_cancel_and_nonconvergence_keep_accepted_result(self):
        settings=CannySettings((24,24))
        original=self.finish(self.s.request('cache',(),settings))
        before=(self.s.counters.convolution_runs,self.s.counters.gradient_runs,self.s.counters.suppression_runs)
        job=self.s.request('cache',(),replace(settings,low_threshold=2,high_threshold=3))
        changed=self.finish(job)
        self.assertEqual(before,(self.s.counters.convolution_runs,self.s.counters.gradient_runs,self.s.counters.suppression_runs))
        self.assertIs(changed.texture('gradient'),original.planes['gradient'].texture)
        pending=self.s.request('cache',(),replace(settings,contrast_normalized=True))
        self.s.advance(self.target,1);pending.cancel()
        while self.s.busy:self.s.advance(self.target)
        self.assertTrue(changed.valid)
        m=[5.]*1024;m[0]=20.
        prior=self.finish(self.injected(m,32,32))
        failure=self.injected(m,32,32,max_connectivity_rounds=1)
        self.finish(failure,'failed')
        self.assertTrue(prior.valid)
        self.assertIsNone(failure.result)
        self.assertIn('did not converge',failure.error)

    def test_noisy_nondefault_kernel_across_tiles(self):
        rng=random.Random(831)
        w,h=269,263
        data=bytearray(rng.randbytes(w*h*4));data[3::4]=bytes([255])*(w*h)
        self.r.upload((w,h),data)
        settings=CannySettings((w,h),radius=1.8,kernel_width=9,low_threshold=10,high_threshold=40)
        result=self.finish(self.s.request('noise',(),settings))
        luma=self.values(result,'normalized_luminance')
        xc,yc=(self.values(result,name) for name in ('convolution_x','convolution_y'))
        grad=self.values(result,'gradient',components=2)
        weights=gaussian_weights(settings.radius,settings.kernel_width);k=len(weights)
        sigma2=f32(f32(2*f32(settings.radius))*f32(settings.radius))
        diff=[f32(f32(math.exp(f32(-f32((i+.5)**2)/sigma2)))-
                  f32(math.exp(f32(-f32((i-.5)**2)/sigma2)))) for i in range(k)]
        # Sample both sides of tile boundaries, independently of dispatch order.
        for x,y in ((16,18),(254,255),(255,254),(256,249),(250,256)):
            i=x+y*w
            for conv,step in ((xc,1),(yc,w)):
                value=f32(luma[i]*weights[0])
                for j in range(1,k):value=f32(value+f32(weights[j]*f32(luma[i-j*step]+luma[i+j*step])))
                self.assertAlmostEqual(conv[i],value,places=4)
            for axis,conv,step in ((0,yc,1),(1,xc,w)):
                value=0.
                for j in range(1,k):value=f32(value+f32(diff[j]*f32(conv[i-j*step]-conv[i+j*step])))
                self.assertAlmostEqual(grad[2*i+axis],value,places=4)
        magnitude=self.values(result,'magnitude')
        actual={i for i,v in enumerate(self.values(result,'edges','I')) if v}
        self.assertTrue(actual)
        self.assertEqual(actual,connected(magnitude,w,h,10,40))

    def test_large_histogram_products_and_fractional_thresholds(self):
        self.finish(self.s.request('table',(),CannySettings((1,1))))
        counts=[0]*256;counts[5]=20_000_001;counts[89]=37_000_007;counts[255]=43_000_003
        total=sum(counts)
        buffer=self.ctx.buffer(struct.pack('512I',*counts,*([0]*256)))
        try:
            buffer.bind_to_storage_buffer(0)
            p=self.s.canny_programs['contrast_table'];p['pixel_count'].value=total;p.run(1,1)
            self.ctx.memory_barrier(moderngl.BUFFER_UPDATE_BARRIER_BIT)
            actual=struct.unpack('512I',buffer.read())[256:]
            expected=[0]*256;acc=last=0
            for i,count in enumerate(counts):
                acc+=count;target=acc*255//total
                for j in range(last+1,target+1):expected[j]=i
                last=target
            self.assertEqual(list(actual),expected)
        finally:buffer.release()
        for value,expected in ((0,0),(.49,0),(.5,1),(1.49,1),(1.5,2),(99.5,100),(100,100)):
            self.assertEqual(threshold(value),expected)

    def test_luminance_rounding_at_half_integer_boundaries(self):
        # Integer RGB triples exactly at a decimal half, and either side of it.
        colors=[]
        for r in range(256):
            for g in range(0,256,7):
                for b in range(0,256,3):
                    if (299*r+587*g+114*b)%1000 in (499,500,501):colors.append((r,g,b,255))
        colors=colors[:4096]
        self.r.upload((len(colors),1),bytes(v for c in colors for v in c))
        result=self.finish(self.s.request('rounding',(),CannySettings((len(colors),1))))
        expected=[math.floor(f32(f32(f32(f32(.299)*r)+f32(f32(.587)*g))+f32(f32(.114)*b))+.5)
                  for r,g,b,_ in colors]
        self.assertEqual(self.values(result,'luminance'),tuple(expected))

    def test_diagnostic_stages_and_top_left_region_use_gpu(self):
        # A nonsymmetric source gives the diagnostic its own origin test.
        w,h=8,6
        source=bytes(c for y in range(h) for x in range(w) for c in (x*30,y*40,70,255))
        self.r.upload((w,h),source)
        result=self.finish(self.s.request('view',(),CannySettings((w,h))))
        small=self.ctx.simple_framebuffer((4,3))
        try:
            for stage in ('input','luminance','normalized_luminance','convolution_x','convolution_y',
                          'gradient_x','gradient_y','gradient','magnitude','classification','edges','histogram','contrast_table'):
                self.r.draw_canny_stage(small,(4,3),result,stage)
                self.assertEqual(self.ctx.error,'GL_NO_ERROR',stage)
            self.r.draw_canny_stage(small,(4,3),result,'input',(0,0,.5,.5))
            actual=small.read(components=4)
            expected=b''.join(source[(y*w)*4:(y*w+4)*4] for y in reversed(range(3)))
            self.assertEqual(actual,expected)
            self.assertEqual(self.r.readback_count,0)
            with self.assertRaises(ValueError):self.r.draw_canny_stage(small,(4,3),result,region=(0,1,1,0))
        finally:
            self.target.use()
            small.release()

    def test_stage_reuse_budget_and_cancel_during_connectivity(self):
        settings=CannySettings((32,32))
        first=self.finish(self.s.request('reuse',(),settings))
        second=self.finish(self.s.request('reuse',(),replace(settings,contrast_normalized=True)))
        self.assertIs(first.planes['input'],second.planes['input'])
        self.assertIs(first.buffers['histogram'],second.buffers['histogram'])
        self.assertEqual(self.s.counters.histogram_runs,1)
        third=self.finish(self.s.request('reuse',(),replace(second.settings,radius=2.,kernel_width=7)))
        self.assertIs(second.planes['normalized_luminance'],third.planes['normalized_luminance'])
        self.assertEqual(self.s.counters.normalization_runs,2)
        allocated=self.s.counters.allocated_bytes
        self.s.memory_budget=allocated
        with self.assertRaisesRegex(ValueError,'memory budget'):
            self.s.request('reuse',(),replace(third.settings,high_threshold=10))
        self.assertTrue(third.valid);self.assertEqual(self.s.counters.allocated_bytes,allocated)
        self.s.memory_budget=256*1024*1024
        pending=self.s.request('reuse',(),replace(third.settings,high_threshold=10))
        while pending.cc_phase!='wait':self.s.advance(self.target,1)
        self.assertIsNotNone(pending.round_fence)
        pending.cancel()
        self.finish(pending,'cancelled')
        self.assertTrue(third.valid);self.assertIsNone(pending.result)
        self.assertEqual(self.s.counters.allocated_bytes,allocated)
        self.r.upload((1,1),bytes([255,255,255,255]))
        self.assertFalse(third.valid);self.assertEqual(self.s.counters.allocated_bytes,0)

    def test_failed_scratch_allocation_preserves_result_and_releases_draft(self):
        settings=CannySettings((32,32))
        accepted=self.finish(self.s.request('failure',(),settings))
        allocated=self.s.counters.allocated_bytes
        original=self.ctx.buffer
        def failing(*args,**kwargs):
            if kwargs.get('reserve')==8*32*32:raise RuntimeError('Simulated SSBO allocation failure')
            return original(*args,**kwargs)
        with patch.object(self.ctx,'buffer',side_effect=failing):
            with self.assertRaisesRegex(RuntimeError,'allocation failure'):
                self.s.request('failure',(),replace(settings,contrast_normalized=True))
        self.assertTrue(accepted.valid)
        self.assertEqual(self.s.counters.allocated_bytes,allocated)


if __name__=='__main__':unittest.main()
