"""Raster Canny as an actual inverse-sampling transform; CPU oracles are test-only."""
from dataclasses import replace
from pathlib import Path
import gzip,json,math,struct,time,unittest
import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer
from tse_gpu.transforms import CannyEdge,Wrap,Crop,Rotate,Border,CircleMask
from tse_gpu.pixel_graph import GraphSettings
from tse_gpu.neighborhood import NeighborhoodSettings
from tests.reference_transforms import mapping


class CannyTransformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.ctx=moderngl.create_standalone_context(require=430)
    @classmethod
    def tearDownClass(cls):cls.ctx.release()
    def setUp(self):
        self.r=Renderer(self.ctx)
        self.image=Image.new('RGBA',(4,3));self.image.putdata([(x*60,y*100,90,(255,128)[(x+y)%2]) for y in range(3) for x in range(4)])
        self.r.upload(self.image.size,self.image.tobytes())
        self.target=self.ctx.simple_framebuffer((19,17));self.target.use()
        self.maps={}
    def tearDown(self):
        self.r.release();self.target.release();self.assertEqual(self.ctx.error,'GL_NO_ERROR')
        if self.r._neighborhood:self.assertEqual(self.r.neighborhood.counters.allocated_bytes,0)
    def finish(self,job):
        deadline=time.monotonic()+20
        while self.r.neighborhood.busy or (self.r._pixel_graphs and self.r.pixel_graphs.busy):
            self.r.neighborhood.advance(self.target,32)
            if self.r._pixel_graphs:self.r.pixel_graphs.advance(self.target,32)
            self.assertLess(time.monotonic(),deadline);time.sleep(.0001)
        self.assertEqual(job.status,'ready',job.error)
        return job.result
    def drawing(self,node,name='straight',prefix=()):
        with gzip.open(Path(__file__).with_name('fixtures')/'canny'/(name+'.json.gz'),'rt') as f:fixture=json.load(f)
        source=fixture['input'];size=(source['width'],source['height'])
        job=self.r.pixel_graphs.request(node.drawing_id,prefix,GraphSettings(size,legacy_build=False))
        while self.r.neighborhood.busy:self.r.neighborhood.advance(self.target,32)
        data=[0]*math.prod(size)
        for x,y in source['edges']:data[x+y*size[0]]=1
        job.raster_job.result.texture('edges').write(struct.pack(f'{len(data)}I',*data))
        result=self.finish(job)
        self.ctx.memory_barrier(moderngl.TEXTURE_UPDATE_BARRIER_BIT)
        self.maps[node.drawing_id]=(size,struct.unpack(f'{math.prod(size)}I',result.texture('cleaned').read()))
        self.r.commit_canny(node,result)
        return result
    def output(self,nodes,size=(23,19),samples=1):
        try:data=self.r.export_rgba(size,nodes,samples)
        finally:self.target.use() # Caller restores its live FBO, as Preview does.
        return list(Image.frombytes('RGBA',size,data,'raw','RGBA',0,-1).get_flattened_data())
    def oracle(self,nodes,size,samples):
        def source(x,y):
            px=x*self.image.width-.5;py=y*self.image.height-.5;ix=math.floor(px);iy=math.floor(py);fx=px-ix;fy=py-iy
            result=[0.]*4
            for dx,dy,weight in ((0,0,(1-fx)*(1-fy)),(1,0,fx*(1-fy)),(0,1,(1-fx)*fy),(1,1,fx*fy)):
                c=self.image.getpixel(((ix+dx)%self.image.width,min(self.image.height-1,max(0,iy+dy))))
                for k in range(3):result[k]+=weight*c[k]/255*c[3]/255
                result[3]+=weight*c[3]/255
            return result
        def layer(acc,c):
            f=(1-acc[3])*c[3]
            return [acc[k]+f*c[k] for k in range(3)]+[acc[3]+f]
        result=[]
        for y in range(size[1]):
            for x in range(size[0]):
                total=[0.]*4
                for sy in range(samples):
                    for sx in range(samples):
                        uv=((x+(sx+.5)/samples)/size[0],(y+(sy+.5)/samples)/size[1]);acc=[0.]*4
                        for node in reversed(nodes):
                            if not node.enabled:continue
                            if isinstance(node,CannyEdge):
                                if node.drawing_id in self.maps:
                                    (w,h),mask=self.maps[node.drawing_id]
                                    if node.show_pixels and 0<=uv[1]<=1:
                                        px=int(uv[0]*w)%w;py=min(int((1-uv[1])*h),h-1)
                                        if mask[px+py*w]&1:acc=layer(acc,node.pixel_color)
                                    acc=layer(acc,node.background)
                            else:
                                uv,c=mapping(node,uv)
                                if c:acc=layer(acc,c)
                            if acc[3]>=1:break
                        else:
                            s=source(*uv);acc=[acc[k]+(1-acc[3])*s[k] for k in range(4)]
                        for k in range(4):total[k]+=acc[k]/samples**2
                straight=[v/total[3] if total[3] else 0 for v in total[:3]]+[total[3]]
                result.append(tuple(math.floor(min(1,max(0,v))*255+.5) for v in straight))
        return result
    def compare(self,nodes,size=(23,19),samples=1):
        for i,node in enumerate(nodes):
            if isinstance(node,CannyEdge):self.r.keep_canny(node,nodes[:i])
        actual=self.output(nodes,size,samples);expected=self.oracle(nodes,size,samples)
        self.assertLessEqual(max(abs(a-b) for ca,cb in zip(actual,expected) for a,b in zip(ca,cb)),2)

    def test_empty_drawing_is_identity_and_generated_pixels_have_native_orientation(self):
        node=CannyEdge(show_lines=False,show_pixels=True);self.compare((node,),samples=3)
        self.drawing(node,'loop')
        for size,samples in (((32,32),1),((53,41),1),((37,29),4)):
            self.compare((node,),size,samples)
        self.compare((node,Rotate(preset=2),Crop(.1,.2,.8,.9),Wrap(.17)),samples=3)

    def test_pixel_background_alpha_masks_and_two_canny_nodes_compose_per_subsample(self):
        a=CannyEdge(show_lines=False,show_pixels=True,pixel_color=(.8,.1,.2,.5),background=(.1,.7,.3,.25))
        b=CannyEdge(show_lines=False,show_pixels=True,pixel_color=(.2,.1,.8,.7),background=(0,0,0,0))
        self.drawing(a,'straight');self.drawing(b,'loop',prefix=(a,))
        for nodes in ((a,b),(b,a),(Wrap(.13),a,Border(.1,.2,.8,.9,(.3,.5,.2,.4)),b),
                      (CircleMask(diameter=.7,color=(.2,.3,.7,.3)),a,Rotate(turns=.17,color=(.4,.3,.2,.2)))):
            self.compare(nodes,samples=3)

    def test_style_and_use_are_uniform_only_and_preserve_gpu_graph(self):
        node=CannyEdge();self.drawing(node)
        graph=self.r.canny_result(node);self.r.draw(self.target,(19,17),(node,))
        builds=self.r.program_build_count;writes=self.r.uniform_writes;dispatches=self.r.pixel_graphs.counters.dispatches
        colored=replace(node,pixel_color=(1.,0.,0.,.4))
        self.r.draw(self.target,(19,17),(colored,))
        self.assertEqual(self.r.uniform_writes-writes,1)
        writes=self.r.uniform_writes
        self.r.draw(self.target,(19,17),(replace(colored,enabled=False),))
        self.assertEqual(self.r.uniform_writes-writes,1)
        self.assertEqual(self.r.program_build_count,builds);self.assertEqual(self.r.pixel_graphs.counters.dispatches,dispatches)
        self.assertIs(self.r.canny_result(node),graph)
        self.assertEqual((self.r.upload_count,self.r.readback_count),(1,0))
        self.compare((replace(colored,enabled=False),),samples=2)

    def test_upstream_staleness_is_explicit_downstream_edits_reuse_and_source_keeps_drawing(self):
        node=CannyEdge();original=self.drawing(node);asset=self.r.canny_result(node)
        stack=(Wrap(.1),node,Rotate(preset=2))
        with self.assertRaisesRegex(ValueError,'Keep current drawing'):self.output(stack)
        self.r.keep_canny(node,stack[:1]);self.output(stack)
        self.assertFalse(self.r.canny_stale(node,stack[:1]));self.output((stack[0],node,Wrap(.37)))
        self.assertFalse(self.r.canny_stale(node,())) # Returning to the original input reuses its drawing.
        self.assertIs(self.r.canny_result(node),asset);self.assertEqual(asset.input_key,original.input_key)
        self.r.upload((1,1),bytes([20,60,90,255]))
        self.assertTrue(asset.valid);self.assertTrue(self.r.canny_stale(node,()))
        with self.assertRaisesRegex(ValueError,'changed input'):self.output((node,))
        self.r.keep_canny(node,());self.output((node,))

    def test_neighborhood_generation_pins_upstream_canny_version_before_input_tiles(self):
        a=CannyEdge();b=CannyEdge();old=self.drawing(a,'straight');new=self.drawing(b,'loop')
        size=(523,311)
        job=self.r.neighborhood.request('frozen',(a,),NeighborhoodSettings(size))
        old_key=job.input_key
        self.r.commit_canny(a,new)
        result=self.finish(job)
        self.ctx.memory_barrier(moderngl.TEXTURE_UPDATE_BARRIER_BIT)
        captured=result.texture('input').read()
        self.r.commit_canny(a,old)
        expected=self.r.export_rgba(size,(a,))
        self.target.use()
        self.assertEqual(captured,expected)
        self.r.commit_canny(a,new)
        self.assertNotEqual(old_key[3],self.r.dependency_values((a,)))
        self.assertFalse(job.canny_bindings)

    def test_sampler_capacity_failure_is_explicit_and_node_ids_are_independent(self):
        a,b=CannyEdge(),CannyEdge();self.assertNotEqual(a.drawing_id,b.drawing_id)
        self.assertEqual(replace(a,pixel_color=(1,0,0,1)).drawing_id,a.drawing_id)
        limit=self.ctx.info['GL_MAX_TEXTURE_IMAGE_UNITS']
        with self.assertRaisesRegex(ValueError,'texture-unit limit'):
            self.r.draw(self.target,(19,17),tuple(CannyEdge() for _ in range(limit)))


if __name__=='__main__':unittest.main()
