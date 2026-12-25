"""Analytic GPU geometry, composition, sparse styles and immutable dependencies."""
from dataclasses import replace
from pathlib import Path
import math,random,struct,unittest
import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer
from tse_gpu.transforms import CannyEdge,ChainStyle,Rotate,Polar,Wrap,Border,CircleMask
from tse_gpu.neighborhood import NeighborhoodSettings
from tests.geometry_fixtures import authored,finish,closest
from tests.reference_transforms import mapping


class StyledCannyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.ctx=moderngl.create_standalone_context(require=430)
    @classmethod
    def tearDownClass(cls):cls.ctx.release()
    def setUp(self):
        self.r=Renderer(self.ctx);self.r.upload((1,1),bytes([64,128,192,128]))
        self.target=self.ctx.simple_framebuffer((32,32));self.target.use();self.specs={}
    def tearDown(self):
        self.r.release();self.target.release();self.assertEqual(self.ctx.error,'GL_NO_ERROR')
        if self.r._neighborhood:self.assertEqual(self.r.neighborhood.counters.allocated_bytes,0)
    def make(self,node,chains,size=(128,128)):
        result,specs=authored(self.r,self.target,node,chains,size);self.specs[node.drawing_id]=(specs,size)
        return result
    def output(self,nodes,size=(27,23),samples=1):
        for i,n in enumerate(nodes):
            if isinstance(n,CannyEdge):self.r.keep_canny(n,nodes[:i])
        try:return Image.frombytes('RGBA',size,self.r.export_rgba(size,nodes,samples),'raw','RGBA',0,-1)
        finally:self.target.use()
    def query(self,node,uv,shadow=False):
        chains,(w,h)=self.specs[node.drawing_id];p=(uv[0]*w/h,1-uv[1])
        thresholds=(node.short_length,node.medium_length,node.long_length)
        if node.equalize:
            fractions=((25,50,75),(20,50,75),(10,40,70))[node.equalize-1]
            lengths=sorted(c.get('pixels',25) for c in chains);total=sum(lengths);thresholds=[]
            for fraction in fractions:
                cumulative=0
                for length in lengths:
                    cumulative+=length
                    if cumulative>total*fraction//100:thresholds.append(length);break
        for chain in chains:
            count=chain.get('pixels',25);kind=0 if count<thresholds[0] else 1 if count<thresholds[1] else 2 if count<thresholds[2] else 3
            override=next((s for s in node.chain_styles if s.key==chain['key']),None)
            if override and override.thickness:kind=override.thickness-1
            if not kind or (shadow and kind!=3):continue
            width=(node.thin_width,node.medium_width,node.thick_width)[kind-1]/h*(node.shadow_width if shadow else 1)
            lengths=[math.dist(a,b)+math.dist(b,c) if b is not None else math.dist(a,c) for a,b,c in chain['segments']]
            total=sum(lengths);start=0.
            for (a,b,c),length in zip(chain['segments'],lengths):
                if b is None:
                    delta=tuple(c[k]-a[k] for k in (0,1));den=sum(v*v for v in delta)
                    t=min(1,max(0,sum((p[k]-a[k])*delta[k] for k in (0,1))/den)) if den else 0
                    error=sum((a[k]+t*delta[k]-p[k])**2 for k in (0,1))
                else:t,error=closest(p,a,b,c)
                fraction=1.
                if node.end_shape and node.end_length_type!=2 and total>0:
                    end=max(0,min(start+t*length,total-start-t*length))
                    fraction=min(1,end/(total*node.end_percent/100) if node.end_length_type==0 else end*h/node.end_pixels)
                radius=width
                if node.end_shape:
                    if node.end_shape==2:fraction=2*fraction-fraction*fraction
                    radius*=node.end_thickness+(1-node.end_thickness)*fraction
                if error<radius*radius:
                    color=override.color if override and override.color is not None else node.shadow_color if shadow else node.line_color
                    return (*color[:3],color[3]*(node.shadow_opacity if shadow else node.line_opacity))
                start+=length
        return (0.,0.,0.,0.)
    def oracle(self,nodes,size,samples):
        result=[]
        def layer(acc,c):
            f=(1-acc[3])*c[3];return [acc[k]+f*c[k] for k in range(3)]+[acc[3]+f]
        for y in range(size[1]):
            for x in range(size[0]):
                total=[0.]*4
                for sy in range(samples):
                    for sx in range(samples):
                        uv=((x+(sx+.5)/samples)/size[0],(y+(sy+.5)/samples)/size[1]);acc=[0.]*4
                        for node in reversed(nodes):
                            if not node.enabled:continue
                            if isinstance(node,CannyEdge):
                                if node.drawing_id in self.specs:
                                    if node.show_lines:acc=layer(acc,self.query(node,uv))
                                    if node.show_shadow:
                                        native=(max(0,uv[0]-node.shadow_x/1000),max(0,1-uv[1]-node.shadow_y/1000))
                                        acc=layer(acc,self.query(node,(native[0],1-native[1]),True))
                                    acc=layer(acc,(1,1,1,node.white_fade));acc=layer(acc,node.background)
                            else:
                                uv,color=mapping(node,uv)
                                if color:acc=layer(acc,color)
                            if acc[3]>=1:break
                        else:
                            acc=layer(acc,(64/255,128/255,192/255,128/255))
                        for k in range(4):total[k]+=acc[k]/samples**2
                out=[v/total[3] if total[3] else 0 for v in total[:3]]+[total[3]]
                result.append(tuple(math.floor(min(1,max(0,v))*255+.5) for v in out))
        return result
    def compare(self,nodes,size=(27,23),samples=1):
        actual=list(self.output(nodes,size,samples).get_flattened_data());expected=self.oracle(nodes,size,samples)
        self.assertLessEqual(max(abs(a-b) for ca,cb in zip(actual,expected) for a,b in zip(ca,cb)),2)

    def test_analytic_curves_lines_non_square_taper_shadow_and_alpha(self):
        node=CannyEdge(background=(.1,.3,.7,.2),line_color=(.9,.2,.1,.6),line_opacity=.7,
            medium_width=5,thick_width=7,long_length=20,show_shadow=True,shadow_color=(.2,.8,.1,.5),shadow_opacity=.8,
            shadow_x=17,shadow_y=-12,shadow_width=1.5,white_fade=.15)
        self.make(node,[dict(segments=[((.12,.2),(.8,.9),(1.2,.3))],pixels=25)],(192,128))
        for shape,unit in ((0,1),(1,0),(2,1),(2,2)):
            self.compare((replace(node,end_shape=shape,end_length_type=unit),),samples=2)
        self.compare((node,Rotate(preset=2),Wrap(.13)),samples=2)

    def test_masks_repeated_nodes_polar_bypass_and_white_fade_contribute_once(self):
        a=CannyEdge(background=(0,0,0,0),medium_width=8,line_color=(1,0,0,.4),end_shape=0,white_fade=.3)
        b=CannyEdge(background=(.1,.3,.2,.25),medium_width=6,line_color=(0,0,1,.6),end_shape=1,end_length_type=0)
        self.make(a,[dict(segments=[((.1,.2),None,(.9,.8))])])
        self.make(b,[dict(segments=[((.2,.7),(.3,.2),(.85,.4))])])
        self.compare((a,b),samples=2)
        self.compare((CircleMask(diameter=.8,color=(.3,.2,.7,.3)),a,Border(color=(.1,.5,.8,.4)),b),samples=2)
        self.compare((a,Polar(rotate=.12,color=(.2,.4,.1,.2))),samples=2)
        self.compare((replace(a,enabled=False),b),samples=2)

    def test_length_classes_equalization_and_stable_per_chain_overlap(self):
        a=CannyEdge(background=(0,0,0,0),thin_width=6,medium_width=8,thick_width=10,end_shape=0)
        chains=[dict(segments=[((.1,.25+i*.1),None,(.9,.25+i*.1))],pixels=count) for i,count in enumerate((5,10,20,40))]
        self.make(a,chains)
        for equalize in range(4):self.compare((replace(a,equalize=equalize,short_length=8,medium_length=15,long_length=30),))
        overlap=CannyEdge(background=(0,0,0,0),end_shape=0,medium_width=10)
        self.make(overlap,[dict(segments=[((.1,.5),None,(.9,.5))])]*3)
        styles=(ChainStyle((1,100,3),0,(1,0,0,.5)),ChainStyle((2,101,3),0,(0,0,1,1)))
        self.compare((replace(overlap,chain_styles=styles),))
        self.compare((replace(overlap,chain_styles=(replace(styles[0],thickness=1),styles[1])),))

    def test_global_style_edits_preserve_geometry_and_sparse_edits_write_one_record(self):
        node=CannyEdge();self.make(node,[dict(segments=[((.1,.2),(.5,.8),(.9,.2))])])
        result=self.r.canny_result(node);geometry=result.buffer('fit_segments');index=result.buffer('geometry_data')
        self.r.draw(self.target,(32,32),(node,))
        before=(self.r.pixel_graphs.counters.dispatches,self.r.program_build_count,self.r.upload_count,self.r.readback_count)
        for change in (dict(thick_width=8),dict(end_shape=1),dict(white_fade=.4),dict(shadow_width=7),dict(equalize=2)):
            self.r.draw(self.target,(32,32),(replace(node,**change),))
        self.assertEqual(before,(self.r.pixel_graphs.counters.dispatches,self.r.program_build_count,self.r.upload_count,self.r.readback_count))
        self.assertIs(result.buffer('fit_segments'),geometry);self.assertIs(result.buffer('geometry_data'),index)
        colored=replace(node,chain_styles=(ChainStyle((1,100,3),4,(1,0,0,.5)),))
        self.r.draw(self.target,(32,32),(colored,));writes=self.r.canny_styles.write_bytes
        self.r.draw(self.target,(32,32),(replace(colored,chain_styles=(replace(colored.chain_styles[0],color=(0,1,0,.7)),)),))
        self.assertEqual(self.r.canny_styles.write_bytes-writes,32)
        self.assertEqual(before[0],self.r.pixel_graphs.counters.dispatches)

    def test_upstream_jobs_pin_sparse_style_versions_and_bvh(self):
        base=CannyEdge(background=(0,0,0,0));self.make(base,[dict(segments=[((.1,.2),(.4,.9),(.9,.3))])])
        old=replace(base,chain_styles=(ChainStyle((1,100,3),4,(1,0,0,1)),))
        new=replace(old,chain_styles=(replace(old.chain_styles[0],color=(0,1,0,1)),))
        expected=self.output((old,),(523,311)).tobytes()
        job=self.r.neighborhood.request('frozen-style',(old,),NeighborhoodSettings((523,311)))
        frozen=job.canny_bindings[old.drawing_id].style;frozen_data=frozen.buffer.read()
        self.r.draw(self.target,(32,32),(new,))
        self.assertEqual(frozen.buffer.read(),frozen_data);self.assertIsNot(self.r.canny_styles.get(new),frozen)
        result=finish(self.r,self.target,job)
        captured=Image.frombytes('RGBA',(523,311),result.texture('input').read()).tobytes()
        # Working input is stored in GL bottom-up order; compare matched rows.
        self.assertEqual(captured,Image.frombytes('RGBA',(523,311),expected).transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes())

    def test_legacy_quadratic_taper_images_and_high_resolution_export(self):
        node=CannyEdge(thick_width=3,long_length=1)
        self.make(node,[dict(segments=[((.2,.2),(.5,.85),(.8,.2))],pixels=25)])
        folder=Path(__file__).with_name('fixtures')/'canny'
        # Reconstruct the legacy candidate index independently. It stores cells
        # whose centers lie within half a pixel diagonal, then queries using the
        # erroneous /1000 search radius rather than actual working-height width.
        a,b,c=(.2,.2),(.5,.85),(.8,.2);possible=set()
        for j in range(1025):
            t=j/1024;p=[(1-t)**2*a[k]+2*t*(1-t)*b[k]+t*t*c[k] for k in (0,1)]
            ix,iy=math.floor(p[0]*128),math.floor(p[1]*128)
            possible.update((ix+dx,iy+dy) for dx in (-1,0,1) for dy in (-1,0,1))
        cells={(x,y) for x,y in possible if closest(((x+.5)/128,(y+.5)/128),a,b,c)[1]<.5/128**2}
        def indexed(uv):
            px,py=uv[0],1-uv[1];radius=3/1000
            return any((x,y) in cells for x in range(max(0,math.floor((px-radius)*128)-1),min(128,math.ceil((px+radius)*128)+1)+1)
                       for y in range(max(0,math.floor((py-radius)*128)-1),min(128,math.ceil((py+radius)*128)+1)+1))
        for shape,name in enumerate(('Square','Straight','Curved')):
            styled=replace(node,end_shape=shape);actual=self.output((styled,),(256,256),2)
            reference=Image.open(folder/f'quadratic-{name}.png').convert('RGBA')
            output=Path('.test-output');output.mkdir(exist_ok=True);actual.save(output/f'styled-quadratic-{name}.png')
            differences=[(i,max(abs(a-b) for a,b in zip(c,d))) for i,(c,d) in enumerate(zip(actual.get_flattened_data(),reference.get_flattened_data()))]
            changed=[i for i,error in differences if error>2]
            for i in changed:
                x,y=i%256,i//256;hits=0;legacy_hits=0
                for sy in range(2):
                    for sx in range(2):
                        uv=((x+(sx+.5)/2)/256,(y+(sy+.5)/2)/256)
                        hit=self.query(styled,uv)[3]>0;hits+=hit;legacy_hits+=hit and indexed(uv)
                # Every differing subpixel is explained by the demonstrated
                # insufficient candidate search. No image-percentage allowance.
                self.assertGreater(hits,legacy_hits,(name,x,y))
                self.assertLessEqual(abs(actual.getpixel((x,y))[0]-255*(1-hits/4)),2)
                self.assertLessEqual(abs(reference.getpixel((x,y))[0]-255*(1-legacy_hits/4)),2,(name,x,y))
            print('Legacy index coverage differences',name,len(changed))
        before=self.r.pixel_graphs.counters.dispatches
        image=self.output((replace(node,medium_width=3,line_color=(.2,.6,.9,1)),),(1024,768),2)
        self.assertEqual(image.size,(1024,768));self.assertEqual(before,self.r.pixel_graphs.counters.dispatches)

    def test_crowded_overlap_does_not_truncate_candidates(self):
        count=1031
        node=CannyEdge(short_length=10,medium_width=10,end_shape=0,line_color=(1,0,0,1))
        chains=[dict(segments=[((.05,.5),None,(.95,.5))],pixels=1) for _ in range(count)]
        chains[-1]['pixels']=25
        result=self.make(node,chains)
        image=self.output((node,),(8,8))
        self.assertEqual(image.getpixel((4,4)),(255,0,0,255))
        self.assertGreater(result.statistics['geometry_nodes'],2048)

    def test_distance_includes_all_stationary_points_endpoints_and_degeneracies(self):
        source=(Path(__file__).parents[1]/'tse_gpu/shaders/canny_sample_math.glsl').read_text()
        shader=self.ctx.compute_shader('#version 430\n'+source+'''
            layout(local_size_x=64) in;
            layout(std430,binding=0) readonly buffer Input {vec4 data[];};
            layout(std430,binding=1) writeonly buffer Output {vec2 result[];};
            uniform uint count;
            void main(){uint i=gl_GlobalInvocationID.x;if(i>=count)return;CannySegment s;
                s.ends=data[3u*i];s.control=data[3u*i+1u];s.ids=uvec4(0,0,0,1);
                result[i]=cannyClosest(data[3u*i+2u].xy,s);}
        ''')
        rng=random.Random(91);cases=[]
        for a,b,c in (((.1,.2),(.5,.9),(.9,.2)),((0,0),(1,1),(0,0)),((.2,.3),(.2,.3),(.2,.3)),
                      ((0,0),(.500000001,1e-9),(1,0)),((.2,.3),(-2,3),(.2,.3)),((0,0),(0,0),(1,1))):
            cases.extend((a,b,c,(rng.uniform(-.4,1.4),rng.uniform(-.4,1.4))) for _ in range(17))
        values=[v for a,b,c,p in cases for v in (*a,*c,*b,0,0,*p,0,0)]
        src=self.ctx.buffer(struct.pack(f'{len(values)}f',*values));dst=self.ctx.buffer(reserve=8*len(cases))
        try:
            src.bind_to_storage_buffer(0);dst.bind_to_storage_buffer(1);shader['count'].value=len(cases);shader.run((len(cases)+63)//64)
            self.ctx.memory_barrier(moderngl.BUFFER_UPDATE_BARRIER_BIT);actual=struct.unpack(f'{2*len(cases)}f',dst.read())
            for i,(a,b,c,p) in enumerate(cases):
                _,error=closest(p,a,b,c);self.assertAlmostEqual(error,actual[2*i+1],delta=2e-6)
                self.assertLess(abs(math.sqrt(max(0,actual[2*i+1]))-math.sqrt(error))*8192,.01)
                self.assertTrue(0<=actual[2*i]<=1)
        finally:src.release();dst.release();shader.release()

    def test_sparse_style_budget_failure_preserves_pinned_resources(self):
        node=CannyEdge(chain_styles=(ChainStyle((1,100,3),4,(1,0,0,1)),))
        self.make(node,[dict(segments=[((.1,.2),(.5,.8),(.9,.2))])])
        style=self.r.canny_styles.get(node);before=style.buffer.read()
        bindings=self.r.capture_canny((node,));graph=self.r.canny_result(node);geometry=graph.buffer('fit_segments')
        self.r.neighborhood.memory_budget=self.r.neighborhood.counters.allocated_bytes
        changed=replace(node,chain_styles=(replace(node.chain_styles[0],color=(0,1,0,1)),))
        try:
            with self.assertRaisesRegex(ValueError,'budget'):self.r.capture_canny((changed,))
            self.assertIs(self.r.canny_styles.entries[node.drawing_id],style)
            self.assertEqual(before,style.buffer.read());self.assertIs(graph.buffer('fit_segments'),geometry)
        finally:
            for value in bindings.values():value.release()
        for changes in ({'chain_styles':(node.chain_styles[0],)*2},{'end_shape':5},{'thin_width':float('nan')}):
            with self.assertRaises(ValueError):replace(node,**changes)


if __name__=='__main__':unittest.main()
