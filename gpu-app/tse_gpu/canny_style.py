"""Small, sparse per-chain style records, pinned with upstream generation jobs."""
import struct
from .raster_canny import _Buffer


class StyleVersion:
    def __init__(self,owner,key,capacity):
        self.owner,self.key,self.refs=owner,key,1
        self.payload=_Buffer(owner.renderer.neighborhood,max(32,capacity*32))
    def retain(self):self.refs+=1;return self
    def release(self):
        self.refs-=1
        if self.refs==0:self.owner.retired.append((self.owner.gl.fence(),self))
    @property
    def buffer(self):return self.payload.buffer


class DrawingBinding:
    def __init__(self,graph,style):self.graph,self.style=graph,style
    def __getattr__(self,name):return getattr(self.graph,name)
    def release(self):self.graph.release();self.style.release()


class CannyStyles:
    def __init__(self,renderer):
        self.renderer=renderer;self.gl=renderer.neighborhood.gl
        self.entries={};self.retired=[];self.write_bytes=0;self.copy_bytes=0

    @staticmethod
    def record(style):
        color=style.color if style.color is not None else (0.,0.,0.,-1.)
        return struct.pack('4I4f',*style.key,style.thickness,*color)

    def collect(self):
        for fence,version in tuple(self.retired):
            if self.gl.ready(fence):
                self.gl.delete_fence(fence);version.payload.release();self.retired.remove((fence,version))

    def get(self,node):
        self.collect();key=node.chain_styles;old=self.entries.get(node.drawing_id)
        if old and old.key==key:return old
        capacity=1<<(max(1,len(key))-1).bit_length();size=capacity*32
        if old and old.refs==1 and old.payload.bytes>=size:
            current=old
        else:
            self.renderer.pixel_graphs.reserve(size)
            current=StyleVersion(self,key,capacity)
            if old:
                copied=min(old.payload.bytes,current.payload.bytes)
                self.renderer.ctx.copy_buffer(current.buffer,old.buffer,size=copied);self.copy_bytes+=copied
        previous=old.key if old else ()
        try:
            for i,style in enumerate(key):
                if i>=len(previous) or previous[i]!=style:
                    data=self.record(style);current.buffer.write(data,offset=32*i);self.write_bytes+=len(data)
        except Exception:
            if current is not old:current.release()
            raise
        current.key=key;self.entries[node.drawing_id]=current
        if old and current is not old:old.release()
        return current

    def release_node(self,drawing_id):
        old=self.entries.pop(drawing_id,None)
        if old:old.release()

    def release(self):
        for value in self.entries.values():value.release()
        self.entries.clear()
        for fence,value in self.retired:self.gl.delete_fence(fence);value.payload.release()
        self.retired.clear()
