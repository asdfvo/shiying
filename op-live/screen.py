# -*- coding: utf-8 -*-
"""GDI 截屏（不依赖 PIL）：保存 24 位 BMP。"""
import ctypes
import ctypes.wintypes as wt
import struct

gdi32 = ctypes.windll.gdi32
user32 = ctypes.windll.user32


def grab_bmp(x, y, w, h, path):
    hdc = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    gdi32.BitBlt(mem, 0, 0, w, h, hdc, x, y, 0x00CC0020 | 0x40000000)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                    ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h  # 负数 = 自上而下
    bi.biPlanes = 1
    bi.biBitCount = 24
    bi.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 3)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)

    # BMP 文件头（24 位，自下而上存储；数据是自上而下的，写入时翻转行）
    row = (w * 3 + 3) & ~3
    pad = b"\x00" * (row - w * 3)
    data = bytearray()
    raw = buf.raw
    for yy in range(h - 1, -1, -1):
        data += raw[yy * w * 3:(yy + 1) * w * 3] + pad
    size = 14 + 40 + len(data)
    hdr = struct.pack("<2sIHHI", b"BM", size, 0, 0, 54)
    ihdr = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(data), 0, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(hdr + ihdr + data)

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(0, hdc)
