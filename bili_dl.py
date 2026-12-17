# -*- coding: utf-8 -*-
"""
拾影 · B站 / 抖音视频下载器（交互式 CLI）
=========================================

用法：
    - 直接双击同目录的 bili-dl.bat（推荐）
    - 或命令行：python bili_dl.py [选项]

支持的链接：
    - B 站：bilibili.com/video/...、b23.tv/...（交给 yt-dlp 处理）
    - 抖音：www.douyin.com/video/<ID>、v.douyin.com/... 短链，
            可以整段粘贴 App 里的分享文案（由内置 douyin_dl 处理）

选项：
    --section A-B     只下载指定片段，例如 --section 1:15:00-1:20:00（B 站与抖音均支持）
    --4k              尝试取最高画质（4K/60帧），需要大会员 cookies 才有效（仅 B 站）
    --dir <目录>      改下载目录（默认：系统桌面）
    --cookies <文件>  指定 cookies.txt（默认自动查找脚本目录下的 cookies.txt，仅 B 站）
    --proxy <地址>    走指定代理，例如 http://127.0.0.1:7890（默认直连）

设计要点（为什么这么写）：
    1. 交互输入全部交给 Python 的 input() 处理，bat 只负责起了个控制台外壳。
       原因是 bat 处理带 & ? = 的 URL 时转义规则极其反直觉，容易出错。
    2. 探测信息用 --dump-single-json + --flat-playlist：只拉元数据不拉视频流，
       多P视频也能秒回（否则 yt-dlp 会把每个分P的格式全解析一遍，非常慢）。
    3. 判断"下载出没出文件"用下载前后目录文件集合做差集，比解析日志稳。
    4. 输出全部只用 GBK 能编码的字符，避免中文 Windows 控制台报 UnicodeEncodeError。
    5. 抖音不走 yt-dlp（原生提取器要签名 Cookie），而是解析移动端分享页
       iesdouyin.com/share/video/<ID>/ 里的 _ROUTER_DATA，免登录拿无水印 1080P。
"""

import os
import re
import sys
import json
import shutil
import subprocess

# 抖音解析/下载模块（同目录，纯标准库实现）
import douyin_dl

# ============================================================
# 一、固定参数
# ============================================================

def detect_ffmpeg_dir():
    """
    自动寻找 ffmpeg 所在目录（yt-dlp 合并"视频流 + 音频流"时必须用到）。

    查找顺序（先命中先用）：
      1. 环境变量 BILI_FFMPEG_DIR         —— 手动指定，优先级最高
      2. 系统 PATH 里的 ffmpeg            —— 最常见：装了 ffmpeg 并加入了 PATH
      3. 脚本目录下的 ffmpeg 子目录      —— 便携玩法：把 ffmpeg.exe 丢进来即可
      4. Python 解释器目录下的 ffmpeg 子目录 —— 和虚拟环境 / Python 安装绑在一起

    找不到就返回空字符串：调用方会省略 --ffmpeg-location 参数，让 yt-dlp
    自己去 PATH 里找（实在没有时 yt-dlp 会给出明确的报错）。
    """
    ffmpeg_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"

    # 1) 环境变量指定的目录
    env_dir = os.environ.get("BILI_FFMPEG_DIR", "").strip()
    if env_dir and os.path.isfile(os.path.join(env_dir, ffmpeg_name)):
        return env_dir

    # 2) PATH 里能直接找到 ffmpeg
    found = shutil.which("ffmpeg")
    if found:
        return os.path.dirname(found)

    # 3) 脚本同级的 ffmpeg 子目录
    local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ffmpeg")
    if os.path.isfile(os.path.join(local, ffmpeg_name)):
        return local

    # 4) Python 解释器同级的 ffmpeg 子目录
    beside_python = os.path.join(os.path.dirname(sys.executable), "ffmpeg")
    if os.path.isfile(os.path.join(beside_python, ffmpeg_name)):
        return beside_python

    return ""


# ffmpeg 所在目录：yt-dlp 用它来把"视频流 + 音频流"合并成一个 mp4
FFMPEG_DIR = detect_ffmpeg_dir()

# 用当前正在运行的 Python 解释器去调用 yt-dlp 模块，
# 避免依赖 PATH 里是否有 yt-dlp.exe（装的是 pip 模块，没有 exe）
PYTHON_EXE = sys.executable

# 视频扩展名白名单：下载完成后靠它从目录里筛出新文件
VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".flv")

# 需要下载的最高分辨率上限（免费档位能拿到的极限）
MAX_HEIGHT_FREE = 1080

# 网络代理设置。空字符串 = 强制直连，忽略系统里的 http_proxy 环境变量。
# 为什么默认直连：B 站是国内站，直连最快；而机器上常开的 clash 端口经常变，
# 环境变量里的旧端口会返回 502，反而把下载卡死。需要走代理时用 --proxy 指定。
PROXY = ""


# ============================================================
# 二、小工具函数
# ============================================================

def safe_print(*args, **kwargs):
    """安全打印：万一遇到 GBK 编码不了的字符（如某些表情符号），替换掉而不是崩掉。"""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        text = " ".join(str(a) for a in args)
        print(text.encode("gbk", "replace").decode("gbk"), **kwargs)


def desktop_dir():
    """
    取"真正的"桌面路径。
    为什么不用 os.path.expanduser("~") + "Desktop"？
    因为桌面可能被 OneDrive 等工具重定向到别的目录，硬拼路径会存错地方。
    这里读注册表里的 User Shell Folders，和资源管理器看到的完全一致。
    """
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        )
        # 这个值是 REG_EXPAND_SZ，可能是 "%USERPROFILE%\Desktop" 这种带变量的
        value, _ = winreg.QueryValueEx(key, "Desktop")
        path = os.path.expandvars(value)  # 把 %USERPROFILE% 展开成真实路径
        if os.path.isdir(path):
            return path
    except Exception:
        pass
    # 兜底：常规位置
    return os.path.join(os.path.expanduser("~"), "Desktop")


def human_size(num_bytes):
    """把字节数转成 100 MB 这种好读的形式。"""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024


def fmt_duration(seconds):
    """把秒数转成 3:50 / 1:02:33 这种时长写法。"""
    try:
        seconds = int(float(seconds))
    except (TypeError, ValueError):
        return "未知"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def decode_output(raw_bytes):
    """
    把 yt-dlp 子进程的输出（bytes）解成字符串。
    yt-dlp 输出编码取决于环境，本地实测多为 utf-8，老环境可能是 gbk，
    所以按顺序试，全失败就宽松解码。
    """
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return raw_bytes.decode(enc)
        except (UnicodeDecodeError, AttributeError):
            continue
    return raw_bytes.decode("utf-8", "replace")


def make_html_url(url):
    """
    统一链接格式：
    - b23.tv 短链保持原样（yt-dlp 自己会跟随跳转）
    - 带参数的链接原样保留（?p=3 这类分P参数对下载有意义）
    """
    return url.strip().strip('"').strip("'")


# ============================================================
# 时间点 / 片段时间工具（下载指定片段功能共用）
# ============================================================

def parse_timecode(text):
    """
    把用户写的时间解析成秒数。
    支持三种写法（中文冒号也会自动转成英文冒号）：
        1:15:00   -> 4500 秒（时:分:秒）
        15:00     -> 900 秒（分:秒）
        90        -> 90 秒（纯秒数，也支持小数如 90.5）
    格式不对时抛 ValueError，调用方把消息直接展示给用户。
    """
    s = str(text if text is not None else "").strip()
    s = s.replace("：", ":").replace(",", ".")
    if not s:
        raise ValueError("时间不能为空")
    if not re.fullmatch(r"\d+(?:\.\d+)?(?::\d{1,2}(?:\.\d+)?){0,2}", s):
        raise ValueError(f"时间格式不对：{text}（支持 1:15:00 / 15:00 / 90）")

    parts = [float(p) for p in s.split(":")]
    if len(parts) == 1:
        total = parts[0]
    elif len(parts) == 2:
        if parts[1] >= 60:
            raise ValueError(f"秒数不能大于等于 60：{text}")
        total = parts[0] * 60 + parts[1]
    else:
        if parts[1] >= 60 or parts[2] >= 60:
            raise ValueError(f"分或秒不能大于等于 60：{text}")
        total = parts[0] * 3600 + parts[1] * 60 + parts[2]
    if total < 0:
        raise ValueError("时间不能为负数")
    return total


def parse_section_arg(text):
    """
    解析 --section 参数，格式为 "开始-结束"，例如 1:15:00-1:20:00。
    返回 (开始秒数, 结束秒数)；格式不对抛 ValueError。
    """
    raw = str(text if text is not None else "").strip()
    pieces = re.split(r"\s*-\s*", raw)
    if len(pieces) != 2 or not pieces[0] or not pieces[1]:
        raise ValueError("片段格式应为 开始-结束，例如 1:15:00-1:20:00")
    start = parse_timecode(pieces[0])
    end = parse_timecode(pieces[1])
    if end <= start:
        raise ValueError("片段结束时间必须晚于开始时间")
    return start, end


def fmt_clock(seconds):
    """秒数 -> 人看的时刻：4500 -> 1:15:00，90 -> 1:30，5 -> 0:05。"""
    total = int(round(float(seconds or 0)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_tag(seconds):
    """秒数 -> 可安全放进文件名的片段标签：4500 -> 1h15m00s。"""
    total = int(round(float(seconds or 0)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s"


def section_tag(start, end):
    """片段在文件名里使用的后缀，例如 ' [片段 1h15m00s-1h20m00s]'。"""
    return f" [片段 {fmt_tag(start)}-{fmt_tag(end)}]"


def yt_timestamp(seconds):
    """转成 yt-dlp --download-sections 认识的时间戳（H:MM:SS 或 H:MM:SS.mmm）。"""
    total = float(seconds or 0)
    h = int(total // 3600)
    rem = total - h * 3600
    m = int(rem // 60)
    s = rem - m * 60
    if abs(s - round(s)) < 1e-6:
        return f"{h}:{m:02d}:{int(round(s)):02d}"
    return f"{h}:{m:02d}:{s:06.3f}"


# ============================================================
# 三、调用 yt-dlp
# ============================================================

def base_cmd():
    """
    所有 yt-dlp 调用的公共前缀。
    --proxy "" 表示不使用任何代理（强制直连）：它会让 yt-dlp 忽略
    http_proxy/https_proxy 环境变量 —— 这台机器上的代理端口经常失效，
    不显式指定的话下载会以 502 失败。
    """
    args = [PYTHON_EXE, "-m", "yt_dlp", "--no-warnings"]
    if PROXY:
        args += ["--proxy", PROXY]     # 用户显式指定了代理，就用它
    else:
        args += ["--proxy", ""]        # 否则强制直连
    return args


def run_capture(args):
    """执行命令并捕获输出（用于只取信息、不下载的场景）。返回值 (退出码, 文本)。"""
    try:
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=120,
        )
        return proc.returncode, decode_output(proc.stdout or b"")
    except subprocess.TimeoutExpired:
        return -1, "请求超时"
    except FileNotFoundError as e:
        return -2, f"找不到可执行程序：{e}"


def extract_error(text):
    """
    从 yt-dlp 的原始输出里挑一句人话当错误原因。
    yt-dlp 报错时输出形如：
        ERROR: [BiliBili] 0000000000: Video not found
        null
    这里优先取 ERROR: 那一行，去掉前缀；没有就取最后一行有效文本。
    """
    for line in reversed((text or "").splitlines()):
        s = line.strip()
        if s.upper().startswith("ERROR:"):
            return s[6:].strip()
    candidates = [
        l.strip() for l in (text or "").splitlines()
        if l.strip() and l.strip().lower() != "null"
    ]
    return candidates[-1] if candidates else "未知错误"


def probe(url):
    """
    探测视频元信息（不下载）。
    返回 dict，失败返回 None。

    关键参数说明：
      --dump-single-json   把结果整体输出成一段 JSON，方便程序解析
      --skip-download      只解析不下文件
      --flat-playlist      多P视频只取每个分P的浅层信息（标题/链接），
                           不做深度解析 —— 这是"秒回"的关键
    """
    args = base_cmd() + [
        "--skip-download",
        "--dump-single-json",
        "--flat-playlist",
        url,
    ]
    code, text = run_capture(args)
    if code != 0:
        return {"__error__": text.strip()}

    # yt-dlp 的 stdout 里可能混着警告行，取最后一个完整的 JSON 对象
    text = text.strip()
    start = text.find("{")
    if start < 0:
        return {"__error__": "返回内容不是 JSON"}

    # 直接尝试整体解析；不行就从末尾往前找能解析的片段
    try:
        return json.loads(text[start:])
    except json.JSONDecodeError:
        for i in range(len(text), start, -1):
            if text[i - 1] != "}":
                continue
            try:
                return json.loads(text[start:i])
            except json.JSONDecodeError:
                continue
    return {"__error__": "无法解析视频信息"}


def probe_full(url):
    """
    深度探测：不带 --flat-playlist，会把每个分P的真实标题、时长都解析出来。
    比 flat 慢（本地实测 2P 视频约 3 秒），所以只在"需要显示分P清单"时才调用。
    """
    args = base_cmd() + ["--skip-download", "--dump-single-json", url]
    code, text = run_capture(args)
    if code != 0:
        return None
    text = text.strip()
    start = text.find("{")
    if start < 0:
        return None
    try:
        return json.loads(text[start:])
    except json.JSONDecodeError:
        return None


def detect_member_only_hint(url):
    """
    检测这条视频是否有"大会员专属画质"。
    做法：跑一次 --list-formats 抓文本，找 yt-dlp 的会员提示关键字。
    只在信息里出现时才提示用户，避免每条都刷一遍废话。
    """
    args = base_cmd() + ["--skip-download", "--list-formats", url]
    code, text = run_capture(args)
    if code != 0:
        return False
    lower = text.lower()
    return ("premium member" in lower) or ("大会员" in text)


# ============================================================
# 四、分P选择
# ============================================================

def short_part_title(title, main_title=""):
    """
    把 yt-dlp 给分P拼出来的长标题压短一点再显示。
    原始形如：'不奉陪（…演唱会现场版）- 华晨宇 p02 不奉陪 舞台纯享版（…）'
    取 ' p02 ' 后面的部分，人看着舒服。
    """
    if not title:
        return ""
    m = re.search(r"\s+p\d+\s+", title)
    if m:
        return title[m.end():]
    # 没有 pXX 标记的话，至少把主标题前缀去掉
    if main_title and title.startswith(main_title):
        return title[len(main_title):].strip(" -_")
    return title


def enrich_playlist(info, url):
    """
    给多P视频补全信息。
    flat 模式为了快，分P条目里只有链接，UP主也常常是空的；
    这里对"分P数量不多（<=25）"的视频再深挖一次，把分P标题和UP主补齐。
    数量太多就跳过，避免十几二十P要等很久。
    """
    entries = info.get("entries") or []
    if not (1 < len(entries) <= 25):
        return info
    # 已经有标题了（例如单P视频被当成 playlist 包裹的情况）就不用再查
    if any((e or {}).get("title") for e in entries):
        return info

    safe_print("  正在读取分P清单...")
    full = probe_full(url)
    if not full:
        return info

    if full.get("entries"):
        info["entries"] = full["entries"]
    # 只补空缺字段，不覆盖已有值
    for key in ("uploader", "channel", "duration", "title"):
        if not info.get(key) and full.get(key):
            info[key] = full[key]

    # 多P视频的 UP 主通常只挂在每个分P条目上，顶层是空的，从分P里捞一个
    if not info.get("uploader"):
        for entry in info.get("entries") or []:
            if entry and entry.get("uploader"):
                info["uploader"] = entry["uploader"]
                break
    return info


def show_parts(info, url=None):
    """
    多P视频时列出分P清单，让用户挑。
    返回给 yt-dlp 的 --playlist-items 值（None 表示按默认全部下载）。
    """
    entries = info.get("entries") or []
    total = len(entries)
    if total <= 1:
        return None  # 单P，不用问

    main_title = info.get("title") or ""

    safe_print("")
    safe_print(f"  这条视频共 {total} 个分P：")
    # 只显示前 40 条，避免几十P刷屏
    for idx, entry in enumerate(entries, start=1):
        if idx > 40:
            safe_print(f"  ... 还有 {total - 40} 个分P未显示（仍可用序号选择）")
            break
        entry = entry or {}
        title = short_part_title(entry.get("title"), main_title) or f"第{idx}P"
        if len(title) > 46:
            title = title[:46] + "..."
        dur = fmt_duration(entry.get("duration")) if entry.get("duration") else ""
        line = f"    {idx:>3}. {title}"
        if dur:
            line += f"   [{dur}]"
        safe_print(line)

    safe_print("")
    safe_print("  请输入要下载的分P序号，例如 2 或 1,3 或 2-5")
    safe_print("  直接回车 = 只下第 1P；输入 all = 全部下载")

    while True:
        try:
            raw = input("  分P选择 > ").strip()
        except (EOFError, KeyboardInterrupt):
            return "1"
        if raw == "":
            return "1"           # 默认只下第一P，和网页默认播放一致
        if raw.lower() in ("all", "a", "全部", "全"):
            return None          # None = 不加 --playlist-items，即全部
        # 把中文逗号、空格、顿号统一成英文逗号，方便 yt-dlp 解析
        cleaned = re.sub(r"[\s，、]+", ",", raw)
        if re.fullmatch(r"[0-9,\-]+", cleaned):
            return cleaned
        safe_print("  输入格式不对，只能填数字、逗号、连字符，或 all / 回车。")


# ============================================================
# 五、下载主逻辑
# ============================================================

def build_download_args(url, outdir, items, cookies_file, want_best, section=None):
    """
    拼下载命令。
    格式选择（-f）是整个脚本最关键的一段：
      默认：bestvideo[height<=1080][vcodec^=avc1] + bestaudio
            拆开看 —— bestvideo     只要纯视频流
                      [height<=1080] 分辨率不超过 1080P
                      [vcodec^=avc1] 编码必须是 H.264（Windows 自带播放器通吃）
            再用 /best 做兜底：万一没有纯视频流，就取现成的合流文件
      开 --4k 时：直接取最高画质（4K 多为 HEVC/AV1，需要系统有对应解码器）

    section 不为空时（(开始秒数, 结束秒数)）：
      加 --download-sections "*开始-结束"，yt-dlp 会让 ffmpeg 只拉取这一段，
      不用先下完整视频再裁剪；文件名追加 [片段 1h15m00s-1h20m00s] 避免重名。
    """
    if want_best:
        fmt = "bestvideo+bestaudio/best"
    else:
        fmt = (
            f"bestvideo[height<={MAX_HEIGHT_FREE}][vcodec^=avc1]+bestaudio"
            f"/best[height<={MAX_HEIGHT_FREE}]"
            f"/bestvideo+bestaudio/best"
        )

    # 文件名模板说明：
    #   %(title)s 由 yt-dlp 替换成视频标题
    #   多P视频的标题天然带 "p01/p02" 字样，所以不会互相覆盖，模板不用特殊处理
    #   片段下载在标题后追加安全标签（不含冒号），完整版与片段版各自独立
    suffix = section_tag(section[0], section[1]) if section else ""
    name_tpl = "%(title)s" + suffix + ".%(ext)s"

    args = base_cmd() + [
        "-f", fmt,
        # --merge-output-format mp4：音视频合并后统一输出 mp4 容器，兼容性最好
        "--merge-output-format", "mp4",
        # --windows-filenames：把标题里的 / \ : * ? " < > | 换成安全字符，
        #                       否则 Windows 会拒绝创建文件
        "--windows-filenames",
        # --no-overwrites：同名文件已存在就跳过，不重复下载，也不破坏已有文件
        "--no-overwrites",
        # --newline：进度条按行刷新，避免整行覆盖式输出在某些终端里乱掉
        "--newline",
        # -o：输出路径模板，%(title)s 由 yt-dlp 替换成视频标题
        "-o", os.path.join(outdir, name_tpl),
    ]

    # --ffmpeg-location：告诉 yt-dlp 去哪找 ffmpeg 做合并
    # 只有探测到了目录才传；没探测到就不传，交给 yt-dlp 自己从 PATH 找
    if FFMPEG_DIR:
        args += ["--ffmpeg-location", FFMPEG_DIR]

    if section:
        # --download-sections：只下载指定时间区间；开头的 * 表示按时间而非章节名匹配
        args += [
            "--download-sections",
            f"*{yt_timestamp(section[0])}-{yt_timestamp(section[1])}",
        ]

    if items:
        # --playlist-items：只下载指定的分P（对单P视频无效，无害）
        args += ["--playlist-items", items]

    if cookies_file and os.path.isfile(cookies_file):
        # 有 cookies 才能拿到大会员画质，同时也绕过部分"需要登录"的限制
        args += ["--cookies", cookies_file]

    args.append(url)
    return args


def snapshot_videos(directory):
    """
    给目录里的视频文件拍个快照（文件名 + 大小）。
    下载完成后用差集找出"这次新增了哪些文件"，比解析日志更可靠。
    """
    snap = {}
    try:
        for name in os.listdir(directory):
            if name.lower().endswith(VIDEO_EXTS):
                full = os.path.join(directory, name)
                try:
                    snap[name] = os.path.getsize(full)
                except OSError:
                    continue
    except OSError:
        pass
    return snap


def download_douyin(url, outdir, section=None):
    """
    抖音链接的下载流程（不走 yt-dlp，交给 douyin_dl 模块）。
    section 不为空时（(开始秒数, 结束秒数)）只裁剪下载该片段。
    返回 (是否成功, 说明文字)，和 download_one 的返回值含义一致。
    """
    safe_print("")
    safe_print("=" * 62)
    safe_print("  正在解析抖音链接...")
    safe_print("=" * 62)

    info = douyin_dl.probe(url, proxy=PROXY)
    if "__error__" in info:
        safe_print(f"  [失败] {info['__error__']}")
        return False, info["__error__"]

    title = info.get("title") or "（无标题）"
    safe_print("")
    safe_print(f"  标题   : {title}")
    safe_print(f"  作者   : {info.get('uploader') or '抖音用户'}")
    if info.get("duration"):
        safe_print(f"  时长   : {fmt_duration(info['duration'])}")
    if section:
        mid = section[1] - section[0]
        safe_print(f"  片段   : {fmt_clock(section[0])} - {fmt_clock(section[1])}（时长 {fmt_clock(mid)}）")
        safe_print("  画质   : 1080P 无水印（免登录，片段精确重编码）")
    else:
        safe_print("  画质   : 1080P 无水印（免登录）")

    safe_print("")
    safe_print("=" * 62)
    safe_print(f"  开始下载 -> {outdir}")
    safe_print("=" * 62)

    # 进度回调：抖音模块每 0.4 秒最多回调一次，这里用 \r 原地刷新一行
    def on_progress(pct, speed, eta):
        line = f"  下载中 {pct:5.1f}%"
        if speed:
            line += f"  {speed}"
        if eta:
            line += f"  剩余 {eta}"
        safe_print(line, end="\r", flush=True)

    out = douyin_dl.download(
        info, outdir, progress_cb=on_progress, proxy=PROXY,
        section=section, ffmpeg_dir=FFMPEG_DIR,
    )
    safe_print("")  # 结束进度行

    status = out.get("status")
    if status == "done":
        safe_print("-" * 62)
        safe_print(f"  [完成] {out.get('filename')}")
        safe_print(f"         大小 {human_size(out.get('size') or 0)}")
        safe_print("-" * 62)
        return True, "成功"
    if status == "skipped":
        safe_print("")
        safe_print("  [跳过] 没有产生新文件 —— 同名文件已经在下载目录里了。")
        safe_print("         如果想重新下载，请先删除旧文件再试。")
        return True, "已存在，跳过"

    safe_print("")
    safe_print(f"  [失败] {out.get('error') or '下载失败'}")
    return False, out.get("error") or "下载失败"


def download_one(url, outdir, cookies_file, want_best, quiet_info=False, section=None):
    """
    下载单条链接的完整流程，返回 (是否成功, 说明文字)。

    步骤：探测 -> 展示信息 -> 选分P -> 下载 -> 比对新增文件 -> 报告结果
    section 不为空时只下载该片段。
    """
    safe_print("")
    safe_print("=" * 62)
    safe_print("  正在解析链接...")
    safe_print("=" * 62)

    info = probe(url)
    if "__error__" in info:
        detail = extract_error(info["__error__"])
        safe_print(f"  [失败] 解析不了这个链接：{detail}")
        safe_print("         可能原因：链接失效、视频已删除、需要登录、网络不通。")
        return False, detail

    # ---- 多P视频先补全分P标题/UP主 ----
    info = enrich_playlist(info, url)

    # ---- 展示元信息 ----
    title = info.get("title") or "（无标题）"
    uploader = info.get("uploader") or info.get("channel") or "未知UP主"
    duration = info.get("duration")
    entries = info.get("entries") or []
    is_playlist = len(entries) > 1

    safe_print("")
    safe_print(f"  标题   : {title}")
    safe_print(f"  UP主   : {uploader}")
    if is_playlist:
        safe_print(f"  分P    : 共 {len(entries)} 个")
    else:
        safe_print(f"  时长   : {fmt_duration(duration)}")
    if section:
        mid = section[1] - section[0]
        safe_print(f"  片段   : {fmt_clock(section[0])} - {fmt_clock(section[1])}（时长 {fmt_clock(mid)}）")

    # 有会员专属画质时，明确告诉用户"你要的4K这次拿不到"
    free_only = not (cookies_file and os.path.isfile(cookies_file))
    if free_only and not quiet_info:
        if detect_member_only_hint(url):
            safe_print("  画质   : 本片有 4K / 60帧 档位，属于大会员专供")
            safe_print("           本次按免费档位取 1080P H.264（播放兼容性最好）")

    # ---- 选分P ----
    items = show_parts(info, url)

    # ---- 开始下载 ----
    safe_print("")
    safe_print("=" * 62)
    safe_print(f"  开始下载 -> {outdir}")
    safe_print("=" * 62)

    before = snapshot_videos(outdir)
    args = build_download_args(url, outdir, items, cookies_file, want_best, section=section)

    try:
        # 这里不捕获输出：让 yt-dlp 的进度条直接打在这个控制台里，
        # 用户能实时看到百分比和速度（体验上比静默等待好得多）
        proc = subprocess.run(args)
    except KeyboardInterrupt:
        safe_print("")
        safe_print("  [中断] 你按了 Ctrl+C，下载已停止。")
        return False, "用户中断"
    except Exception as e:  # 兜住一切意外，不让整个脚本崩掉
        safe_print(f"  [失败] 调用下载器出错：{e}")
        return False, str(e)

    # ---- 比对新增文件 ----
    after = snapshot_videos(outdir)
    new_files = [n for n in after if n not in before]

    if proc.returncode != 0 and not new_files:
        safe_print("")
        safe_print(f"  [失败] 下载器返回错误码 {proc.returncode}。")
        safe_print("         常见原因：网络中断、需要登录/cookies、链接不是视频页。")
        return False, "下载器报错"

    if not new_files:
        safe_print("")
        safe_print("  [跳过] 没有产生新文件 —— 很可能同名文件已经在下载目录里了。")
        safe_print("         如果想重新下载，请先删除旧文件再试。")
        return True, "已存在，跳过"

    # ---- 报告结果 ----
    safe_print("")
    safe_print("-" * 62)
    for name in sorted(new_files):
        full = os.path.join(outdir, name)
        size = after.get(name, 0)
        safe_print(f"  [完成] {name}")
        safe_print(f"         大小 {human_size(size)}")
        # 提示是否落在桌面第二屏（用户之前踩过这个坑）
    safe_print("-" * 62)
    return True, "成功"


# ============================================================
# 六、交互主循环
# ============================================================

def parse_argv(argv):
    """解析命令行参数（保持极简，够用就行）。"""
    global PROXY
    opts = {"want_best": False, "outdir": None, "cookies": None, "section": None, "urls": []}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--4k":
            opts["want_best"] = True
        elif a == "--section" and i + 1 < len(argv):
            i += 1
            try:
                opts["section"] = parse_section_arg(argv[i])
            except ValueError as exc:
                safe_print(f"  [参数错误] --section {exc}")
                sys.exit(2)
        elif a == "--dir" and i + 1 < len(argv):
            i += 1
            opts["outdir"] = argv[i]
        elif a == "--cookies" and i + 1 < len(argv):
            i += 1
            opts["cookies"] = argv[i]
        elif a == "--proxy" and i + 1 < len(argv):
            i += 1
            PROXY = argv[i]          # 例如 http://127.0.0.1:7890
        elif a in ("-h", "--help"):
            safe_print(__doc__)
            sys.exit(0)
        else:
            opts["urls"].append(a)
        i += 1
    return opts


def main():
    opts = parse_argv(sys.argv[1:])

    outdir = opts["outdir"] or desktop_dir()
    if not os.path.isdir(outdir):
        os.makedirs(outdir, exist_ok=True)

    # cookies：命令行指定优先，否则找脚本同目录下的 cookies.txt
    cookies_file = opts["cookies"] or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "cookies.txt"
    )
    has_cookies = os.path.isfile(cookies_file)

    # 开了 --4k 但没有 cookies，等于白开，提前说明
    if opts["want_best"] and not has_cookies:
        safe_print("  提示：你加了 --4k，但没有 cookies.txt，4K 依然拿不到，")
        safe_print("        脚本仍会按 1080P 下载。")

    safe_print("")
    safe_print("  +----------------------------------------------------------+")
    safe_print("  |      拾影 · B 站 / 抖音视频下载器  -  1080P 自动合并 mp4     |")
    safe_print("  +----------------------------------------------------------+")
    safe_print(f"  下载目录 : {outdir}")
    safe_print(f"  画质策略 : B站 {'最高画质（需 cookies）' if opts['want_best'] else '1080P H.264（免费最优）'} / 抖音 1080P 无水印")
    if opts["section"]:
        s, e = opts["section"]
        safe_print(f"  片段范围 : {fmt_clock(s)} - {fmt_clock(e)}（只下载这一段）")
    else:
        safe_print("  片段范围 : 完整视频（要裁剪可加 --section 1:15:00-1:20:00）")
    safe_print(f"  cookies  : {'已检测到，可解锁 B 站会员画质' if has_cookies else '无（仅影响 B 站 4K/60帧）'}")
    safe_print(f"  网络     : {('走代理 ' + PROXY) if PROXY else '直连（国内站，速度最快）'}")
    safe_print("")
    safe_print("  粘贴 B 站 / 抖音链接后按回车即可；抖音可整段粘贴 App 分享文案。")
    safe_print("  支持一次贴多条（用空格隔开）。输入 q 退出。")
    safe_print("")

    # 命令行里直接带了链接：先处理它们，再进交互
    pending = list(opts["urls"])
    total_ok = total_fail = 0

    while True:
        if pending:
            raw = pending.pop(0)
        else:
            try:
                raw = input("  链接 > ")
            except (EOFError, KeyboardInterrupt):
                safe_print("")
                break

        raw = raw.strip()
        if not raw:
            continue
        if raw.lower() in ("q", "quit", "exit", "退出"):
            break

        # 先从整段输入里抠出所有 http(s) 链接（抖音分享文案里链接前后常带文字）
        candidates = douyin_dl.extract_urls(raw)
        if not candidates:
            # 没找到链接就按旧逻辑按空白/逗号切开，兼容直接贴 BV 号之类的情况
            candidates = [make_html_url(u) for u in re.split(r"[\s,，]+", raw) if u.strip()]

        for url in candidates:
            if douyin_dl.is_douyin_url(url):
                ok, _ = download_douyin(url, outdir, section=opts["section"])
            elif re.search(r"(bilibili\.com|b23\.tv|bili2233\.cn)", url, re.I):
                ok, _ = download_one(url, outdir, cookies_file, opts["want_best"], section=opts["section"])
            else:
                safe_print(f"  [跳过] 不像 B 站或抖音链接：{url}")
                continue
            if ok:
                total_ok += 1
            else:
                total_fail += 1

    # ---- 收尾汇总 ----
    safe_print("")
    safe_print("=" * 62)
    safe_print(f"  本次共完成 {total_ok} 条，失败 {total_fail} 条。")
    if total_ok:
        safe_print(f"  文件都在：{outdir}")
    safe_print("=" * 62)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        safe_print("")
        safe_print("  已退出。")
