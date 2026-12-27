"""Bounded GPU approximation of immutable ordered graph chains.

No chain points, fitting decisions, vertices or segments cross into Python.
"""
import struct


def merge_lines(job,chains,pixels):
    """Join exactly two distinct chain incidences, resolving nodes in order.

    Count/scan/fill copies each concatenated path and its established corner
    vertices on GPU. The immutable raw graph remains available for comparisons.
    """
    path_name,point_name='chains','chain_pixels';merges=0
    job._buffer('fit_merge_owners',4*chains);job._buffer('fit_merge_state',32)
    job.scratch['fit_merge_state'].buffer.clear()
    p=job.owner.programs['fit_merge']
    def bind():
        job._bind(b0=path_name,b1='nodes',b2='node_chains',b3='fit_merge_owners',b4='fit_merge_state',b5='line_counts',b6='scan_values')
    bind();yield from job._linear(p,chains,mode=0,node_count=job.statistics['nodes'],merge_a=0,merge_b=0)
    while chains:
        bind();yield from job._linear(p,1,mode=1)
        cursor,done,selected,a,b,ra,rb,_=yield from job._wait(job.scratch['fit_merge_state'].buffer,8)
        if selected>1:raise RuntimeError('Invalid GPU fitting merge; previous geometry retained.')
        if done:break
        if not selected:continue
        job.stage_name=f'Fitting · merging degree-two chains ({merges+1:,})'
        bind();yield from job._linear(p,chains,mode=2,merge_a=a,merge_b=b)
        total,_=yield from job._scan(chains)
        f=job.owner.programs['fit_merge_fill']
        for name,size in (('merge_paths',32*chains),('merge_points',4*total),('merge_vertices',16*total),('merge_counts',4*chains)):
            job._buffer(name,size)
        job._bind(b0=path_name,b1=point_name,b2='line_vertices',b3='line_counts',b4='scan_prefix',b5='merge_paths',b6='merge_points',b7='merge_vertices')
        yield from job._linear(f,total,mode=0,chain_count=chains,merge_a=a,merge_b=b,reverse_a=bool(ra),reverse_b=bool(rb),size=job.settings.size)
        yield from job._linear(f,total,mode=1)
        job._bind(b6='merge_counts');yield from job._linear(f,chains,mode=2)
        for destination,source in (('line_paths','merge_paths'),('line_pixels','merge_points'),('line_vertices','merge_vertices'),('line_counts','merge_counts')):
            if destination in job.buffers:job.scratch[f'merge_old_{merges}_{destination}']=job.buffers.pop(destination)
            job.buffers[destination]=job.scratch.pop(source)
        path_name,point_name='line_paths','line_pixels';pixels=total;merges+=1
        bind();yield from job._linear(p,chains,mode=3,merge_a=a,merge_b=b)
    return path_name,point_name,pixels,merges


def fit_graph(job):
    chains=job.statistics['chains'];pixels=job.statistics['ordered_pixels']
    job.stage_name='Fitting · greedy lines, corners and quadratic candidates'
    job.stage_fraction=.92
    reuse_lines=job.reuse is not None and job.reuse.settings.line_tolerance==job.settings.line_tolerance
    for name,size in (('fit_tasks',80*chains),('fit_work_segments',96*pixels),('fit_state',16)):
        job._buffer(name,size)
    if reuse_lines:
        for name in ('line_vertices','line_counts','line_segments','line_paths','line_pixels','line_owners'):
            if name not in job.reuse.buffers:continue
            job.buffers[name]=job.reuse.buffers[name].retain()
    else:
        job._buffer('line_vertices',16*pixels,True);job._buffer('line_counts',4*chains,True)
    # Refits have no graph scratch. Reuse the graph scan where available.
    if 'scan_values' not in job.scratch:
        job._buffer('scan_values',8*max(1,chains));job._buffer('scan_prefix',8*max(1,chains))
    job._ensure_scan(chains)
    p=job.owner.programs['fit']
    path_name='line_paths' if 'line_paths' in job.buffers else 'chains'
    point_name='line_pixels' if 'line_pixels' in job.buffers else 'chain_pixels'
    if reuse_lines:pixels=job.reuse.statistics['fit_ordered_pixels']
    def bind_fit():
        job._bind(b0=path_name,b1=point_name,b2='fit_tasks',b3='line_vertices',b4='fit_work_segments',b5='line_counts',b6='fit_state')
    bind_fit()
    job._set(p,size=job.settings.size,tolerance=job.settings.line_tolerance,preference=job.settings.curve_preference,count=chains)
    constraints=getattr(job,'authored_constraints',None)
    job._set(p,constraints_enabled=constraints is not None,authored_constraints=2)
    if constraints:job._sample(2,constraints.texture)
    def dispatch(mode):
        job._set(p,mode=mode)
        for base in range(0,chains,32):
            job._set(p,base=base);job._dispatch(p,min(32,chains-base));job.owner.counters.fit_dispatches+=1;yield True
    rounds=0
    for stage in (('quadratics',) if reuse_lines else ('lines and corners','quadratics')):
        bind_fit();job._set(p,lines_only=stage!='quadratics')
        yield from dispatch(2 if stage=='quadratics' else 0)
        if stage=='quadratics':job.owner.counters.curve_builds+=1
        else:job.owner.counters.line_builds+=1
        while chains:
            job.scratch['fit_state'].buffer.clear()
            yield from dispatch(1);rounds+=1
            remaining,error= (yield from job._wait(job.scratch['fit_state'].buffer,2))
            if error:raise RuntimeError(f'Invalid fitting task ({error}); previous drawing retained.')
            if not remaining:break
            job.stage_name=f'Fitting · {stage} · {remaining:,} chains searching (batch {rounds:,})'
        if stage!='quadratics':
            path_name,point_name,pixels,merges=yield from merge_lines(job,chains,pixels)
            job.buffers['line_owners']=job.scratch.pop('fit_merge_owners')
            job.statistics['fit_merges']=merges
            if merges:
                bind_fit();job._set(p,lines_only=True)
                yield from dispatch(3)
                while chains:
                    job.scratch['fit_state'].buffer.clear();yield from dispatch(1)
                    remaining,error=yield from job._wait(job.scratch['fit_state'].buffer,2)
                    if error:raise RuntimeError('Merged fitting vertices were invalid.')
                    if not remaining:break
    p=job.owner.programs['fit_pack']
    job._bind(b0=path_name,b1='line_vertices',b2='fit_tasks',b3='fit_work_segments',b4='scan_values',b5='fit_work_segments',b6='fit_state',b7=point_name)
    yield from job._linear(p,chains,mode=0,size=job.settings.size,chain_count=chains)
    lines,segments=yield from job._scan(chains)
    if not reuse_lines:job._buffer('line_segments',96*lines,True)
    job._buffer('fit_segments',96*segments,True);job._buffer('fit_chains',16*chains,True)
    job.buffers['fit_chains'].buffer.clear()
    # Pack one retained record at a time in bounded tiles, not an unbounded chain loop.
    job._bind(b0=path_name,b1='line_vertices',b2='fit_tasks',b3='fit_work_segments',b4='scan_prefix',b5='line_segments',b6='fit_chains',b7=point_name)
    # Heads are small and newly owned even when the line payload is shared.
    yield from job._linear(p,pixels,mode=4 if reuse_lines else 1,size=job.settings.size)
    job._bind(b5='fit_segments')
    yield from job._linear(p,pixels,mode=2)
    job.scratch['fit_state'].buffer.clear();job._bind(b6='fit_state')
    yield from job._linear(p,pixels,mode=3)
    _,_,curves,max_error=yield from job._wait(job.scratch['fit_state'].buffer,4)
    job.statistics.update(fit_lines=lines,fit_segments=segments,fit_curves=curves,
        fit_max_error=struct.unpack('f',struct.pack('I',max_error))[0],fit_rounds=rounds,
        fit_ordered_pixels=pixels,fit_merges=job.statistics.get('fit_merges',job.reuse.statistics['fit_merges'] if reuse_lines else 0))
    job.stage_fraction=1.
