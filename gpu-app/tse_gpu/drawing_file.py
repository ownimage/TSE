"""Versioned standalone drawings. Bulk transfers happen only on explicit file I/O.

ZIP members contain little-endian opaque GPU records, with bounded lengths and
SHA-256 checksums. No detector intermediates, GL names, undo history or programs
are saved. Arena addresses are file-relative record references, relocated on GPU
when restored into the current context's allocator.
"""
from dataclasses import asdict, fields
from pathlib import Path
from types import MappingProxyType
from uuid import uuid4
import hashlib
import json
import math
import os
import struct
import sys
import tempfile
import time
import zipfile

from .transforms import CannyEdge, ChainStyle
from .pixel_graph import GraphSettings, GraphResult
from .neighborhood import _Plane
from .raster_canny import _Buffer

FORMAT = 'tse-canny-drawing'
VERSION = 1
ALGORITHM = 'tse-canny-gpu-graph-fit-1'
MAX_PAYLOAD = 256 * 1024 * 1024
MAX_MANIFEST = 4 * 1024 * 1024
PLANES = ('cleaned', 'graph', 'components', 'chain_ids')
BUFFERS = ('pixels', 'nodes', 'node_chains', 'chains', 'chain_pixels',
    'line_paths', 'line_pixels', 'line_owners', 'line_vertices', 'line_counts',
    'line_segments', 'fit_chains', 'fit_segments')
METRIC = {'image_origin':'top-left', 'record_origin':'bottom-left',
    'geometry':'height-normalized', 'pixel_centers':True, 'byte_order':'little'}


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _settings(data):
    if not isinstance(data, dict) or set(data) != {f.name for f in fields(GraphSettings)}:
        raise ValueError('Invalid drawing generation settings.')
    return GraphSettings(**data)


def _node(data, drawing_id):
    if not isinstance(data, dict) or set(data) != {f.name for f in fields(CannyEdge)} - {'drawing_id'}:
        raise ValueError('Invalid drawing style settings.')
    values = dict(data, drawing_id=drawing_id, generation=_settings(data['generation']))
    values['chain_styles'] = tuple(ChainStyle(**s) for s in data['chain_styles'])
    return CannyEdge(**values)


def save_drawing(path, node, result):
    """Read accepted authored payloads once, then atomically replace the file."""
    if sys.byteorder != 'little':
        raise ValueError('Drawing files currently require a little-endian host.')
    if not result or not result.valid:
        raise ValueError('Apply a drawing before saving it.')
    renderer = result.owner.renderer
    renderer.ctx.memory_barrier()
    blobs = {}
    def blob(data):
        name = f'payload/{len(blobs)}.bin'
        blobs[name] = data
        return {'file':name, 'bytes':len(data), 'sha256':_digest(data)}
    def graph(value):
        return {'settings':asdict(value.settings), 'statistics':dict(value.statistics),
            'content_id':value.content_id, 'provenance':getattr(value,'provenance',None),
            'planes':{k:blob(value.texture(k).read(alignment=1)) for k in PLANES},
            'buffers':{k:blob(value.buffer(k).read()) for k in BUFFERS if k in value.buffers}}
    authored = hasattr(result, 'editor_version')
    manifest = {'format':FORMAT, 'version':VERSION, 'algorithm':ALGORITHM, 'coordinates':METRIC,
        'node':{k:v for k,v in asdict(node).items() if k != 'drawing_id'},
        'graph':graph(result.base if authored else result),
        'provenance':getattr(result,'provenance',None),
        'acknowledged_provenance':getattr(result,'acknowledged_provenance',None),
        'content_id':result.content_id, 'authored':None}
    if authored:
        version = result.editor_version
        arena = version.owner.arena
        chunks = []; known = {}
        def chunk(value, derived=False):
            if id(value) not in known:
                known[id(value)] = len(chunks)
                chunks.append(dict(start=value.start, bytes=value.bytes, derived=derived,
                    payload=None if derived else blob(arena.buffer.read(size=value.bytes, offset=16*value.start))))
            return known[id(value)]
        banks = []; bank_ids = {}
        components = []
        for key, comp in sorted(version.components.items()):
            bank = comp.bank
            if id(bank) not in bank_ids:
                bank_ids[id(bank)] = len(banks)
                banks.append({'chunks':{k:chunk(v,k=='geometry_data') for k,v in bank.chunks.items()},
                    'statistics':bank.statistics, 'settings':asdict(bank.settings)})
            components.append(dict(key=key, bank=bank_ids[id(bank)], index=comp.index,
                chains=comp.chains, segments=comp.segments, styles=chunk(comp.styles)))
        manifest['authored'] = {'chunks':chunks, 'banks':banks, 'components':components,
            'active_pixels':version.active_pixels, 'nodes':version.nodes,
            'settings':asdict(result.settings), 'statistics':dict(result.statistics),
            'planes':{k:blob(p.texture.read(alignment=1)) for k,p in result.planes.items()}}
    if sum(len(b) for b in blobs.values()) > MAX_PAYLOAD:
        raise ValueError('Drawing file exceeds the 256 MiB payload limit.')
    encoded=json.dumps(manifest,allow_nan=False,separators=(',',':'))
    if len(encoded.encode('utf-8'))>MAX_MANIFEST:raise ValueError('Drawing metadata exceeds the 4 MiB file limit.')
    target = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=target.name+'.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd,'w+b') as stream:
            with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
                archive.writestr('drawing.json',encoded)
                for name,data in blobs.items():archive.writestr(name,data)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary,target)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)
    renderer.drawing_io['read_bytes'] += sum(map(len,blobs.values()))
    renderer.drawing_io['saves'] += 1


def read_drawing(path, drawing_id=None):
    """Validate the complete file before touching live GPU state."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries)>65536 or len({e.filename for e in entries})!=len(entries):
                raise ValueError('Invalid or duplicate drawing members.')
            if sum(e.file_size for e in entries)>MAX_PAYLOAD+MAX_MANIFEST:
                raise ValueError('Drawing file exceeds the payload limit.')
            if archive.getinfo('drawing.json').file_size>MAX_MANIFEST:
                raise ValueError('Drawing manifest is too large.')
            m = json.loads(archive.read('drawing.json'),parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Non-finite drawing value.')))
            if m['format']!=FORMAT or type(m['version']) is not int or m['version']!=VERSION:
                raise ValueError('Unsupported Canny Drawing format/version.')
            if m['algorithm']!=ALGORITHM or m['coordinates']!=METRIC:
                raise ValueError('Unsupported drawing algorithm or coordinate metric.')
            node = _node(m['node'],drawing_id or uuid4().hex)
            payloads = {}
            def visit(value):
                if isinstance(value,dict):
                    if set(value)=={'file','bytes','sha256'}:
                        name=value['file']; count=value['bytes']
                        if not isinstance(name,str) or not name.startswith('payload/') or type(count) is not int or not 0<count<=MAX_PAYLOAD:
                            raise ValueError('Invalid drawing payload descriptor.')
                        if name in payloads or archive.getinfo(name).file_size!=count:
                            raise ValueError('Invalid drawing payload size/reference.')
                        data=archive.read(name)
                        if _digest(data)!=value['sha256']:raise ValueError('Drawing payload checksum failed.')
                        payloads[name]=data
                    else:
                        for v in value.values():visit(v)
                elif isinstance(value,list):
                    for v in value:visit(v)
            visit(m)
            if set(archive.namelist()) != {'drawing.json',*payloads}:
                raise ValueError('Unexpected drawing members.')
            _validate(m,payloads)
            return node,m,payloads
    except (KeyError,TypeError,OverflowError,zipfile.BadZipFile,UnicodeError,json.JSONDecodeError) as exc:
        raise ValueError('Invalid or incomplete Canny Drawing file.') from exc


def _validate(m,payloads):
    def length(ref):return len(payloads[ref['file']])
    def planes(rows,size,expected):
        if set(rows)!=set(expected):raise ValueError('Drawing is missing required authored planes.')
        for name,ref in rows.items():
            if length(ref)!=math.prod(size)*4*(2 if name=='editor_labels' else 1):
                raise ValueError('Drawing plane size does not match its working dimensions.')
    for value in (m['content_id'],m['graph']['content_id']):
        if not isinstance(value,str) or len(value)!=32 or any(c not in '0123456789abcdef' for c in value):
            raise ValueError('Invalid drawing content identity.')
    g=m['graph']; settings=_settings(g['settings']); n=math.prod(settings.size)
    if n>MAX_PAYLOAD//16:raise ValueError('Drawing working dimensions exceed the payload limit.')
    s=g['statistics']
    for key in ('active_pixels','nodes','chains','ordered_pixels','seeds','fit_lines','fit_segments','fit_ordered_pixels'):
        if type(s[key]) is not int or not 0<=s[key]<=16*n:raise ValueError('Invalid drawing graph counts.')
    planes(g['planes'],settings.size,PLANES)
    required=set(BUFFERS)-{'line_paths','line_pixels'}
    if not required<=g['buffers'].keys() or set(g['buffers'])-set(BUFFERS):raise ValueError('Drawing graph records are incomplete.')
    sizes={'pixels':16*s['active_pixels'],'nodes':16*s['nodes'],'node_chains':8*s['seeds'],
        'chains':32*s['chains'],'chain_pixels':4*s['ordered_pixels'],'line_owners':4*s['chains'],
        'line_counts':4*s['chains'],'line_vertices':16*s['fit_ordered_pixels'],
        'line_paths':32*s['chains'],'line_pixels':4*s['fit_ordered_pixels'],
        'line_segments':96*s['fit_lines'],'fit_chains':16*s['chains'],'fit_segments':96*s['fit_segments'],
        }
    for name,ref in g['buffers'].items():
        if length(ref)!=max(16,sizes[name]):raise ValueError('Drawing graph record size does not match its counts.')
    a=m['authored']
    if a is None:return
    if _settings(a['settings']).size!=settings.size:raise ValueError('Authored drawing dimensions differ.')
    planes(a['planes'],settings.size,('cleaned','graph','editor_labels','editor_constraints'))
    ranges=[]
    for c in a['chunks']:
        start=c['start']; size=c['bytes']
        if type(size) is not int or type(c['derived']) is not bool or (c['payload'] is None)!=c['derived']:
            raise ValueError('Invalid derived drawing record.')
        if not c['derived'] and size!=length(c['payload']):raise ValueError('Invalid record payload size.')
        if type(start) is not int or start<1 or size<16 or size%16 or start*16+size>16*1024*1024:
            raise ValueError('Invalid drawing record range.')
        ranges.append((start,start+size//16))
    ordered=sorted(ranges)
    if any(x[1]>y[0] for x,y in zip(ordered,ordered[1:])):raise ValueError('Overlapping drawing records.')
    def refs(rows,required):
        if set(rows)!=set(required):raise ValueError('Incomplete drawing record directory.')
        if any(type(i) is not int or not 0<=i<len(ranges) for i in rows.values()):raise ValueError('Invalid drawing record reference.')
    bank_names=('pixels','nodes','node_chains','chains','chain_pixels','fit_segments','fit_chains','line_vertices',
        'line_segments','geometry_data','paths','path_pixels','owners','chain_order','segment_order','descriptors','header','pixel_chains')
    for b in a['banks']:
        refs(b['chunks'],bank_names)
        if _settings(b['settings']).size!=settings.size:raise ValueError('Drawing bank dimensions differ.')
        for name,i in b['chunks'].items():
            if a['chunks'][i]['derived']!=(name=='geometry_data'):
                raise ValueError('Only disposable spatial indices may be omitted.')
        header=payloads[a['chunks'][b['chunks']['header']]['payload']['file']]
        if len(header)!=96:raise ValueError('Invalid drawing bank header.')
        expected=[a['chunks'][b['chunks'][name]]['start'] for name in (
            'fit_segments','geometry_data','pixels','nodes','node_chains','chains','chain_pixels','owners',
            'paths','path_pixels','fit_chains','line_vertices','chain_order','segment_order','descriptors','pixel_chains')]
        words=struct.unpack('<24I',header)
        if list(words[:16])!=expected or words[23]!=a['chunks'][b['chunks']['line_segments']]['start']:
            raise ValueError('Drawing bank references do not match its directory.')
        if b['statistics']['chains']!=words[18] or b['statistics']['fit_segments']!=words[19]:
            raise ValueError('Drawing bank counts do not match its header.')
    keys=set()
    for c in a['components']:
        if any(type(c[k]) is not int or c[k]<0 for k in ('key','bank','index','chains','segments','styles')):
            raise ValueError('Invalid drawing component.')
        if c['key'] in keys or c['bank']>=len(a['banks']) or c['styles']>=len(ranges):raise ValueError('Invalid component identity/reference.')
        keys.add(c['key'])
        b=a['banks'][c['bank']]['chunks']
        if a['chunks'][c['styles']]['derived']:raise ValueError('Drawing styles are missing.')
        if 64*(c['index']+1)>a['chunks'][b['descriptors']]['bytes'] or max(16,32*c['chains'])>a['chunks'][c['styles']]['bytes']:
            raise ValueError('Invalid component record bounds.')
        descriptor=struct.unpack_from('<8I',payloads[a['chunks'][b['descriptors']]['payload']['file']],64*c['index'])
        if (descriptor[0],descriptor[2],descriptor[4],descriptor[5])!=(c['key'],c['chains'],c['segments'],a['chunks'][b['header']]['start']):
            raise ValueError('Drawing component identities do not match the record directory.')


def upload_drawing(renderer, package):
    """Create an isolated version; the caller publishes it only after success."""
    node,m,data=package
    if sys.byteorder!='little':raise ValueError('Drawing files require a little-endian host.')
    owner=renderer.pixel_graphs; raster=renderer.neighborhood
    settings=_settings(m['graph']['settings'])
    if max(settings.size)>renderer.ctx.info['GL_MAX_TEXTURE_SIZE']:raise ValueError('Drawing exceeds this GPU texture limit.')
    total=sum(map(len,data.values()))
    # Arena chunks share a fixed allocation; count it once, not as extra payload.
    a=m['authored']; chunk_bytes=sum(c['bytes'] for c in a['chunks'] if not c['derived']) if a else 0
    reserve=total-chunk_bytes+(16*1024*1024 if a and renderer._editors is None else 0)
    if raster.counters.allocated_bytes+reserve>raster.memory_budget:
        raise ValueError('Loading this drawing exceeds the 256 MiB GPU budget. Release drawings/history or use a smaller drawing.')
    result=None
    def plane(ref,components=1):
        value=_Plane(raster,settings.size,components,'u4')
        try:value.texture.write(data[ref['file']],alignment=1)
        except Exception:value.release();raise
        return value
    try:
        g=m['graph'];result=object.__new__(GraphResult)
        result.owner=owner;result.settings=settings;result.valid=True
        result.planes={};result.buffers={}
        result.input_key=(('file',uuid4().hex),settings.size,settings.samples,())
        result.key=('loaded-drawing',uuid4().hex);result.revisions={'raster':0,'graph':0}
        result.stage_keys={};result.statistics=MappingProxyType(g['statistics'])
        result.revision=('file',uuid4().hex);result.content_id=g['content_id'];result.provenance=g['provenance']
        for k,ref in g['planes'].items():result.planes[k]=plane(ref)
        for k,ref in g['buffers'].items():
            owner.reserve(ref['bytes']);value=_Buffer(raster,ref['bytes'])
            try:value.buffer.write(data[ref['file']])
            except Exception:value.release();raise
            result.buffers[k]=value
        _restore_index(renderer,result)
        if a:
            result=_upload_authored(renderer,result,a,data)
        result.content_id=m['content_id'];result.provenance=m['provenance']
        result.acknowledged_provenance=m['acknowledged_provenance']
        renderer.drawing_io['write_bytes']+=total;renderer.drawing_io['loads']+=1
        return node,result
    except Exception:
        if result:result.release()
        raise


def _upload_authored(renderer,base,a,data):
    from .editor_records import Bank,Component
    from .editor_versions import EditorAsset,build_version
    editor=renderer.editors;arena=editor.arena
    if editor.session or editor.current:raise ValueError('Close the drawing editor before loading.')
    sizes=[c['bytes'] for c in a['chunks']]
    arena.collect()
    if not arena.fits(sizes):raise ValueError('Drawing does not fit alongside retained editor history in the 16 MiB geometry arena.')
    chunks=[];banks=[];components={};planes={};version=None;program=None;mapping=None
    try:
        for row in a['chunks']:
            chunk=arena.allocate(row['bytes']);chunks.append(chunk)
            if not row['derived']:arena.buffer.write(data[row['payload']['file']],offset=16*chunk.start)
        # Relocate pointer fields only. Native pixel/geometry records stay opaque.
        rows=[v for old,new in sorted(zip(a['chunks'],chunks),key=lambda pair:pair[0]['start'])
            for v in (old['start'],new.start,new.words,0)]
        renderer.pixel_graphs.reserve(max(16,16*len(chunks)))
        mapping=_Buffer(renderer.neighborhood,max(16,16*len(chunks)))
        if rows:mapping.buffer.write(struct.pack(f'<{len(rows)}I',*rows))
        program=renderer.ctx.compute_shader((Path(__file__).with_name('shaders')/'canny_drawing_relocate.glsl').read_text())
        arena.buffer.bind_to_storage_buffer(0);mapping.buffer.bind_to_storage_buffer(1)
        program['ranges'].value=len(chunks)
        def dispatch(mode,chunk,count):
            arena.buffer.bind_to_storage_buffer(0);mapping.buffer.bind_to_storage_buffer(1)
            program['mode'].value=mode;program['address'].value=chunk.start;program['count'].value=count
            for first in range(0,count,65536):
                program['first'].value=first;program.run(group_x=(min(65536,count-first)+255)//256)
            renderer.ctx.memory_barrier()
        for row in a['banks']:
            bank=Bank(editor,base);banks.append(bank);bank.settings=_settings(row['settings']);bank.statistics=row['statistics']
            bank.chunks={k:chunks[i].retain() for k,i in row['chunks'].items()}
            header=bank.chunks['header']
            dispatch(0,header,1)
            dispatch(1,bank.chunks['descriptors'],bank.chunks['descriptors'].bytes//64)
            _restore_bank_index(renderer,bank)
        for row in a['components']:
            comp=Component(banks[row['bank']],row['key'],row['index'],row['chains'],row['segments'],chunks[row['styles']].retain())
            components[row['key']]=comp
        with _LoadJob(editor,base.settings) as job:
            version=_complete(build_version(job,components))
        if version.active_pixels!=a['active_pixels'] or version.nodes!=a['nodes']:
            raise ValueError('Restored drawing component counts differ from the manifest.')
        for k,ref in a['planes'].items():
            value=_Plane(renderer.neighborhood,base.settings.size,2 if k=='editor_labels' else 1,'u4');planes[k]=value
            value.texture.write(data[ref['file']],alignment=1)
        asset=EditorAsset(renderer.pixel_graphs,base,version,planes)
        asset.settings=_settings(a['settings']);asset.statistics=a['statistics']
        base.release()
        return asset
    finally:
        if program:program.release()
        if mapping:mapping.release()
        if version:version.release()
        for p in planes.values():p.release()
        for c in components.values():c.release()
        for b in banks:b.release()
        for c in chunks:c.release()


def _complete(iterator):
    """Explicit file loading may wait; interactive preview never uses this path."""
    deadline=time.monotonic()+30
    try:
        while True:
            try:
                if not next(iterator):time.sleep(.0001)
            except StopIteration as done:return done.value
            if time.monotonic()>deadline:raise ValueError('Drawing index restoration timed out; previous drawing retained.')
    finally:iterator.close()


class _LoadJob:
    """Use the production bounded index passes, with short-lived scratch only."""
    def __init__(self,owner,settings):
        from .editor_gpu import EditorJob
        self.owner=owner;self.settings=settings;self.pooled={}
        self.job=EditorJob(owner,self)
        try:
            self.pool('state',16)
            self.job._buffer('scan_values',16);self.job._buffer('scan_prefix',16)
        except Exception:
            self.__exit__();raise
    def pool(self,name,size):
        if name not in self.pooled:
            self.owner.reserve(max(16,size));self.pooled[name]=_Buffer(self.owner.raster,max(16,size))
        return self.pooled[name]
    def buffer(self,name):return self.pooled[name].buffer
    def __enter__(self):return self.job
    def __exit__(self,*args):
        self.job._dispose()
        for p in self.pooled.values():p.release()


def _restore_index(renderer,result):
    from .geometry_index import build_geometry_index
    with _LoadJob(renderer.pixel_graphs,result.settings) as job:
        job.statistics=dict(result.statistics)
        for name in ('fit_segments','fit_chains','chains','line_paths'):
            if name in result.buffers:job.buffers[name]=result.buffers[name].retain()
        job._ensure_scan(1<<(max(1,result.statistics['chains'])-1).bit_length())
        job._buffer('fit_state',16)
        _complete(build_geometry_index(job))
        result.buffers['geometry_data']=job.buffers.pop('geometry_data')


def _restore_bank_index(renderer,bank):
    """Bind retained bank ranges; rebuild the disposable BVH without CPU tracing."""
    from .geometry_index import build_geometry_index
    class Range:
        def __init__(self,chunk):self.chunk=chunk;self.refs=1;self.buffer=self
        def retain(self):self.refs+=1;return self
        def release(self):self.refs-=1
        def bind_to_storage_buffer(self,binding):
            c=self.chunk;c.arena.buffer.bind_to_storage_buffer(binding,16*c.start,c.bytes)
    with _LoadJob(renderer.pixel_graphs,bank.settings) as job:
        job.statistics=dict(bank.statistics)
        for name,src in (('fit_segments','fit_segments'),('fit_chains','fit_chains'),('line_paths','paths')):
            job.buffers[name]=Range(bank.chunks[src])
        job._ensure_scan(1<<(max(1,bank.statistics['chains'])-1).bit_length())
        job._buffer('fit_state',16)
        _complete(build_geometry_index(job))
        dest=bank.chunks['geometry_data'];source=job.buffers['geometry_data']
        if source.bytes>dest.bytes:raise ValueError('Invalid bank spatial index dimensions.')
        renderer.ctx.copy_buffer(dest.arena.buffer,source.buffer,size=source.bytes,write_offset=16*dest.start)
        renderer.ctx.memory_barrier()
