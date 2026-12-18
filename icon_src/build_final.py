# -*- coding: utf-8 -*-
"""
拾影图标最终构建
================
产出（路径均相对项目根目录）：
  web/icon.svg          矢量图标（页面顶栏、浏览器 favicon 用）
  app.ico               多尺寸 ICO（256/128/64/48/40/32/24/20/16）
  web/favicon.ico       同一份 ICO，给 /favicon.ico 路由用
  docs/icon-preview.png 效果展示图
"""
import os
import struct
import shutil
from PIL import Image, ImageDraw, ImageFont, ImageFilter

import build_icon as bi

WORK = bi.WORK
# 项目根目录 = icon_src/ 的上一级；所有产物都写回项目内，换台机器也能直接重跑
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = [256, 128, 64, 48, 40, 32, 24, 20, 16]
THEME = dict()  # 默认主题 = 松烟墨底 + 朱砂取景框 + 纸白箭头


# ---------- 1. 矢量 SVG ----------
def write_svg():
    svg = bi.make_svg(theme=THEME, compact=False, idsuffix="")
    svg = svg.replace('width="100%" height="100%"', 'width="512" height="512"', 1)
    # 加一行注释说明这是拾影图标
    svg = '<!-- 拾影 ShiYing · 松烟墨底 + 朱砂取景框 + 纸白拾取箭头 -->\n' + svg
    p = os.path.join(BASE, "web", "icon.svg")
    open(p, "w", encoding="utf-8").write(svg)
    print("SVG:", p, len(svg), "bytes")
    return p


# ---------- 2. 渲染各尺寸 ----------
def render_sizes():
    frames = {}
    for sz in SIZES:
        compact = sz <= 24          # 小尺寸：无取景框、粗箭头
        svg = bi.make_svg(theme=THEME, compact=compact, idsuffix=f"s{sz}")
        png = os.path.join(WORK, f"final_{sz}.png")
        bi.render(svg, sz, png)
        im = Image.open(png).convert("RGBA")
        assert im.size == (sz, sz), f"{sz} 渲染尺寸不对: {im.size}"
        # 四角必须透明（验证圆角确实做出来了）
        assert im.getpixel((0, 0))[3] == 0, f"{sz}px 左上角不是透明"
        frames[sz] = (im, open(png, "rb").read())
    return frames


# ---------- 3. 组装 ICO（每档都是独立的 32 位 PNG，Windows Vista+ 原生支持） ----------
def build_ico(frames, out_path):
    items = [(sz, frames[sz][1]) for sz in sorted(SIZES)]
    n = len(items)
    header = struct.pack("<HHH", 0, 1, n)          # reserved=0, type=1(ICO), count
    offset = 6 + 16 * n
    entries, blob = b"", b""
    for sz, data in items:
        b = 0 if sz >= 256 else sz                 # 256 在目录里记作 0
        # width, height, colorCount, reserved, planes, bitCount, bytesInRes, imageOffset
        entries += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(data), offset)
        blob += data
        offset += len(data)
    with open(out_path, "wb") as f:
        f.write(header + entries + blob)
    print("ICO:", out_path, os.path.getsize(out_path), "bytes,", n, "frames")


# ---------- 4. 展示图 ----------
def rounded(draw, box, r, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def add_shadow(canvas, icon, pos, blur=16, dy=12, alpha=85, color=(56, 32, 16)):
    a = icon.split()[3].point(lambda v: int(v * alpha / 255))
    layer = Image.new("RGBA", icon.size, color + (255,))
    layer.putalpha(a)
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sh.paste(layer, (pos[0], pos[1] + dy))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(sh)
    canvas.alpha_composite(icon, pos)


def spaced_text(draw, xy, text, font, fill, spacing=0):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + spacing


def make_preview(frames):
    W, H = 1240, 768
    paper = (243, 237, 225)
    canvas = Image.new("RGBA", (W, H), paper + (255,))
    # 极淡的纸面光影
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([-300, -380, 620, 300], fill=(196, 126, 86, 26))
    gd.ellipse([860, -260, 1600, 360], fill=(110, 140, 130, 18))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    canvas.alpha_composite(glow)

    d = ImageDraw.Draw(canvas)
    # 标题
    f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 42)
    f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
    f_h = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 19)
    f_b = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 14)
    f_s = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 12)
    f_xs = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 11)

    spaced_text(d, (78, 44), "拾影", f_title, (37, 33, 27), spacing=8)
    spaced_text(d, (80, 108), "APP ICON  ·  松烟墨底  ·  朱砂取景  ·  纸白拾取箭头", f_sub, (139, 130, 114), spacing=2)

    # 左侧大图：用 512 渲染再缩到 300，比直接放大 256 更锐利
    big_path = os.path.join(WORK, "final_512_preview.png")
    bi.render(bi.make_svg(theme=THEME, compact=False, idsuffix="preview"), 512, big_path)
    big = Image.open(big_path).convert("RGBA").resize((300, 300), Image.LANCZOS)
    add_shadow(canvas, big, (78, 168), blur=18, dy=14, alpha=92)
    d = ImageDraw.Draw(canvas)

    # 右侧两张"桌面"卡片
    # 深色
    dark_box = (470, 160, 1162, 306)
    rounded(d, dark_box, 18, fill=(30, 27, 25))
    icon_d = frames[128][0].resize((92, 92), Image.LANCZOS)
    canvas.alpha_composite(icon_d, (502, 187))
    d = ImageDraw.Draw(canvas)
    d.text((618, 202), "B站视频下载", font=f_h, fill=(244, 238, 228))
    d.text((618, 236), "桌面快捷方式 · 深色壁纸下的效果", font=f_s, fill=(160, 148, 132))

    # 浅色
    light_box = (470, 326, 1162, 468)
    rounded(d, light_box, 18, fill=(253, 248, 239), outline=(228, 217, 200), width=1)
    canvas.alpha_composite(icon_d, (502, 351))
    d = ImageDraw.Draw(canvas)
    d.text((618, 368), "华晨宇 - 异类（2025火星演唱会现场版）", font=f_b, fill=(42, 36, 29))
    d.text((618, 396), "页面顶栏 / 任务卡片上的品牌图标 · 浅色纸面效果", font=f_s, fill=(139, 130, 114))

    # 底部：全尺寸条
    rounded(d, (470, 488, 1162, 700), 18, fill=(253, 248, 239), outline=(228, 217, 200), width=1)
    d.text((496, 504), "多尺寸自适应", font=f_b, fill=(66, 56, 44))
    d.text((496, 530), "ICO 内含 9 档；24px 以下自动切为「无取景框 · 粗箭头」紧凑版", font=f_xs, fill=(139, 130, 114))

    row = [96, 64, 48, 40, 32, 24, 20, 16]
    gap = 34
    total = sum(row) + gap * (len(row) - 1)
    x = 496 + (642 - total) // 2
    base_y = 666
    for sz in row:
        im = frames[sz][0] if sz in frames else frames[128][0].resize((sz, sz), Image.LANCZOS)
        canvas.alpha_composite(im, (x, base_y - sz))
        tw = d.textlength(f"{sz}", font=f_xs)
        d.text((x + (sz - tw) / 2, base_y + 7), f"{sz}", font=f_xs, fill=(150, 138, 120))
        x += sz + gap

    # 左下角说明
    d.text((80, 512), "设计要素", font=f_b, fill=(66, 56, 44))
    notes = [
        ("底", "松烟墨底：#3B352D → #13110E 斜渐变，左上暖光提亮，底部压暗"),
        ("框", "朱砂渐变取景框 #FF8A5C → #D23F20，四角圆头 L 形，寓意取景拾取"),
        ("箭", "中央纸白向下箭头，指向本地——从画面里把视频「拾」下来"),
        ("小", "24px 及以下隐藏取景框、箭头加粗到 78，16px 仍一眼可辨"),
    ]
    ny = 546
    for k, v in notes:
        # 小圆点 + 标签
        d.ellipse([82, ny + 5, 90, ny + 13], fill=(176, 82, 58))
        d.text((102, ny), v, font=f_s, fill=(94, 86, 72))
        ny += 30

    docs = os.path.join(BASE, "docs")
    os.makedirs(docs, exist_ok=True)
    out = os.path.join(docs, "icon-preview.png")
    canvas.convert("RGB").save(out)
    print("PREVIEW:", out)


if __name__ == "__main__":
    write_svg()
    frames = render_sizes()
    ico = os.path.join(BASE, "app.ico")
    build_ico(frames, ico)
    shutil.copyfile(ico, os.path.join(BASE, "web", "favicon.ico"))
    make_preview(frames)

    # 校验 ICO 能被标准库读出全部尺寸
    im = Image.open(ico)
    print("Pillow 校验:", sorted(im.info.get("sizes", [])))
