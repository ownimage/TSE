"""GPU component banks. Python sees allocation counts, never graph payloads."""
import math,struct


class Bank:
    def __init__(self,owner,result):
        self.owner=owner;self.settings=result.settings;self.input_key=result.input_key
        self.chunks={};self.refs=1;self.statistics=dict(result.statistics)
    def retain(self):self.refs+=1;return self
    def release(self):
        self.refs-=1
        if self.refs==0:
            for value in self.chunks.values():value.release()
    @property
    def header(self):return self.chunks['header'].start


class Component:
    def __init__(self,bank,key,index,chains,segments,styles):
        self.bank,self.key,self.index=bank.retain(),key,index
        self.chains,self.segments,self.styles=chains,segments,styles
        self.conflicts=0
        self.refs=1
    @property
    def descriptor(self):return self.bank.chunks['descriptors'].start+4*self.index
    def retain(self):self.refs+=1;return self
    def release(self):
        self.refs-=1
        if self.refs==0:self.bank.release();self.styles.release()


def partition_bank(job,result):
    owner=job.owner;arena=owner.arena
    s=result.statistics;a=s['active_pixels'];c=s['chains'];nseg=s['fit_segments'];n=math.prod(result.settings.size)
    cp=1<<(max(1,c)-1).bit_length();sp=1<<(max(1,nseg)-1).bit_length()
    job.stage_name='Partitioning affected components'
    for name,bytes in (('part_ranks',4*n),('part_descriptors',16),('part_order',8*max(cp,sp)),('part_chain_order',8*cp)):
        job._buffer(name,bytes)
    for name in ('pixels','chains','fit_segments'):
        job.borrow('part_'+name,result.buffers[name])
    path='line_paths' if 'line_paths' in result.buffers else 'chains';job.borrow('part_paths',result.buffers[path])
    p=owner.programs['partition']
    def bind(order='part_order'):
        job._bind(b0='part_pixels',b1='part_paths',b2='part_fit_segments',b3='scan_values',b4='scan_prefix',b5='part_ranks',b6='part_descriptors',b7=order)
    bind();yield from job._linear(p,n,mode=0,size=result.settings.size,chains=c,segment_count=nseg,stride=0,span=0)
    yield from job._linear(p,a,mode=1)
    count,_=yield from job._scan(a)
    job.scratch['part_empty']=job.scratch.pop('part_descriptors');job._buffer('part_descriptors',64*count)
    bind();yield from job._linear(p,count,mode=2)
    yield from job._linear(p,a,mode=3);yield from job._linear(p,a,mode=4)
    def sort(capacity):
        span=2
        while span<=capacity:
            stride=span//2
            while stride:
                yield from job._linear(p,capacity,mode=6,span=span,stride=stride);stride//=2
            span*=2
    bind('part_chain_order');yield from job._linear(p,cp,mode=5);yield from sort(cp)
    yield from job._linear(p,cp,mode=7)
    bind();yield from job._linear(p,sp,mode=8);yield from sort(sp)
    yield from job._linear(p,sp,mode=9)
    bank=Bank(owner,result)
    try:
        names=('pixels','nodes','node_chains','chains','chain_pixels','fit_segments','fit_chains','line_vertices','line_segments','geometry_data')
        sizes=[result.buffer(name).size for name in names]
        sizes.extend((result.buffer(path).size,result.buffer('line_pixels' if 'line_pixels' in result.buffers else 'chain_pixels').size,
            result.buffer('line_owners').size,job.scratch['part_chain_order'].bytes,job.scratch['part_order'].bytes,
            job.scratch['part_descriptors'].bytes,96,8*a))
        # Reserve enough contiguous ranges before writing any new bank. Old
        # checkpoint payloads retire asynchronously; never overwrite a pin.
        yield from arena.ensure(job,sizes)
        copies={}
        def copy(name,buffer,size=None):
            size=buffer.size if size is None else size
            key=(buffer.glo,size)
            if key in copies:
                bank.chunks[name]=copies[key].retain();return copies[key].start
            chunk=arena.allocate(size);bank.chunks[name]=chunk
            copies[key]=chunk
            owner.ctx.copy_buffer(arena.buffer,buffer,size=size,write_offset=16*chunk.start)
            job.submitted=True;return chunk.start
        for name in names:
            copy(name,result.buffer(name))
        for dest,src in (('paths',path),('path_pixels','line_pixels' if 'line_pixels' in result.buffers else 'chain_pixels')):copy(dest,result.buffer(src))
        if 'line_owners' in result.buffers:copy('owners',result.buffer('line_owners'))
        else:
            # All new fits retain this map; fail rather than guess merged identity.
            raise RuntimeError('Drawing is missing its fitted-chain ownership map.')
        copy('chain_order',job.scratch['part_chain_order'].buffer);copy('segment_order',job.scratch['part_order'].buffer)
        copy('descriptors',job.scratch['part_descriptors'].buffer)
        header=arena.allocate(96);bank.chunks['header']=header
        rows=[bank.chunks[name].start for name in ('fit_segments','geometry_data','pixels','nodes','node_chains','chains','chain_pixels','owners',
            'paths','path_pixels','fit_chains','line_vertices','chain_order','segment_order','descriptors')]
        bind();job._sample(0,result.texture('chain_ids'))
        yield from job._linear(p,a,mode=11,pixel_chains=0)
        rows+=[copy('pixel_chains',job.scratch['scan_values'].buffer,size=8*a),a,s['nodes'],c,nseg,s['ordered_pixels'],s.get('fit_ordered_pixels',s['ordered_pixels']),count,bank.chunks['line_segments'].start]
        arena.buffer.write(struct.pack('24I',*rows),offset=16*header.start)
        # Only compact component IDs/counts/range IDs return for exact ownership
        # allocation. Bounds, pixels, paths, adjacency and fits stay on GPU.
        job._buffer('part_allocations',16*count)
        bind('part_allocations');yield from job._linear(p,count,mode=10)
        allocation=yield from job._wait(job.scratch['part_allocations'].buffer,4*count)
        return bank,[tuple(allocation[i:i+4]) for i in range(0,len(allocation),4)]
    except Exception:bank.release();raise
