"""Context-owned Canny input/luminance/convolution stages, independent of Qt.

No image pixels are processed in Python. Jobs submit bounded GPU tiles and only
publish after a zero-timeout completion check. This is step 1, not an edge detector.
"""
from dataclasses import dataclass
from pathlib import Path
import math
import struct
import moderngl

from .gl_compute import ComputeUnavailable
from .shader_nodes import uniforms


def f32(value):
    return struct.unpack('f', struct.pack('f', value))[0]


def gaussian_weights(radius, width):
    """At most 15 scalar coefficients, following Java float arithmetic."""
    radius = f32(radius)
    denominator = f32(f32(f32(2 * f32(math.pi)) * radius) * radius)
    sigma2 = f32(f32(2 * radius) * radius)

    def gaussian(x):
        return f32(math.exp(f32(-f32(x * x) / sigma2)))

    weights = []
    for i in range(width):
        g1 = gaussian(float(i))
        if g1 <= f32(.005) and i >= 2:
            break
        g2, g3 = gaussian(i - .5), gaussian(i + .5)
        weights.append(f32(f32(f32(f32(g1 + g2) + g3) / 3) / denominator))
    return tuple(weights)


@dataclass(frozen=True)
class NeighborhoodSettings:
    size: tuple
    samples: int = 1
    radius: float = 5.61
    kernel_width: int = 13

    def __post_init__(self):
        if len(self.size) != 2 or any(type(v) is not int or v < 1 for v in self.size):
            raise ValueError('Working dimensions must be two positive integers.')
        object.__setattr__(self, 'size', tuple(self.size))
        if type(self.samples) is not int or not 1 <= self.samples <= 8:
            raise ValueError('Working samples must be between 1 and 8 per axis.')
        if not math.isfinite(self.radius) or not .1001 <= self.radius <= 10:
            raise ValueError('Gaussian radius must be between .1001 and 10.')
        if type(self.kernel_width) is not int or not 2 <= self.kernel_width <= 15:
            raise ValueError('Gaussian kernel width must be between 2 and 15.')


@dataclass
class StageCounters:
    input_runs: int = 0
    luminance_runs: int = 0
    convolution_runs: int = 0
    dispatches: int = 0
    cache_hits: int = 0
    cancellations: int = 0
    allocations: int = 0
    allocated_bytes: int = 0
    peak_bytes: int = 0
    kernel_upload_bytes: int = 0
    shader_builds: int = 0


class _Plane:
    def __init__(self, owner, size, components, dtype):
        self.owner, self.refs = owner, 1
        self.bytes = math.prod(size) * components * (4 if dtype == 'f4' else 1)
        self.texture = owner.ctx.texture(size, components, dtype=dtype)
        owner._account(self.bytes)

    def retain(self):
        self.refs += 1
        return self

    def release(self):
        self.refs -= 1
        if self.refs == 0:
            self.texture.release()
            self.owner.counters.allocated_bytes -= self.bytes


@dataclass
class NeighborhoodResult:
    settings: NeighborhoodSettings
    input_key: tuple
    key: tuple
    planes: dict
    revisions: dict
    valid: bool = True

    def texture(self, stage):
        if not self.valid:
            raise RuntimeError('Neighborhood result was released or invalidated.')
        return self.planes[stage].texture

    def release(self):
        if self.valid:
            self.valid = False
            for plane in self.planes.values():
                plane.release()


@dataclass
class _Entry:
    pending: object = None
    result: object = None
    completed: object = None


class NeighborhoodJob:
    def __init__(self, owner, node_id, generation, prefix, settings, input_key, key, reuse):
        self.owner, self.node_id, self.generation = owner, node_id, generation
        self.prefix, self.settings, self.input_key, self.key = prefix, settings, input_key, key
        self.status, self.error, self.result = 'pending', '', None
        self.planes, self.revisions, self.done = {}, {}, set()
        self.stage, self.tile_index, self.fence = 0, 0, None
        self.input_fbo, self.kernel, self.kernel_bytes = None, None, 0
        self.submitted = False
        self.weights = gaussian_weights(settings.radius, settings.kernel_width)
        try:
            for name, plane in reuse.items():
                self.planes[name] = plane.retain()
                self.done.add(name)
            for name, components, dtype in (('input', 4, 'f1'), ('luminance', 1, 'f4'),
                                             ('convolution_x', 1, 'f4'), ('convolution_y', 1, 'f4')):
                if name not in self.planes:
                    self.planes[name] = _Plane(owner, settings.size, components, dtype)
            self.kernel = owner.ctx.buffer(struct.pack('16f', *self.weights, *([0.] * (16-len(self.weights)))))
            self.kernel_bytes = 64
            owner._account(64)
            owner.counters.kernel_upload_bytes += 64
            if 'input' not in self.done:
                self.input_fbo = owner.ctx.framebuffer([self.planes['input'].texture])
        except Exception:
            self._dispose()
            raise

    @property
    def progress(self):
        completed = sum(name in self.done for name in ('input', 'luminance', 'convolution'))
        return min(1., (completed + self.tile_index / self.tile_count) / 3)

    @property
    def tile_count(self):
        w, h = self.settings.size
        return ((w+255)//256) * ((h+255)//256)

    def cancel(self):
        self.owner.cancel(self)

    def _dispose(self, planes=True):
        if self.fence:
            self.owner.gl.delete_fence(self.fence)
            self.fence = None
        if self.input_fbo:
            self.input_fbo.release()
            self.input_fbo = None
        if self.kernel:
            self.kernel.release()
            self.kernel = None
            self.owner.counters.allocated_bytes -= self.kernel_bytes
            self.kernel_bytes = 0
        if planes:
            for plane in self.planes.values():
                plane.release()
            self.planes.clear()

    def _submit(self):
        while self.stage < 3 and ('input', 'luminance', 'convolution')[self.stage] in self.done:
            self.stage += 1
        if self.stage == 3:
            self.fence = self.owner.gl.fence()
            self.status = 'waiting'
            return False
        w, h = self.settings.size
        columns = (w+255)//256
        x, y = (self.tile_index % columns)*256, (self.tile_index // columns)*256
        extent = min(256, w-x), min(256, h-y)
        ctx = self.owner.ctx
        self.submitted = True
        if self.stage == 0:
            self.owner.renderer.draw(self.input_fbo, (w,h), self.prefix, self.settings.samples,
                                     viewport=(x,y,*extent), sample_origin=(0,0))
        else:
            if self.stage == 1:
                program = self.owner.luminance
                self.planes['input'].texture.use(0)
                self.planes['luminance'].texture.bind_to_image(0, read=False)
            else:
                program = self.owner.convolution
                self.planes['luminance'].texture.use(0)
                self.planes['convolution_x'].texture.bind_to_image(0, read=False)
                self.planes['convolution_y'].texture.bind_to_image(1, read=False)
                self.kernel.bind_to_storage_buffer(0)
                program['kernel_count'].value = len(self.weights)
            program['tile_origin'].value, program['tile_extent'].value = (x,y), extent
            program.run((extent[0]+7)//8, (extent[1]+7)//8)
        # Image stores feed later texture fetches, with no CPU visibility needed.
        ctx.memory_barrier(moderngl.SHADER_IMAGE_ACCESS_BARRIER_BIT | moderngl.TEXTURE_FETCH_BARRIER_BIT)
        self.owner.counters.dispatches += 1
        self.tile_index += 1
        if self.tile_index == self.tile_count:
            name = ('input', 'luminance', 'convolution')[self.stage]
            counter = name+'_runs'
            value = getattr(self.owner.counters, counter) + 1
            setattr(self.owner.counters, counter, value)
            self.revisions[name] = value
            self.done.add(name)
            self.tile_index = 0
            self.stage += 1
        return True


class NeighborhoodStages:
    def __init__(self, renderer, memory_budget=256*1024*1024):
        self.renderer, self.ctx = renderer, renderer.ctx
        capabilities, self.gl = renderer._compute_support()
        if not capabilities.available:
            raise ComputeUnavailable(capabilities.reason)
        self.memory_budget = memory_budget
        self.counters = StageCounters()
        self.entries, self.retired = {}, []
        self.generation = 0
        self.closed = False
        shaders = Path(__file__).with_name('shaders')
        self.luminance = self.ctx.compute_shader((shaders/'canny_luminance.glsl').read_text())
        try:
            self.convolution = self.ctx.compute_shader((shaders/'canny_convolution.glsl').read_text())
        except Exception:
            self.luminance.release()
            raise
        self.luminance['input_image'].value = 0
        self.convolution['luminance'].value = 0
        self.counters.shader_builds = 2

    def _account(self, count):
        self.counters.allocations += 1
        self.counters.allocated_bytes += count
        self.counters.peak_bytes = max(self.counters.peak_bytes, self.counters.allocated_bytes)

    def request(self, node_id, prefix, settings):
        if self.closed:
            raise RuntimeError('Neighborhood resources were released.')
        if not isinstance(node_id, str) or not node_id:
            raise ValueError('A stable node identifier is required.')
        if self.renderer.texture is None:
            raise RuntimeError('Open an image first.')
        limit = min(self.ctx.info['GL_MAX_TEXTURE_SIZE'], self.ctx.info['GL_MAX_RENDERBUFFER_SIZE'])
        if max(settings.size) > limit:
            raise ValueError(f'Working dimensions exceed the GPU limit ({limit}).')
        # Bypassed nodes are an effective identity, independent of their UI values.
        prefix = tuple(node for node in prefix if node.enabled)
        values = tuple((type(node), tuple(uniforms(node).items())) for node in prefix)
        input_key = self.renderer.source_generation, settings.size, settings.samples, values
        key = input_key, f32(settings.radius), settings.kernel_width
        entry = self.entries.setdefault(node_id, _Entry())
        if entry.pending and entry.pending.key == key:
            return entry.pending
        if entry.result and entry.result.key == key:
            if entry.pending:
                self.cancel(entry.pending)
            self.counters.cache_hits += 1
            return entry.completed
        self._reap()
        reuse, revisions = {}, {}
        if entry.result and entry.result.input_key == input_key:
            reuse = {k: entry.result.planes[k] for k in ('input', 'luminance')}
            revisions = {k: entry.result.revisions[k] for k in ('input', 'luminance')}
        previous = entry.pending
        if previous and previous.input_key == input_key:
            for name in ('input', 'luminance'):
                if name in previous.done:
                    reuse[name], revisions[name] = previous.planes[name], previous.revisions[name]
        required = math.prod(settings.size) * (16-4*len(reuse)) + 64
        # Account for in-flight retired resources too; a small poll never waits.
        if self.counters.allocated_bytes + required > self.memory_budget:
            raise ValueError('Neighborhood memory budget exceeded; reduce working dimensions or release another drawing cache.')
        # Retain reusable intermediates before retiring the previous job.
        job = NeighborhoodJob(self, node_id, self.generation+1, prefix, settings, input_key, key, reuse)
        self.generation += 1
        job.revisions.update(revisions)
        if previous:
            self.cancel(previous)
        entry.pending = job
        return job

    def cancel(self, job):
        if job.owner is not self:
            raise ValueError('Job belongs to another GL resource owner.')
        if job.status not in ('pending', 'waiting'):
            return
        job.status = 'cancelled'
        self.counters.cancellations += 1
        entry = self.entries.get(job.node_id)
        if entry and entry.pending is job:
            entry.pending = None
        if job.submitted:
            if not job.fence:
                job.fence = self.gl.fence()
            self.retired.append(job)
        else:
            job._dispose()

    def _reap(self):
        for job in tuple(self.retired):
            if self.gl.ready(job.fence):
                job._dispose()
                self.retired.remove(job)

    @property
    def busy(self):
        return bool(self.retired) or any(e.pending for e in self.entries.values())

    def advance(self, restore_target, max_batches=2):
        """Caller supplies the live Qt FBO (or a valid standalone target)."""
        if self.closed:
            raise RuntimeError('Neighborhood resources were released.')
        if type(max_batches) is not int or max_batches < 1:
            raise ValueError('The dispatch budget must be a positive integer.')
        viewport = self.ctx.viewport
        try:
            self._reap()
            jobs = [e.pending for e in self.entries.values() if e.pending]
            used = 0
            # Round-robin between node jobs within a bounded overall budget.
            while jobs and used < max_batches:
                job = jobs.pop(0)
                if job.status == 'pending':
                    used += int(job._submit())
                    if job.status == 'pending':
                        jobs.append(job)
                if job.status == 'waiting' and self.gl.ready(job.fence):
                    entry = self.entries[job.node_id]
                    if entry.pending is job:  # stale/cancelled generations cannot publish
                        result = NeighborhoodResult(job.settings, job.input_key, job.key, job.planes, dict(job.revisions))
                        if entry.result:
                            entry.result.release()
                        entry.result, entry.pending = result, None
                        entry.completed = job
                        job.result, job.status = result, 'ready'
                        job._dispose(planes=False)
            return used
        except Exception as exc:
            if 'job' in locals() and job.status in ('pending', 'waiting'):
                self.cancel(job)
                job.status, job.error = 'failed', str(exc)
            raise
        finally:
            restore_target.use()
            self.ctx.viewport = viewport

    def release_node(self, node_id):
        entry = self.entries.pop(node_id, None)
        if entry:
            if entry.pending:
                self.cancel(entry.pending)
            if entry.result:
                entry.result.release()

    def invalidate_source(self):
        for node_id in tuple(self.entries):
            self.release_node(node_id)

    def release(self):
        if not self.closed:
            self.invalidate_source()
            for job in self.retired:
                job._dispose()
            self.retired.clear()
            self.convolution.release()
            self.luminance.release()
            self.closed = True
