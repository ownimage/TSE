"""Immutable component/checkpoint ownership for a drawing editor session."""
import math,struct
from uuid import uuid4
from .editor_directory import ComponentDirectory


class Version:
    def __init__(self,owner,components):
        self.owner=owner
        self.components=components.retain() if isinstance(components,ComponentDirectory) else ComponentDirectory.from_mapping(components)
        owner.revision+=1;self.revision=owner.revision;self.refs=1
        self.chunks={};self.chains=sum(c.chains for c in components.values());self.segments=sum(c.segments for c in components.values())
    def retain(self):self.refs+=1;return self
    def release(self):
        self.refs-=1
        if self.refs==0:
            self.components.release()
            for c in self.chunks.values():c.release()
    @property
    def root(self):return self.chunks['root'].start


def build_version(job,components,previous=None):
    owner=job.owner;arena=owner.arena;version=Version(owner,components)
    count=len(components);leaves=1<<(max(1,count)-1).bit_length();nodes=2*leaves-1
    job.stage_name='Updating component index'
    try:
        same=previous is not None and list(sorted(components))==list(sorted(previous.components)) and all(
            c.descriptor==previous.components[k].descriptor for k,c in components.items())
        if same:
            yield from arena.ensure(job,(previous.chunks['root'].bytes,previous.chunks['table'].bytes))
            version.chunks['root']=arena.copy(previous.chunks['root'])
            version.chunks['table']=arena.copy(previous.chunks['table'])
            for name in ('top','chains'):version.chunks[name]=previous.chunks[name].retain()
            for i,(key,c) in enumerate(sorted(components.items())):
                if c.styles is not previous.components[key].styles:
                    arena.buffer.write(struct.pack('I',c.styles.start),offset=16*(version.chunks['table'].start+i)+4)
            arena.buffer.write(struct.pack('I',version.chunks['table'].start),offset=16*(version.root+1))
            job.submitted=True;yield from job._wait(job.workspace.buffer('state'),1)
            version.active_pixels,version.nodes=previous.active_pixels,previous.nodes
            return version
        allocations=(('root',96),('table',16*count),('top',32*nodes),('chains',16*version.chains))
        yield from arena.ensure(job,(bytes for _,bytes in allocations))
        for name,bytes in allocations:
            version.chunks[name]=arena.allocate(max(16,bytes))
        rows=[];offset=0
        for key,c in sorted(components.items()):
            rows.extend((c.descriptor,c.styles.start,c.chains,offset));offset+=c.chains
        if rows:arena.buffer.write(struct.pack(f'{len(rows)}I',*rows),offset=16*version.chunks['table'].start)
        arena.buffer.write(struct.pack('24I',0x54534536,count,nodes,leaves-1,version.chunks['table'].start,
            version.chunks['top'].start,version.chunks['chains'].start,version.chains,*[0xffffffff]*12,*[0]*4),offset=16*version.root)
        capacity=1<<(max(1,version.chains)-1).bit_length()
        job._buffer('top_order',8*max(leaves,capacity))
        p=owner.programs['records'];job.bindings.update({0:arena.buffer,1:job.scratch['top_order'].buffer})
        job._set(p,table=version.chunks['table'].start,root=version.root,nodes=nodes,leaves=leaves,
            top=version.chunks['top'].start,chain_table=version.chunks['chains'].start,total_chains=version.chains)
        yield from job._linear(p,leaves,mode=2)
        yield from job._linear(p,count,mode=1)
        span=2
        while span<=leaves:
            stride=span//2
            while stride:
                yield from job._linear(p,leaves,mode=3,span=span,stride=stride);stride//=2
            span*=2
        yield from job._linear(p,leaves,mode=4)
        level=leaves//2
        while level:
            yield from job._linear(p,level,mode=5,span=level);level//=2
        yield from job._linear(p,version.chains,mode=7)
        yield from job._linear(p,capacity,mode=8)
        span=2
        while span<=capacity:
            stride=span//2
            while stride:
                yield from job._linear(p,capacity,mode=3,span=span,stride=stride);stride//=2
            span*=2
        job.bindings.update({3:job.scratch['scan_values'].buffer,4:job.scratch['scan_prefix'].buffer})
        yield from job._linear(p,capacity,mode=9)
        # The common scan reads binding zero; restore the heap/order afterwards.
        total,_=yield from job._scan(capacity)
        job.bindings.update({0:arena.buffer,1:job.scratch['top_order'].buffer,3:job.scratch['scan_values'].buffer,4:job.scratch['scan_prefix'].buffer})
        yield from job._linear(p,capacity,mode=10,total_pixels=total)
        yield from job._wait(job.workspace.buffer('state'),1)
        version.active_pixels,version.nodes=yield from job._wait(arena.buffer,2,16*(version.root+5))
        return version
    except Exception:version.release();raise


class EditorAsset:
    """A committed drawing with component banks plus exact materialized maps."""
    def __init__(self,owner,base,version,planes):
        self.owner=owner;self.base=base.base.clone() if isinstance(base,EditorAsset) else base.clone()
        self.editor_version=version.retain();self.revision=('authored',version.revision)
        self.planes={k:v.retain() for k,v in planes.items()}
        self.settings=base.settings;self.input_key=base.input_key;self.valid=True
        self.key=(('authored-drawing',version.revision),)
        self.statistics=dict(base.statistics,chains=version.chains,fit_segments=version.segments,active_pixels=version.active_pixels,nodes=version.nodes)
        self.revisions=dict(base.revisions,authored=version.revision)
        self.content_id=uuid4().hex
        self.provenance=getattr(base,'provenance',None)
        self.acknowledged_provenance=getattr(base,'acknowledged_provenance',None)
    def clone(self):
        if not self.valid:raise ValueError('Drawing was released.')
        copy=EditorAsset(self.owner,self,self.editor_version,self.planes);copy.settings=self.settings
        copy.content_id=self.content_id
        copy.provenance=self.provenance
        copy.acknowledged_provenance=self.acknowledged_provenance
        return copy
    def texture(self,name):return self.planes[name].texture if name in self.planes else self.base.texture(name)
    def buffer(self,name):
        if name in ('fit_segments','geometry_data'):return self.editor_version.owner.arena.buffer
        return self.base.buffer(name)
    @property
    def editor_root(self):return self.editor_version.root
    def chain_info(self,index):
        arena=self.editor_version.owner.arena
        desc,chain,offset,_=struct.unpack('4I',arena.buffer.read(size=16,offset=16*(self.editor_version.chunks['chains'].start+index)))
        key,=struct.unpack('I',arena.buffer.read(size=4,offset=16*desc));comp=self.editor_version.components[key]
        row=struct.unpack('4I4f',arena.buffer.read(size=32,offset=16*(comp.styles.start+offset)))
        return tuple(row[:3]),int(row[3]&255),tuple(row[4:]) if row[7]>=0 else None
    def release(self):
        if not self.valid:return
        self.valid=False;self.editor_version.release();self.base.release()
        for p in self.planes.values():p.release()
        self.owner.checkpoints[:]=[p for p in self.owner.checkpoints if p is not self]


class PreviewBinding:
    def __init__(self,session):self.session=session
    @property
    def valid(self):return self.session.version is not None
    @property
    def editor_root(self):return self.session.version.root
    def texture(self,name):return self.session.workspace.texture('map')
    def buffer(self,name):return self.session.owner.arena.buffer
