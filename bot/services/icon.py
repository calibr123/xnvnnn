from __future__ import annotations

import ctypes
import struct
import sys
from io import BytesIO
from pathlib import Path

RT_ICON = 3
RT_GROUP_ICON = 14

LOAD_LIBRARY_AS_DATAFILE = 0x00000002
LOAD_LIBRARY_AS_IMAGE_RESOURCE = 0x00000020

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)

# Resource rewriting is kernel32 work, so it exists only on Windows. A hosted
# panel runs on Linux: importing this module must stay harmless there and the
# icon step degrades to "build without icon" instead of killing startup.
ICON_SUPPORTED = sys.platform == "win32"


class IconError(RuntimeError):
    pass


_kernel32 = None
_ENUM_PROC = None


def _win32_api():
    """Binds kernel32 on first use; raises IconError where it does not exist."""
    global _kernel32, _ENUM_PROC
    if not ICON_SUPPORTED:
        raise IconError("правка иконки доступна только на Windows-хосте")
    if _kernel32 is not None:
        return _kernel32

    from ctypes import wintypes

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    enum_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    )

    api.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    api.LoadLibraryExW.restype = wintypes.HANDLE

    api.EnumResourceNamesW.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        enum_proc,
        ctypes.c_void_p,
    ]
    api.EnumResourceNamesW.restype = wintypes.BOOL

    api.FreeLibrary.argtypes = [wintypes.HANDLE]
    api.FreeLibrary.restype = wintypes.BOOL

    api.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    api.BeginUpdateResourceW.restype = wintypes.HANDLE

    api.UpdateResourceW.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.WORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    api.UpdateResourceW.restype = wintypes.BOOL

    api.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
    api.EndUpdateResourceW.restype = wintypes.BOOL

    _ENUM_PROC = enum_proc
    _kernel32 = api
    return api


def _numeric_ids(module: int, res_type: int) -> list[int]:
    """Collects numeric resource IDs of one type; string-named entries are skipped."""
    _win32_api()
    found: list[int] = []

    def _callback(_module, _type, name, _param) -> bool:
        value = ctypes.cast(name, ctypes.c_void_p).value or 0
        # Pointers below 0x10000 are MAKEINTRESOURCE integers, not string addresses.
        if value < 0x10000:
            found.append(int(value))
        return True

    proc = _ENUM_PROC(_callback)
    _kernel32.EnumResourceNamesW(module, ctypes.c_void_p(res_type), proc, None)
    return found


def _split_ico(ico: bytes) -> list[tuple[int, int, int, int, int, bytes]]:
    if len(ico) < 6:
        raise IconError("ico header truncated")

    reserved, kind, count = struct.unpack_from("<HHH", ico, 0)
    if reserved != 0 or kind != 1 or count == 0:
        raise IconError("not a valid ico container")
    if count > 64:
        raise IconError("ico has too many entries")
    if len(ico) < 6 + count * 16:
        raise IconError("ico directory truncated")

    entries: list[tuple[int, int, int, int, int, bytes]] = []
    for index in range(count):
        offset = 6 + index * 16
        width, height, colors, _reserved, planes, bpp, size, data_off = struct.unpack_from(
            "<BBBBHHII", ico, offset
        )
        if data_off + size > len(ico):
            raise IconError("ico entry points outside the file")
        entries.append((width, height, colors, planes, bpp, ico[data_off : data_off + size]))
    return entries


def image_to_ico(data: bytes, sizes: tuple[int, ...] = ICON_SIZES) -> bytes:
    """Converts PNG/JPEG/WebP bytes into a multi-size ICO container."""
    from PIL import Image

    try:
        image = Image.open(BytesIO(data))
        image.load()
    except Exception as exc:  # noqa: BLE001 - any decoder failure is a bad upload
        raise IconError(f"не удалось прочитать картинку: {exc}") from exc

    if image.mode not in ("RGBA", "LA"):
        image = image.convert("RGBA")

    out = BytesIO()
    try:
        image.save(out, format="ICO", sizes=[(s, s) for s in sizes])
    except Exception as exc:  # noqa: BLE001
        raise IconError(f"не удалось собрать иконку: {exc}") from exc
    return out.getvalue()


def apply_icon(exe: Path, ico: bytes) -> None:
    """Replaces every icon resource of `exe` with the given ICO.

    Must run before any overlay is appended: UpdateResource rewrites the PE image.
    """
    _win32_api()
    entries = _split_ico(ico)

    existing_groups: list[int] = []
    existing_icons: list[int] = []

    module = _kernel32.LoadLibraryExW(
        str(exe), None, LOAD_LIBRARY_AS_DATAFILE | LOAD_LIBRARY_AS_IMAGE_RESOURCE
    )
    if module:
        try:
            existing_groups = _numeric_ids(module, RT_GROUP_ICON)
            existing_icons = _numeric_ids(module, RT_ICON)
        finally:
            _kernel32.FreeLibrary(module)

    handle = _kernel32.BeginUpdateResourceW(str(exe), False)
    if not handle:
        raise IconError(f"BeginUpdateResource failed: {ctypes.get_last_error()}")

    def _delete(res_type: int, res_id: int) -> None:
        if not _kernel32.UpdateResourceW(
            handle, ctypes.c_void_p(res_type), ctypes.c_void_p(res_id), 0, None, 0
        ):
            raise IconError(f"delete resource {res_type}:{res_id} failed")

    def _write(res_type: int, res_id: int, blob: bytes) -> None:
        buffer = ctypes.create_string_buffer(blob, len(blob))
        if not _kernel32.UpdateResourceW(
            handle,
            ctypes.c_void_p(res_type),
            ctypes.c_void_p(res_id),
            0,
            buffer,
            len(blob),
        ):
            raise IconError(f"write resource {res_type}:{res_id} failed")

    committed = False
    try:
        for res_id in existing_groups:
            _delete(RT_GROUP_ICON, res_id)
        for res_id in existing_icons:
            _delete(RT_ICON, res_id)

        icon_ids = list(range(1, len(entries) + 1))
        for res_id, entry in zip(icon_ids, entries):
            _write(RT_ICON, res_id, entry[5])

        group = bytearray(struct.pack("<HHH", 0, 1, len(entries)))
        for res_id, (width, height, colors, planes, bpp, blob) in zip(icon_ids, entries):
            group += struct.pack(
                "<BBBBHHIH", width, height, colors, 0, planes, bpp, len(blob), res_id
            )
        _write(RT_GROUP_ICON, 1, bytes(group))

        if not _kernel32.EndUpdateResourceW(handle, False):
            raise IconError(f"EndUpdateResource failed: {ctypes.get_last_error()}")
        committed = True
    finally:
        if not committed:
            _kernel32.EndUpdateResourceW(handle, True)
