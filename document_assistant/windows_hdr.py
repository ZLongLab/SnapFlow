"""Capture Windows HDR displays before the desktop is reduced to 8-bit RGB."""
import ctypes as ct
import logging
import sys
import time
from contextlib import ExitStack, closing
from ctypes import wintypes as wt
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QSize
from PySide6.QtGui import QColorSpace, QGuiApplication, QImage, QScreen

from .capture_pixels import selection_bounds

from .windows_identity import GUID, method, release


_LOGGER = logging.getLogger(__name__)
_HRESULT = ct.c_long
_POINTER = ct.c_void_p
_PPOINTER = ct.POINTER(_POINTER)
_GUID_POINTER = ct.POINTER(GUID)
_NOT_FOUND = 0x887A0002
_WAIT_TIMEOUT = 0x887A0027
_SCRGB_FP16 = 10  # DXGI_FORMAT_R16G16B16A16_FLOAT
_BGRA8 = 87  # DXGI_FORMAT_B8G8R8A8_UNORM
_HDR10 = 12  # DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020
_FACTORY1 = GUID('770aae78-f26f-4dba-a829-253c83d1b387')
_OUTPUT6 = GUID('068346e8-aaec-4b84-add7-137f513f77a1')
_TEXTURE2D = GUID('6f15aaf2-d208-4e89-9ab4-489535d34f9c')


class _OutputDesc(ct.Structure):
    _fields_ = [
        ('name', wt.WCHAR * 32), ('rect', wt.RECT), ('attached', wt.BOOL),
        ('rotation', wt.UINT), ('monitor', wt.HMONITOR), ('bits', wt.UINT),
        ('color_space', wt.UINT), ('primaries', ct.c_float * 8),
        ('min_nits', ct.c_float), ('max_nits', ct.c_float), ('full_frame_nits', ct.c_float),
    ]


class _TextureDesc(ct.Structure):
    _fields_ = [
        ('width', wt.UINT), ('height', wt.UINT), ('mip_levels', wt.UINT),
        ('array_size', wt.UINT), ('format', wt.UINT), ('sample_count', wt.UINT),
        ('sample_quality', wt.UINT), ('usage', wt.UINT), ('bind', wt.UINT),
        ('cpu_access', wt.UINT), ('misc', wt.UINT),
    ]


class _FrameInfo(ct.Structure):
    _fields_ = [
        ('last_present', ct.c_int64), ('last_mouse_update', ct.c_int64),
        ('accumulated_frames', wt.UINT), ('rects_coalesced', wt.BOOL),
        ('protected_content_masked', wt.BOOL), ('pointer_position', wt.POINT),
        ('pointer_visible', wt.BOOL), ('metadata_size', wt.UINT), ('pointer_shape_size', wt.UINT),
    ]


class _MappedResource(ct.Structure):
    _fields_ = [('data', _POINTER), ('row_pitch', wt.UINT), ('depth_pitch', wt.UINT)]


def _check(result, operation):
    if result < 0:
        raise OSError(f'{operation} (0x{result & 0xFFFFFFFF:08X})')


def _as_interface(pointer, iid):
    interface = _POINTER()
    result = method(pointer, 0, _HRESULT, _GUID_POINTER, _PPOINTER)(
        pointer, ct.byref(iid), ct.byref(interface)
    )
    return interface if result >= 0 else None


def _factory():
    create = ct.WinDLL('dxgi').CreateDXGIFactory1
    create.argtypes = [_GUID_POINTER, _PPOINTER]
    create.restype = _HRESULT
    factory = _POINTER()
    _check(create(ct.byref(_FACTORY1), ct.byref(factory)), 'CreateDXGIFactory1')
    return factory


def _interfaces(owner, slot):
    enumerate_at = method(owner, slot, _HRESULT, wt.UINT, _PPOINTER)
    index = 0
    while True:
        interface = _POINTER()
        result = enumerate_at(owner, index, ct.byref(interface))
        if result & 0xFFFFFFFF == _NOT_FOUND:
            return
        _check(result, 'DXGI enumerate adapters or outputs')
        try:
            yield interface
        finally:
            release(interface)
        index += 1


def _device(adapter, cleanup):
    create = ct.WinDLL('d3d11').D3D11CreateDevice
    create.argtypes = [
        _POINTER, wt.UINT, wt.HMODULE, wt.UINT, _POINTER, wt.UINT,
        wt.UINT, _PPOINTER, _POINTER, _PPOINTER,
    ]
    create.restype = _HRESULT
    device, context = _POINTER(), _POINTER()
    # An explicit adapter requires D3D_DRIVER_TYPE_UNKNOWN. D3D11_SDK_VERSION is 7.
    _check(
        create(adapter, 0, None, 0, None, 0, 7, ct.byref(device), None, ct.byref(context)),
        'D3D11CreateDevice',
    )
    cleanup.callback(release, device)
    cleanup.callback(release, context)
    return device, context


class _Luid(ct.Structure):
    _fields_ = [('low', wt.DWORD), ('high', wt.LONG)]


class _ConfigHeader(ct.Structure):
    _fields_ = [('kind', wt.UINT), ('size', wt.UINT), ('adapter', _Luid), ('id', wt.UINT)]


class _ConfigSource(ct.Structure):
    _fields_ = [('adapter', _Luid), ('id', wt.UINT), ('mode_index', wt.UINT), ('status', wt.UINT)]


class _ConfigTarget(ct.Structure):
    _fields_ = [
        ('adapter', _Luid), ('id', wt.UINT), ('mode_index', wt.UINT), ('technology', wt.UINT),
        ('rotation', wt.UINT), ('scaling', wt.UINT), ('refresh_rate', wt.UINT * 2),
        ('scan_order', wt.UINT), ('available', wt.BOOL), ('status', wt.UINT),
    ]


class _ConfigPath(ct.Structure):
    _fields_ = [('source', _ConfigSource), ('target', _ConfigTarget), ('flags', wt.UINT)]


class _ConfigMode(ct.Structure):
    # The largest member of the Windows DISPLAYCONFIG_MODE_INFO union is 48 bytes.
    _fields_ = [('header', _ConfigHeader), ('mode', ct.c_uint64 * 6)]


class _SourceName(ct.Structure):
    _fields_ = [('header', _ConfigHeader), ('name', wt.WCHAR * 32)]


class _WhiteLevel(ct.Structure):
    _fields_ = [('header', _ConfigHeader), ('level', wt.ULONG)]


def _sdr_white_scale(display_name):
    api = ct.WinDLL('user32')
    sizes, query, info = api.GetDisplayConfigBufferSizes, api.QueryDisplayConfig, api.DisplayConfigGetDeviceInfo
    sizes.argtypes = [wt.UINT, ct.POINTER(wt.UINT), ct.POINTER(wt.UINT)]
    query.argtypes = [
        wt.UINT, ct.POINTER(wt.UINT), ct.POINTER(_ConfigPath), ct.POINTER(wt.UINT),
        ct.POINTER(_ConfigMode), _POINTER,
    ]
    info.argtypes = [ct.POINTER(_ConfigHeader)]
    active_paths, insufficient_buffer = 2, 122
    path_count, mode_count = wt.UINT(), wt.UINT()
    for _ in range(3):
        result = sizes(active_paths, ct.byref(path_count), ct.byref(mode_count))
        if result:
            raise ct.WinError(result)
        paths = (_ConfigPath * path_count.value)()
        modes = (_ConfigMode * mode_count.value)()
        result = query(active_paths, ct.byref(path_count), paths, ct.byref(mode_count), modes, None)
        if result != insufficient_buffer:
            break
    if result:
        raise ct.WinError(result)
    for path in paths[:path_count.value]:
        source = _SourceName(_ConfigHeader(1, ct.sizeof(_SourceName), path.source.adapter, path.source.id))
        if info(ct.byref(source.header)) or source.name != display_name:
            continue
        white = _WhiteLevel(_ConfigHeader(11, ct.sizeof(_WhiteLevel), path.target.adapter, path.target.id))
        result = info(ct.byref(white.header))
        if result:
            raise ct.WinError(result)
        if white.level:
            return white.level / 1000.0  # scRGB 1.0 represents 80 cd/m².
    raise OSError('Windows SDR white level is unavailable for ' + display_name)


def _matches(screen, desc):
    geometry = screen.geometry()
    # Qt scales each screen's size on Windows, while keeping its native desktop origin.
    return desc.attached and (
        screen.name() == desc.name or (geometry.x(), geometry.y()) == (desc.rect.left, desc.rect.top)
    )


def _read_texture(device, context, texture):
    desc = _TextureDesc()
    method(texture, 10, None, ct.POINTER(_TextureDesc))(texture, ct.byref(desc))  # GetDesc
    if desc.format != _SCRGB_FP16:
        raise OSError('DXGI did not deliver an FP16 HDR frame')
    desc.usage = 3  # D3D11_USAGE_STAGING
    desc.bind, desc.cpu_access, desc.misc = 0, 0x20000, 0  # CPU read
    staging = _POINTER()
    create_texture = method(device, 5, _HRESULT, ct.POINTER(_TextureDesc), _POINTER, _PPOINTER)
    _check(create_texture(device, ct.byref(desc), None, ct.byref(staging)), 'CreateTexture2D')
    try:
        method(context, 47, None, _POINTER, _POINTER)(context, staging, texture)  # CopyResource
        mapped = _MappedResource()
        map_resource = method(context, 14, _HRESULT, _POINTER, wt.UINT, wt.UINT, wt.UINT, ct.POINTER(_MappedResource))
        _check(map_resource(context, staging, 0, 1, 0, ct.byref(mapped)), 'Map')
        try:
            buffer = (ct.c_ubyte * (mapped.row_pitch * desc.height)).from_address(mapped.data)
            rgba = np.ndarray(
                (desc.height, desc.width, 4), dtype=np.float16,
                buffer=buffer, strides=(mapped.row_pitch, 8, 2),
            )
            return rgba[:, :, :3].astype(np.float32)
        finally:
            method(context, 15, None, _POINTER, wt.UINT)(context, staging, 0)  # Unmap
    finally:
        release(staging)


def _acquire_frame(duplicate, timeout, convert):
    acquire = method(duplicate, 8, _HRESULT, wt.UINT, ct.POINTER(_FrameInfo), _PPOINTER)
    release_frame = method(duplicate, 14, _HRESULT)
    deadline = time.monotonic() + timeout / 1000
    while True:
        remaining = max(0, int((deadline - time.monotonic()) * 1000))
        frame, resource = _FrameInfo(), _POINTER()
        result = acquire(duplicate, remaining, ct.byref(frame), ct.byref(resource))
        if result & 0xFFFFFFFF == _WAIT_TIMEOUT:
            return None
        _check(result, 'AcquireNextFrame')
        try:
            # Right after starting duplication, a mouse-only update can deliver an empty surface.
            if not frame.last_present:
                if time.monotonic() >= deadline:
                    return None
                continue
            texture = _as_interface(resource, _TEXTURE2D)
            if not texture:
                raise OSError('DXGI frame has no D3D11 texture')
            try:
                return convert(texture)
            finally:
                release(texture)
        finally:
            release(resource)
            release_frame(duplicate)


def _duplicate_output(device, output):
    formats = (wt.UINT * 2)(_SCRGB_FP16, _BGRA8)
    duplicate = _POINTER()
    duplicate_output = method(
        output, 26, _HRESULT, _POINTER, wt.UINT, wt.UINT, ct.POINTER(wt.UINT), _PPOINTER
    )
    result = duplicate_output(output, device, 0, len(formats), formats, ct.byref(duplicate))
    _check(result, 'DuplicateOutput1')
    return duplicate


def _orient(rgb, rotation):
    # Desktop Duplication keeps the surface in its unrotated dimensions.
    return np.rot90(rgb, {2: -1, 3: 2, 4: 1}.get(rotation, 0))


@lru_cache(maxsize=1)
def _srgb_transfer_table():
    grid = np.linspace(0, 1, 65536, dtype=np.float32)
    encoded = np.where(grid <= 0.0031308, 12.92 * grid, 1.055 * np.power(grid, 1 / 2.4) - 0.055)
    return np.rint(encoded * 255).astype(np.uint8)


def scrgb_to_srgb(rgb, white_scale):
    """Map Windows linear scRGB to an ordinary SDR PNG's sRGB range."""
    linear = np.asarray(rgb, dtype=np.float32) / white_scale
    np.nan_to_num(linear, copy=False, nan=0, posinf=125, neginf=0)
    np.maximum(linear, 0, out=linear)
    scene_peak = linear.max()
    if scene_peak > 1:
        red, green, blue = np.moveaxis(linear, 2, 0)
        peak = np.maximum(np.maximum(red, green), blue)
        # Reserve space gradually as the signal exceeds SDR white. For bright
        # HDR scenes keep the existing shoulder, starting at 0.78 linear.
        headroom = min(np.float32(0.22), scene_peak - 1)
        knee = 1 - headroom
        excess = np.maximum(peak - knee, 0)
        attenuation = (knee + headroom * (excess / (headroom + excess))) / np.maximum(peak, knee)
        linear *= attenuation[:, :, None]
    np.minimum(linear, 1, out=linear)
    linear *= 65535
    np.rint(linear, out=linear)
    return _srgb_transfer_table()[linear.astype(np.uint16)]


def _rgb_image(rgb, ratio):
    pixels = np.ascontiguousarray(rgb)
    height, width, _ = pixels.shape
    image = QImage(pixels.data, width, height, pixels.strides[0], QImage.Format.Format_RGB888).copy()
    image.setDevicePixelRatio(ratio)
    image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    return image



# The first pass finds the peak across the whole display, just like scrgb_to_srgb.
# The second writes BGRA directly, so only 4 bytes per pixel cross back to the CPU.
_TONEMAP = b"""
Texture2D<float4> source : register(t0);
RWTexture2D<uint> peak : register(u0);
RWTexture2D<uint> outputPixels : register(u1);
groupshared uint sharedPeak;

float3 linearRGB(uint2 p) {
    return clamp(source[p].rgb / WHITE_SCALE, 0.0, 125.0);
}

[numthreads(16,16,1)]
void measure(uint3 pos : SV_DispatchThreadID, uint idx : SV_GroupIndex) {
    if (idx == 0) sharedPeak = 0;
    GroupMemoryBarrierWithGroupSync();
    float3 v = linearRGB(pos.xy);
    InterlockedMax(sharedPeak, asuint(max(max(v.r, v.g), v.b)));
    GroupMemoryBarrierWithGroupSync();
    if (idx == 0) InterlockedMax(peak[uint2(0,0)], sharedPeak);
}

[numthreads(16,16,1)]
void encode(uint3 pos : SV_DispatchThreadID) {
    float3 v = linearRGB(pos.xy);
    float headroom = clamp(asfloat(peak[uint2(0,0)]) - 1.0, 0.0, 0.22);
    float knee = 1.0 - headroom;
    float high = max(max(v.r, v.g), v.b);
    if (high > knee) {
        float excess = high - knee;
        v *= (knee + headroom * excess / (headroom + excess)) / high;
    }
    v = round(saturate(v) * 65535.0) / 65535.0;
    float3 s = (v <= 0.0031308) ? 12.92 * v : 1.055 * pow(v, 1.0 / 2.4) - 0.055;
    uint3 rgb = uint3(round(saturate(s) * 255.0));
    outputPixels[pos.xy] = 0xff000000u | (rgb.r << 16) | (rgb.g << 8) | rgb.b;
}
"""


@lru_cache(maxsize=8)
def _compile(entry, white):
    source = b'#define WHITE_SCALE %.9ff\n' % white + _TONEMAP
    compile_shader = ct.WinDLL('d3dcompiler_47').D3DCompile
    compile_shader.argtypes = [
        ct.c_char_p, ct.c_size_t, _POINTER, _POINTER, _POINTER, ct.c_char_p, ct.c_char_p,
        wt.UINT, wt.UINT, _PPOINTER, _PPOINTER,
    ]
    compile_shader.restype = _HRESULT
    blob, errors = _POINTER(), _POINTER()
    try:
        result = compile_shader(source, len(source), None, None, None, entry, b'cs_5_0',
                                0, 0, ct.byref(blob), ct.byref(errors))
        if result < 0 and errors:
            raise OSError(ct.string_at(method(errors, 3, _POINTER)(errors)).decode(errors='replace'))
        _check(result, 'D3DCompile')
        return ct.string_at(method(blob, 3, _POINTER)(blob), method(blob, 4, ct.c_size_t)(blob))
    finally:
        release(errors)
        release(blob)


class _ToneMapper:
    """D3D11 compute resources owned by one duplication session."""

    def __init__(self, device, context, width, height, white, cleanup):
        self.context = context
        self.width, self.height = width, height

        def create(slot, name, types, *args):
            obj = _POINTER()
            fn = method(device, slot, _HRESULT, *types, _PPOINTER)
            _check(fn(device, *args, ct.byref(obj)), name)
            cleanup.callback(release, obj)
            return obj

        def shader(entry):
            code = _compile(entry, white)
            return create(18, 'CreateComputeShader', (ct.c_char_p, ct.c_size_t, _POINTER),
                          code, len(code), None)

        def texture(fmt, bind, w=width, h=height):
            # Staging textures are read-only on the CPU and have no bind flags.
            desc = _TextureDesc(w, h, 1, 1, fmt, 1, 0, 0 if bind else 3, bind, 0 if bind else 0x20000, 0)
            return create(5, 'CreateTexture2D', (_POINTER, _POINTER), ct.byref(desc), None)

        self.shaders = [shader(b'measure'), shader(b'encode')]
        self.source = texture(_SCRGB_FP16, 8)
        self.source_view = create(7, 'CreateShaderResourceView', (_POINTER, _POINTER), self.source, None)
        self.output = texture(42, 128)  # DXGI_FORMAT_R32_UINT, unordered access
        self.staging = texture(42, 0)
        self.peak = texture(42, 128, 1, 1)
        views = [create(8, 'CreateUnorderedAccessView', (_POINTER, _POINTER), item, None)
                 for item in (self.peak, self.output)]
        self.views = (_POINTER * 2)(*views)
        method(context, 67, None, wt.UINT, wt.UINT, _PPOINTER)(context, 0, 1, ct.byref(self.source_view))
        method(context, 68, None, wt.UINT, wt.UINT, _PPOINTER, _POINTER)(context, 0, 2, self.views, None)

    def convert(self, texture, rotation, bounds):
        context = self.context
        copy = method(context, 47, None, _POINTER, _POINTER)
        copy(context, self.source, texture)
        clear = method(context, 51, None, _POINTER, ct.POINTER(wt.UINT))
        clear(context, self.views[0], (wt.UINT * 4)())
        set_shader = method(context, 69, None, _POINTER, _POINTER, wt.UINT)
        dispatch = method(context, 41, None, wt.UINT, wt.UINT, wt.UINT)
        for shader in self.shaders:
            set_shader(context, shader, None, 0)
            dispatch(context, (self.width + 15) // 16, (self.height + 15) // 16, 1)
        copy(context, self.staging, self.output)
        mapped = _MappedResource()
        map_read = method(context, 14, _HRESULT, _POINTER, wt.UINT, wt.UINT, wt.UINT, ct.POINTER(_MappedResource))
        _check(map_read(context, self.staging, 0, 1, 0, ct.byref(mapped)), 'Map')
        try:
            data = (ct.c_ubyte * (mapped.row_pitch * self.height)).from_address(mapped.data)
            pixels = np.ndarray((self.height, self.width), dtype=np.uint32, buffer=data,
                                strides=(mapped.row_pitch, 4))
            pixels = _orient(pixels, rotation)[bounds]
            height, width = pixels.shape
            image = QImage(width, height, QImage.Format.Format_RGB32)
            if image.isNull():
                raise MemoryError('无法分配 HDR 截图内存')
            np.frombuffer(image.bits(), dtype=np.uint32).reshape(height, width)[:] = pixels
        finally:
            method(context, 15, None, _POINTER, wt.UINT)(context, self.staging, 0)
        image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
        return image


class _HdrDisplay:
    def __init__(self, adapter, output, desc, cleanup):
        self.cleanup = cleanup
        self.rotation = desc.rotation
        self.width = desc.rect.right - desc.rect.left
        self.height = desc.rect.bottom - desc.rect.top
        self.white = _sdr_white_scale(desc.name)
        self.device, self.context = _device(adapter, cleanup)
        self.duplicate = _duplicate_output(self.device, output)
        cleanup.callback(release, self.duplicate)
        self.mapper = None
        self.cpu_only = False

    def read(self, timeout, bounds=None):
        def convert(texture):
            desc = _TextureDesc()
            method(texture, 10, None, ct.POINTER(_TextureDesc))(texture, ct.byref(desc))
            if desc.format != _SCRGB_FP16:
                raise OSError('DXGI did not deliver an FP16 HDR frame')
            expected = (self.height, self.width) if self.rotation in (2, 4) else (self.width, self.height)
            if (desc.width, desc.height) != expected:
                raise OSError('DXGI HDR frame does not match the display size')
            if bounds is not None and not self.cpu_only:
                try:
                    if self.mapper is None:
                        with ExitStack() as stack:
                            self.mapper = _ToneMapper(self.device, self.context, *expected, self.white, stack)
                            self.cleanup.callback(stack.pop_all().close)
                    return self.mapper.convert(texture, self.rotation, bounds)
                except OSError:
                    _LOGGER.debug('GPU HDR conversion unavailable, using CPU', exc_info=True)
                    self.cpu_only = True
            rgb = _orient(_read_texture(self.device, self.context, texture), self.rotation)
            if bounds is None:
                return rgb, self.white
            return _rgb_image(scrgb_to_srgb(rgb, self.white)[bounds], 1)
        return _acquire_frame(self.duplicate, timeout, convert)


def _open_display(screen, cleanup):
    with ExitStack() as objects:
        factory = _factory()
        objects.callback(release, factory)
        adapters = _interfaces(factory, 12)
        objects.callback(adapters.close)
        for adapter in adapters:
            with closing(_interfaces(adapter, 7)) as outputs:
                for candidate in outputs:
                    output = _as_interface(candidate, _OUTPUT6)
                    if not output:
                        continue
                    try:
                        desc = _OutputDesc()
                        result = method(output, 27, _HRESULT, ct.POINTER(_OutputDesc))(output, ct.byref(desc))
                        if result < 0 or not _matches(screen, desc):
                            continue
                        if desc.color_space != _HDR10:
                            return None
                        return _HdrDisplay(adapter, output, desc, cleanup)
                    finally:
                        release(output)
    return None


def _read_hdr_display(screen, timeout=140):
    """Read native scRGB for diagnostics and comparison with the CPU reference."""
    with ExitStack() as cleanup:
        display = _open_display(screen, cleanup)
        if display is None:
            return None
        data = display.read(timeout)
        if data is None:
            raise TimeoutError('DXGI HDR frame timed out')
        return data


class HdrCapture:
    """Reuse one desktop duplication and its last valid frame per capture session."""

    def __init__(self):
        self.cleanup = ExitStack()
        self.display = None
        self.previous = None
        self.disabled = False
        self.bounds = None

    def close(self):
        self.cleanup.close()
        self.display = self.previous = None
        self.bounds = None
        self.disabled = True

    def grab(self, screen, rect=None):
        if (self.disabled or sys.platform != 'win32' or QGuiApplication.platformName() != 'windows'
                or not isinstance(screen, QScreen)):
            return None
        try:
            if self.display is None:
                self.display = _open_display(screen, self.cleanup)
                if self.display is None:
                    self.disabled = True
                    return None
                self.bounds = np.s_[:, :]
                if rect is not None:
                    size = QSize(self.display.width, self.display.height)
                    area = selection_bounds(size, screen.devicePixelRatio(), rect, screen.geometry().size())
                    self.bounds = np.s_[area.top():area.bottom()+1, area.left():area.right()+1]
            # A stationary desktop may supply only pointer updates. Never mix
            # an uncorrected Qt frame into a corrected video or long screenshot.
            image = self.display.read(140 if self.previous is None else 0, self.bounds)
            if image is None:
                if self.previous is None:
                    raise TimeoutError('HDR 画面读取超时，请重新框选')
                return QImage(self.previous)
            if rect is None:
                image.setDevicePixelRatio(screen.devicePixelRatio())
            self.previous = QImage(image)
            return image
        except OSError as exc:
            self.close()
            if isinstance(exc, TimeoutError):
                raise
            raise OSError('HDR 画面读取失败，请重新框选或检查显示设置') from exc
        except Exception:
            self.close()
            raise


def grab_hdr_image(screen):
    """Return an sRGB screenshot of an HDR output; use the caller's SDR path otherwise."""
    with closing(HdrCapture()) as capture:
        return capture.grab(screen)
