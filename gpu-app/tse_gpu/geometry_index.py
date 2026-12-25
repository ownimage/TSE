"""Width-independent GPU BVH and length-distribution metadata for Canny drawings."""


def build_geometry_index(job):
    segments=job.statistics['fit_segments'];chains=job.statistics['chains']
    leaves=1<<(max(1,segments)-1).bit_length();nodes=2*leaves-1
    chain_capacity=1<<(max(1,chains)-1).bit_length()
    job.stage_name='Fitting · spatial hierarchy and length classes'
    job._buffer('geometry_data',64+32*nodes+32*chains,True)
    job._buffer('geometry_order',8*max(leaves,chain_capacity))
    p=job.owner.programs['geometry_index']
    def bind():
        job._bind(b0='fit_segments',b1='fit_chains',b2='line_paths' if 'line_paths' in job.buffers else 'chains',
            b3='geometry_data',b4='geometry_order',b5='scan_values',b6='scan_prefix')
    bind()
    common=dict(segment_count=segments,chain_count=chains,leaves=leaves,nodes=nodes,
        aspect=job.settings.size[0]/job.settings.size[1],level=0,stride=0,span=0,total_pixels=0)
    yield from job._linear(p,leaves,mode=0,**common)
    def sort(count):
        span=2
        while span<=count:
            stride=span//2
            while stride:
                yield from job._linear(p,count,mode=1,span=span,stride=stride)
                stride//=2
            span*=2
    yield from sort(leaves)
    yield from job._linear(p,leaves,mode=2)
    level=leaves//2
    while level:
        yield from job._linear(p,level,mode=3,level=level);level//=2
    yield from job._linear(p,chain_capacity,mode=4)
    yield from sort(chain_capacity)
    job._ensure_scan(chain_capacity);bind()
    yield from job._linear(p,chain_capacity,mode=5)
    total,_=yield from job._scan(chain_capacity)
    bind();yield from job._linear(p,chain_capacity,mode=6,total_pixels=total)
    yield from job._wait(job.scratch['fit_state'].buffer,1)
    job.statistics.update(geometry_nodes=nodes,geometry_bytes=job.buffers['geometry_data'].bytes)
