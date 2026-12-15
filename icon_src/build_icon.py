# -*- coding: utf-8 -*-
"""
拾影 App 图标生成器（支持主题参数，便于对比迭代）
====================================================
设计：朱砂红圆角印章底 + 宣纸白「拾」字（楷体略加粗模拟刀刻），
      带左上高光、底部压暗、压印阴影、可选纸面颗粒与内框线。
"""
import os
import subprocess

# 图标渲染用的临时工作目录：就是本脚本旁边的 _work/，运行结束后可整体删除
WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_work")
os.makedirs(WORK, exist_ok=True)

# 无头 Chrome 的路径（用来把 SVG 精确渲染成 PNG）；可用环境变量 CHROME_PATH 覆盖
CHROME = os.environ.get("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
FONT = "STKaiti, KaiTi, 楷体"

DEFAULT_THEME = dict(
    top="#D25C38", mid="#AD3F26", bot="#7E2817",
    sheen="#FFD3B5", sheen_op=0.30,
    shade="#4A1208", shade_op=0.38,
    rim_op=0.24, frame_op=0.40, frame=True,
    grain_op=0.10,
    stroke=5.0, fs=270,
)


def make_svg(theme=None, grain=False, compact=False, idsuffix=""):
    t = dict(DEFAULT_THEME)
    if theme:
        t.update(theme)
    if compact:
        # 小尺寸：去内框 / 去颗粒 / 放大字，保证 16px 也认得出
        fs = 346
        stroke = 6.4
        ty = 256 + fs * 0.365
        frame_svg = ""
        grain = False
        emboss_dy = 6
    else:
        fs = t["fs"]
        stroke = t["stroke"]
        ty = 256 + fs * 0.365
        emboss_dy = 5
        frame_svg = ""
        if t["frame"]:
            frame_svg = (f'<rect x="56" y="56" width="400" height="400" rx="80" fill="none" '
                         f'stroke="#FBF1E2" stroke-opacity="{t["frame_op"]}" stroke-width="3.2"/>')

    grain_def = ""
    grain_rect = ""
    if grain and t["grain_op"] > 0:
        grain_def = f"""
    <filter id="grain{idsuffix}" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB">
      <feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="3" seed="7" stitchTiles="stitch" result="t"/>
      <feColorMatrix in="t" type="matrix" values="0 0 0 0 1  0 0 0 0 0.93  0 0 0 0 0.84  0 0 0 0.9 -0.32"/>
    </filter>"""
        grain_rect = (f'<rect x="10" y="10" width="492" height="492" filter="url(#grain{idsuffix})" '
                      f'opacity="{t["grain_op"]}"/>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="100%" height="100%">
  <defs>
    <linearGradient id="bg{idsuffix}" x1="0.10" y1="0.02" x2="0.88" y2="0.98">
      <stop offset="0" stop-color="{t['top']}"/>
      <stop offset="0.46" stop-color="{t['mid']}"/>
      <stop offset="1" stop-color="{t['bot']}"/>
    </linearGradient>
    <radialGradient id="sheen{idsuffix}" cx="0.26" cy="0.14" r="0.8">
      <stop offset="0" stop-color="{t['sheen']}" stop-opacity="{t['sheen_op']}"/>
      <stop offset="0.5" stop-color="{t['sheen']}" stop-opacity="{t['sheen_op'] * 0.17:.3f}"/>
      <stop offset="1" stop-color="{t['sheen']}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="shade{idsuffix}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0.5" stop-color="{t['shade']}" stop-opacity="0"/>
      <stop offset="1" stop-color="{t['shade']}" stop-opacity="{t['shade_op']}"/>
    </linearGradient>
    <clipPath id="clip{idsuffix}"><rect x="10" y="10" width="492" height="492" rx="114"/></clipPath>{grain_def}
  </defs>
  <g clip-path="url(#clip{idsuffix})">
    <rect x="10" y="10" width="492" height="492" fill="url(#bg{idsuffix})"/>
    <rect x="10" y="10" width="492" height="492" fill="url(#sheen{idsuffix})"/>
    <rect x="10" y="10" width="492" height="492" fill="url(#shade{idsuffix})"/>
    {grain_rect}
  </g>
  <rect x="12.5" y="12.5" width="487" height="487" rx="112" fill="none" stroke="#FFE7D0" stroke-opacity="{t['rim_op']}" stroke-width="2.4"/>
  {frame_svg}
  <text x="256" y="{ty + emboss_dy:.1f}" text-anchor="middle" font-family="{FONT}" font-size="{fs}" fill="#5E1D0E" fill-opacity="0.45" stroke="#5E1D0E" stroke-opacity="0.45" stroke-width="{stroke + 1.2}">拾</text>
  <text x="256" y="{ty:.1f}" text-anchor="middle" font-family="{FONT}" font-size="{fs}" fill="#FBF1E2" stroke="#FBF1E2" stroke-width="{stroke}">拾</text>
</svg>"""


def render(svg, px, out_png, transparent=True):
    """用无头 Chrome 把 SVG 渲染成 px×px 的 PNG（可选透明底）。"""
    tag = f"{px}_{abs(hash(svg)) % 100000}"
    html_path = os.path.join(WORK, f"_r_{tag}.html")
    html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;background:transparent;overflow:hidden;}}
svg{{display:block;width:{px}px;height:{px}px;}}
</style></head><body>{svg}</body></html>"""
    open(html_path, "w", encoding="utf-8").write(html)
    args = [
        CHROME, "--headless=new", "--disable-gpu", "--no-proxy-server",
        "--hide-scrollbars", "--force-device-scale-factor=1",
        f"--window-size={px},{px}",
        f"--user-data-dir={os.path.join(os.environ.get('TEMP', '.'), 'chrome_ico')}",
    ]
    if transparent:
        args.append("--default-background-color=00000000")
    args += [f"--screenshot={out_png}", "file:///" + html_path.replace("\\", "/")]
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
    try:
        os.remove(html_path)
    except OSError:
        pass


if __name__ == "__main__":
    print("module; see stage2.py / final build")
