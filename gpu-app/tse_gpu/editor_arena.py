"""Bounded GPU record arena. Immutable ranges retire behind completion fences."""
import math
from .raster_canny import _Buffer


class Chunk:
    def __init__(self,arena,start,words):self.arena,self.start,self.words,self.refs=arena,start,words,1
    @property
    def bytes(self):return 16*self.words
    def retain(self):self.refs+=1;return self
    def release(self):
        self.refs-=1
        if self.refs==0:self.arena.retired.append((self.arena.owner.gl.fence(),self))


class Arena:
    def __init__(self,owner,bytes=16*1024*1024):
        self.owner=owner;owner.reserve(bytes)
        self.payload=_Buffer(owner.raster,bytes);self.buffer=self.payload.buffer
        alignment=owner.ctx.info.get('GL_SHADER_STORAGE_BUFFER_OFFSET_ALIGNMENT',256)//16
        self.alignment=math.lcm(6,max(1,alignment))
        self.free=[(self.alignment,bytes//16-self.alignment)];self.retired=[];self.used=0
    def allocate(self,bytes):
        self.collect();words=max(1,(bytes+15)//16)
        for i,(start,count) in enumerate(self.free):
            aligned=(start+self.alignment-1)//self.alignment*self.alignment;prefix=aligned-start
            if count-prefix<words:continue
            replacement=[]
            if prefix:replacement.append((start,prefix))
            if count-prefix>words:replacement.append((aligned+words,count-prefix-words))
            self.free[i:i+1]=replacement;self.used+=16*words
            return Chunk(self,aligned,words)
        raise ValueError('Editor record history budget exhausted. Trim history or cancel this edit.')
    def fits(self,sizes):
        free=list(self.free)
        for bytes in sizes:
            words=max(1,(bytes+15)//16)
            for i,(start,count) in enumerate(free):
                aligned=(start+self.alignment-1)//self.alignment*self.alignment;prefix=aligned-start
                if count-prefix<words:continue
                free[i:i+1]=([(start,prefix)] if prefix else [])+([(aligned+words,count-prefix-words)] if count-prefix>words else [])
                break
            else:return False
        return True
    def ensure(self,job,sizes):
        """Evict oldest local history, then poll its fences without blocking GL."""
        sizes=tuple(sizes);session=self.owner.session
        while True:
            self.collect()
            if self.fits(sizes):return
            if session and len(session.history)>1:
                session.drop_oldest_history()
                continue
            if self.retired:yield False;continue
            raise ValueError('This component exceeds the editor geometry budget. Undo the pixel change or cancel this draft.')
    def copy(self,source,bytes=None):
        count=source.bytes if bytes is None else bytes;new=self.allocate(count)
        self.owner.ctx.copy_buffer(self.buffer,self.buffer,size=count,read_offset=16*source.start,write_offset=16*new.start)
        return new
    def collect(self):
        for fence,chunk in tuple(self.retired):
            if self.owner.gl.ready(fence):
                self.owner.gl.delete_fence(fence);self.retired.remove((fence,chunk))
                self.free.append((chunk.start,chunk.words));self.used-=chunk.bytes
        self.free.sort();merged=[]
        for start,count in self.free:
            if merged and merged[-1][0]+merged[-1][1]==start:merged[-1]=(merged[-1][0],merged[-1][1]+count)
            else:merged.append((start,count))
        self.free=merged
    def release(self):
        for fence,_ in self.retired:self.owner.gl.delete_fence(fence)
        self.retired.clear();self.payload.release()
