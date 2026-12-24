"""Small GL 4.3 queries/fences missing from ModernGL; same current context."""
import ctypes as C
import sys
from dataclasses import dataclass


class ComputeUnavailable(RuntimeError):
    pass


class GLCompute:
    def __init__(self):
        if sys.platform == 'win32':
            self.library = C.WinDLL('opengl32.dll')
            get_proc = self.library.wglGetProcAddress
            get_proc.argtypes, get_proc.restype = [C.c_char_p], C.c_void_p
            convention = C.WINFUNCTYPE
        elif sys.platform.startswith('linux'):
            self.library = C.CDLL('libGL.so.1')
            get_proc = self.library.glXGetProcAddressARB
            get_proc.argtypes, get_proc.restype = [C.c_char_p], C.c_void_p
            convention = C.CFUNCTYPE
        else:
            raise ComputeUnavailable('Canny compute requires desktop OpenGL 4.3 on Windows/Linux.')

        def proc(name, result, *args):
            address = get_proc(name.encode('ascii'))
            if address in (None, 0, 1, 2, 3, C.c_void_p(-1).value):
                exported = getattr(self.library, name, None)
                address = C.cast(exported, C.c_void_p).value if exported else None
            if not address:
                raise ComputeUnavailable(f'Missing OpenGL entry point: {name}.')
            return convention(result, *args)(address)

        self._integer = proc('glGetInteger64v', None, C.c_uint, C.POINTER(C.c_int64))
        self._format = proc('glGetInternalformativ', None, C.c_uint, C.c_uint, C.c_uint, C.c_int, C.POINTER(C.c_int))
        self._fence = proc('glFenceSync', C.c_void_p, C.c_uint, C.c_uint)
        self._poll = proc('glClientWaitSync', C.c_uint, C.c_void_p, C.c_uint, C.c_uint64)
        self._delete = proc('glDeleteSync', None, C.c_void_p)
        self._flush = proc('glFlush', None)

    def integer(self, enum):
        result = C.c_int64()
        self._integer(enum, C.byref(result))
        return result.value

    def format_support(self, format_enum, property_enum):
        result = C.c_int()
        self._format(0x0DE1, format_enum, property_enum, 1, C.byref(result))
        return result.value

    def fence(self):
        value = self._fence(0x9117, 0)  # GL_SYNC_GPU_COMMANDS_COMPLETE
        if not value:
            raise RuntimeError('Could not create GPU completion fence.')
        self._flush()  # Submit commands; never wait for them here.
        return value

    def ready(self, fence):
        status = self._poll(fence, 0, 0)  # zero timeout: never block the UI
        if status == 0x911D:  # GL_WAIT_FAILED
            raise RuntimeError('GPU completion fence failed.')
        return status in (0x911A, 0x911C)  # ALREADY_SIGNALED / CONDITION_SATISFIED

    def delete_fence(self, fence):
        self._delete(fence)


@dataclass(frozen=True)
class ComputeCapabilities:
    available: bool
    reason: str
    limits: dict


def inspect_compute(ctx):
    """Check the actual context, not the version requested from Qt."""
    if ctx.version_code < 430:
        return ComputeCapabilities(False, 'Canny requires OpenGL 4.3 compute shaders and SSBOs.', {}), None
    try:
        gl = GLCompute()
        names = ('GL_MAX_TEXTURE_SIZE', 'GL_MAX_RENDERBUFFER_SIZE',
                 'GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS', 'GL_MAX_COMPUTE_SHADER_STORAGE_BLOCKS',
                 'GL_MAX_COMPUTE_TEXTURE_IMAGE_UNITS',
                 'GL_MAX_SHADER_STORAGE_BLOCK_SIZE', 'GL_MAX_COMPUTE_WORK_GROUP_INVOCATIONS',
                 'GL_MAX_COMPUTE_WORK_GROUP_COUNT', 'GL_MAX_COMPUTE_WORK_GROUP_SIZE')
        limits = {name: ctx.info[name] for name in names}
        limits.update(image_units=gl.integer(0x8F38), compute_images=gl.integer(0x91BD),
                      rgba8_renderable=gl.format_support(0x8058, 0x8289),
                      r32f_image_load=gl.format_support(0x822E, 0x82A4),
                      r32f_image_store=gl.format_support(0x822E, 0x82A5))
        valid = (limits['image_units'] >= 2 and limits['compute_images'] >= 2
                 and limits['GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS'] >= 1
                 and limits['GL_MAX_COMPUTE_SHADER_STORAGE_BLOCKS'] >= 1
                 and limits['GL_MAX_COMPUTE_TEXTURE_IMAGE_UNITS'] >= 1
                 and limits['GL_MAX_SHADER_STORAGE_BLOCK_SIZE'] >= 64
                 and limits['GL_MAX_COMPUTE_WORK_GROUP_INVOCATIONS'] >= 64
                 and all(v >= 8 for v in limits['GL_MAX_COMPUTE_WORK_GROUP_SIZE'][:2])
                 and all(v >= 32 for v in limits['GL_MAX_COMPUTE_WORK_GROUP_COUNT'][:2])
                 and all(limits[k] not in (0, 0x826F) for k in
                         ('rgba8_renderable', 'r32f_image_load', 'r32f_image_store')))
        error = ctx.error
        if error != 'GL_NO_ERROR':
            raise ComputeUnavailable(f'OpenGL capability queries failed: {error}.')
        return ComputeCapabilities(valid, '' if valid else 'Required Canny formats or compute limits are unavailable.', limits), gl
    except (OSError, KeyError, ComputeUnavailable) as exc:
        return ComputeCapabilities(False, str(exc), {}), None
