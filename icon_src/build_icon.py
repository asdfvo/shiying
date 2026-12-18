# -*- coding: utf-8 -*-
"""
拾影 App 图标生成器（V2：松烟墨底 · 朱砂取景框 · 纸白拾取箭头）
================================================================
设计：
  - 底：松烟墨渐变（左上受暖光 #3B352D → 右下深墨 #13110E），呼应页面「宣纸 · 松烟墨 · 朱砂」设计系统
  - 主图形：四角圆头 L 形「取景框」（朱砂渐变 #FF8A5C → #D23F20），寓意取景 / 拾取画面
  - 中央：纸白向下箭头（#FFF8EC → #F6E7D2），下载 / 收进本地
  - compact 小尺寸（<=24px）：隐藏取景框，只留加粗纸白箭头，16px 依然清晰
本文件只负责「生成 SVG 字符串 + 用无头 Chrome 渲染 PNG」，
最终成品的落盘由 build_final.py 完成。
"""
import os
import subprocess

# 图标渲染用的临时工作目录：就是本脚本旁边的 _work/，运行结束后可整体删除
WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_work")
os.makedirs(WORK, exist_ok=True)

# 无头 Chrome 的路径（用来把 SVG 精确渲染成 PNG）；可用环境变量 CHROME_PATH 覆盖
CHROME = os.environ.get("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"

# ---------- 设计参数（512 坐标系） ----------
CANVAS = 512
RADIUS = 114          # 圆角方块半径（与旧版一致，ICO 四角透明）

# 取景框：四角 L 形，线宽 34，臂长 88，距边 116（均为 512 空间）
FRAME_STROKE = 34
FRAME_ARM = 88
FRAME_EDGE = 116
FRAME_CORNER_R = 30   # 拐角圆弧半径

# 箭头（完整版）：线宽 34，与取景框同宽，视觉配重一致
ARROW_STROKE = 34

# 小尺寸紧凑版：无取景框，粗箭头
COMPACT_ARROW_STROKE = 78

DEFAULT_THEME = dict(
    # 底：松烟墨，三段渐变，左上偏暖
    bg1="#3B352D", bg2="#24201B", bg3="#13110E",
    # 左上暖光 sheen
    sheen="#FFC79E", sheen_op=0.16,
    # 底部压暗（让图标有"坐"在桌面上的重量）
    shade="#000000", shade_op=0.28,
    # 外沿高光描边
    rim="#FFE7D0", rim_op=0.12, rim_w=2.6,
    # 取景框：朱砂渐变
    fg1="#FF8A5C", fg2="#E5502B", fg3="#D23F20",
    # 箭头：纸白渐变
    ar1="#FFF8EC", ar2="#F6E7D2",
    # 投影
    dsh="#000000", dsh_op=0.40,
)


def _frame_paths():
    """四个 L 形取景框角（圆角拐弯）。a = 中心线到外沿的坐标，L = 臂末端中心线坐标。"""
    a = FRAME_EDGE + FRAME_STROKE / 2
    r = FRAME_CORNER_R
    L = a + FRAME_ARM
    return " ".join([
        f"M {a} {L} V {a + r} Q {a} {a} {a + r} {a} H {L}",                       # 左上
        f"M {512 - L} {a} H {512 - a - r} Q {512 - a} {a} {512 - a} {a + r} V {L}",  # 右上
        f"M {512 - a} {512 - L} V {512 - a - r} Q {512 - a} {512 - a} {512 - a - r} {512 - a} H {512 - L}",  # 右下
        f"M {L} {512 - a} H {a + r} Q {a} {512 - a} {a} {512 - a - r} V {512 - L}",  # 左下
    ])


def make_svg(theme=None, grain=False, compact=False, idsuffix=""):
    """按主题生成图标 SVG 字符串。
    compact=True 时返回小尺寸专用简化版（墨底 + 粗白箭头，不带取景框与滤镜）。
    grain / theme 里未用到的键保留兼容旧调用。"""
    t = dict(DEFAULT_THEME)
    if theme:
        t.update(theme)

    clip = f"clip{idsuffix}"
    head = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="100%" height="100%">
  <defs>
    <linearGradient id="bg{idsuffix}" x1="0.12" y1="0.02" x2="0.88" y2="0.98">
      <stop offset="0" stop-color="{t['bg1']}"/>
      <stop offset="0.5" stop-color="{t['bg2']}"/>
      <stop offset="1" stop-color="{t['bg3']}"/>
    </linearGradient>
    <radialGradient id="sheen{idsuffix}" cx="0.26" cy="0.12" r="0.85">
      <stop offset="0" stop-color="{t['sheen']}" stop-opacity="{t['sheen_op']}"/>
      <stop offset="1" stop-color="{t['sheen']}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="shade{idsuffix}" x1="0" y1="0.45" x2="0" y2="1">
      <stop offset="0" stop-color="{t['shade']}" stop-opacity="0"/>
      <stop offset="1" stop-color="{t['shade']}" stop-opacity="{t['shade_op']}"/>
    </linearGradient>
    <linearGradient id="fg{idsuffix}" x1="0.15" y1="0.1" x2="0.85" y2="0.95">
      <stop offset="0" stop-color="{t['fg1']}"/>
      <stop offset="0.55" stop-color="{t['fg2']}"/>
      <stop offset="1" stop-color="{t['fg3']}"/>
    </linearGradient>
    <linearGradient id="arrow{idsuffix}" x1="0.2" y1="0.05" x2="0.8" y2="0.95">
      <stop offset="0" stop-color="{t['ar1']}"/>
      <stop offset="1" stop-color="{t['ar2']}"/>
    </linearGradient>
    <clipPath id="{clip}"><rect x="10" y="10" width="492" height="492" rx="{RADIUS}"/></clipPath>
  </defs>
  <g clip-path="url(#{clip})">
    <rect x="10" y="10" width="492" height="492" fill="url(#bg{idsuffix})"/>
    <rect x="10" y="10" width="492" height="492" fill="url(#sheen{idsuffix})"/>
    <rect x="10" y="10" width="492" height="492" fill="url(#shade{idsuffix})"/>
  </g>
  <rect x="12.5" y="12.5" width="487" height="487" rx="112" fill="none" stroke="{t['rim']}" stroke-opacity="{t['rim_op']}" stroke-width="{t['rim_w']}"/>'''

    if compact:
        # ---- 小尺寸：墨底 + 粗纸白箭头（不用投影滤镜，16px 不发糊） ----
        return head + f'''
  <g fill="none" stroke="{t['ar1']}" stroke-width="{COMPACT_ARROW_STROKE}" stroke-linecap="round" stroke-linejoin="round">
    <path d="M 256 176 V 320"/>
    <path d="M 196 262 L 256 322 L 316 262"/>
  </g>
</svg>'''

    # ---- 完整版：取景框 + 细箭头，带轻微投影 ----
    return head + f'''
  <filter id="soft{idsuffix}" x="-20%" y="-20%" width="140%" height="140%">
    <feDropShadow dx="0" dy="7" stdDeviation="7" flood-color="{t['dsh']}" flood-opacity="{t['dsh_op']}"/>
  </filter>
  <g fill="none" stroke="url(#fg{idsuffix})" stroke-width="{FRAME_STROKE}" stroke-linecap="round" stroke-linejoin="round" filter="url(#soft{idsuffix})">
    <path d="{_frame_paths()}"/>
  </g>
  <g fill="none" stroke="url(#arrow{idsuffix})" stroke-width="{ARROW_STROKE}" stroke-linecap="round" stroke-linejoin="round" filter="url(#soft{idsuffix})">
    <path d="M 256 184 V 320"/>
    <path d="M 200 268 L 256 324 L 312 268"/>
  </g>
</svg>'''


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
    print("module; see build_final.py")
