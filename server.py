# -*- coding: utf-8 -*-
"""
拾影 · B站 / 抖音视频下载器 —— 本地服务端
=========================================

它是什么：
    一个只监听本机 127.0.0.1:8737 的小 HTTP 服务，给前端网页提供 JSON 接口，
    同时负责把 yt-dlp 的下载任务排成队列跑完。

为什么不直接用 Python 的 GUI 库：
    要做出"高级"的观感，HTML/CSS 的表现力远好于 tkinter；
    而且浏览器可以用 --app 模式打开成独立窗口（没有地址栏/标签页），
    看起来就是一个原生应用。

接口一览：
    GET  /               前端页面
    GET  /api/state      当前所有任务 + 下载目录 + cookies 状态
    POST /api/parse      解析链接（标题、UP主、分P清单）
    POST /api/jobs       创建下载任务（kind=video 下载视频 / kind=mp3 提取音频转 MP3）
    POST /api/mp3-local  上传本地视频文件并转为 MP3（请求体是文件原始字节）
    POST /api/mp3-from-job 把队列里已下载完成的视频直接转 MP3（不用再拖文件）
    POST /api/dir/set    切换下载目录（写入 config.json，下次启动继续生效）
    POST /api/dir/pick   弹出系统「选择文件夹」对话框，返回选中的路径
    POST /api/open       打开下载目录（资源管理器）；传 path 则打开指定文件/文件夹
    POST /api/clear      清除已结束的任务
    POST /api/exit       退出服务

任务状态机：
    queued -> downloading -> merging -> done
                                    -> skipped（文件已存在，未产生新文件）
                                    -> error
"""

import http.server
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from urllib.parse import unquote, urlparse

# ------------------------------------------------------------
# 让服务端能直接 import 之前的命令行版主程序，复用探测/命名/桌面路径等逻辑
# ------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import bili_dl as core  # noqa: E402
import douyin_dl  # noqa: E402
import mp3_convert  # noqa: E402

HOST = "127.0.0.1"
PORT = 8737
WEB_INDEX = os.path.join(BASE_DIR, "web", "index.html")
# 图标：icon.svg 给页面顶栏和浏览器标签用；app.ico 是多尺寸 ico（网页 /favicon.ico 也用它）
WEB_ICON = os.path.join(BASE_DIR, "web", "icon.svg")
APP_ICON = os.path.join(BASE_DIR, "app.ico")
COOKIES_FILE = os.path.join(BASE_DIR, "cookies.txt")
# 用户配置（目前只存下载目录）：切换目录后写在这里，下次启动继续生效
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")


def _load_config():
    """读 config.json；文件不存在或内容损坏都当成空配置，绝不影响启动。"""
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_config(data):
    """原子写 config.json：先写临时文件再替换，避免写一半时断电把配置弄坏。"""
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)


# 下载目录优先级：环境变量 BILI_OUTDIR（自动化测试用）> config.json 记住的目录 > 桌面
OUTDIR = (os.environ.get("BILI_OUTDIR")
          or (_load_config().get("outdir") or "").strip()
          or core.desktop_dir())

# ------------------------------------------------------------
# 任务存储（内存里，进程退出即清空）
# ------------------------------------------------------------
JOBS = {}          # job_id -> dict
JOB_ORDER = []     # 按创建顺序记住 id，前端就按这个顺序显示
LOCK = threading.Lock()
TASK_QUEUE = queue.Queue()   # 下载任务排队，由单个工作线程串行执行

# 进度行前缀，配合 yt-dlp 的 --progress-template 使用
PROGRESS_PREFIX = "@P@"


def cookies_ready():
    """是否放了 cookies.txt（有它才能取会员画质）。"""
    return os.path.isfile(COOKIES_FILE)


def job_public(job):
    """给前端看的任务字段（去掉内部字段，补上易读的大小）。"""
    return {
        "id": job["id"],
        "kind": job.get("kind", "video"),   # video=下载视频 / mp3=转 MP3
        "url": job["url"],
        "title": job["title"],
        "items": job["items"],
        "status": job["status"],
        "progress": round(job["progress"], 1),
        "speed": job["speed"],
        "eta": job["eta"],
        "phase": job["phase"],
        "filename": job["filename"],
        # 完成后的文件绝对路径（切换过下载目录也能准确定位旧任务的文件）
        "path": job.get("path", ""),
        "size": job["size"],
        "size_text": core.human_size(job["size"]) if job["size"] else "",
        "error": job["error"],
        "start_sec": job.get("start_sec"),
        "end_sec": job.get("end_sec"),
        "created": job["created"],
    }


def update_job(jid, **fields):
    """线程安全地改任务字段。"""
    with LOCK:
        job = JOBS.get(jid)
        if job is None:
            return
        job.update(fields)


# ------------------------------------------------------------
# 一、解析链接
# ------------------------------------------------------------

def api_parse(payload):
    """POST /api/parse：探测视频信息，返回给前端渲染解析卡片（支持 B 站与抖音）。"""
    url = (payload.get("url") or "").strip().strip('"').strip("'")
    if not url:
        return {"ok": False, "error": "先粘贴一个 B 站或抖音链接"}

    # ---- 抖音分支：支持整段分享文案 ----
    if douyin_dl.is_douyin_url(url) or "douyin.com" in url.lower():
        info = douyin_dl.probe(url)
        if "__error__" in info:
            return {"ok": False, "error": info["__error__"]}
        return {
            "ok": True,
            "data": {
                # 返回规范化的视频页地址，创建任务时服务端会重新解析一次拿最新直链
                "url": info["page_url"],
                "title": info.get("title") or "（无标题）",
                "uploader": info.get("uploader") or "抖音用户",
                "duration": core.fmt_duration(info.get("duration")) if info.get("duration") else "",
                "duration_sec": info.get("duration") or None,
                "is_playlist": False,
                "parts": [],
                "cookies": cookies_ready(),
                "platform": "douyin",
            },
        }

    if not re.search(r"(bilibili\.com|b23\.tv|bili2233\.cn)", url, re.I):
        return {"ok": False, "error": "这看起来不是 B 站或抖音链接"}

    info = core.probe(url)
    if "__error__" in info:
        return {"ok": False, "error": core.extract_error(info["__error__"])}

    # 多P视频补全分P标题（数量少时才会深挖，见 bili_dl.enrich_playlist）
    info = core.enrich_playlist(info, url)

    main_title = info.get("title") or "（无标题）"
    entries = info.get("entries") or []
    parts = []
    if len(entries) > 1:
        for idx, entry in enumerate(entries, start=1):
            entry = entry or {}
            parts.append({
                "index": idx,
                "title": core.short_part_title(entry.get("title"), main_title) or f"第{idx}P",
                "duration": core.fmt_duration(entry.get("duration")) if entry.get("duration") else "",
            })

    return {
        "ok": True,
        "data": {
            "url": url,
            "title": main_title,
            "uploader": info.get("uploader") or info.get("channel") or "未知UP主",
            "duration": core.fmt_duration(info.get("duration")) if info.get("duration") else "",
            "duration_sec": info.get("duration") or None,
            "is_playlist": len(parts) > 1,
            "parts": parts,
            "cookies": cookies_ready(),
            "platform": "bilibili",
        },
    }


# ------------------------------------------------------------
# 二、下载任务
# ------------------------------------------------------------

def api_create_job(payload):
    """POST /api/jobs：创建一个下载任务并扔进队列。"""
    url = (payload.get("url") or "").strip()
    if not url:
        return {"ok": False, "error": "缺少链接"}

    items = payload.get("items")           # 例如 "2"（分P序号），单P视频传 None
    title = payload.get("title") or "视频"
    best = bool(payload.get("best"))
    platform = payload.get("platform") or ("douyin" if douyin_dl.is_douyin_url(url) else "bilibili")
    # kind: video=下载视频（默认），mp3=只提取音频并转成 MP3
    kind = (payload.get("kind") or "video").strip().lower()
    if kind not in ("video", "mp3"):
        return {"ok": False, "error": "不支持的转换类型"}
    if kind == "mp3" and not title.endswith(" · MP3"):
        title += " · MP3"    # 在队列卡片上直接标明这是转 MP3 的任务

    # 片段下载：开始 / 结束时间（秒），两者要么都传，要么都不传
    raw_start = payload.get("start_sec")
    raw_end = payload.get("end_sec")
    start_sec = end_sec = None
    if raw_start not in (None, "") or raw_end not in (None, ""):
        if raw_start in (None, "") or raw_end in (None, ""):
            return {"ok": False, "error": "片段下载需要同时提供开始时间和结束时间"}
        try:
            start_sec = float(raw_start)
            end_sec = float(raw_end)
        except (TypeError, ValueError):
            return {"ok": False, "error": "片段时间的格式不对"}
        if start_sec < 0 or end_sec <= start_sec:
            return {"ok": False, "error": "片段结束时间必须晚于开始时间"}

    jid = uuid.uuid4().hex[:10]
    job = {
        "id": jid,
        "url": url,
        "kind": kind,
        "platform": platform,
        "items": str(items) if items not in (None, "") else "",
        "title": title,
        "best": best,
        "start_sec": start_sec,
        "end_sec": end_sec,
        "status": "queued",     # queued / downloading / merging / done / skipped / error
        "progress": 0.0,
        "speed": "",
        "eta": "",
        "phase": "排队中",
        "filename": "",
        "path": "",             # 完成后的文件绝对路径
        "size": 0,
        "error": "",
        "created": time.time(),
    }
    with LOCK:
        JOBS[jid] = job
        JOB_ORDER.append(jid)
    TASK_QUEUE.put(jid)
    return {"ok": True, "id": jid}


def build_job_cmd(job):
    """
    给单个分P拼 yt-dlp 命令。

    和命令行版的主要区别：
      --progress-template 让 yt-dlp 用我们指定的格式输出进度（@P@ 开头），
      前端轮询时就能直接拿到 百分比 / 速度 / 剩余时间，而不必去啃它的进度条文本。
    """
    if job["best"]:
        fmt = "bestvideo+bestaudio/best"
    else:
        # 免费档最优：1080P 以内的 H.264（Windows 播放器兼容性最好）
        fmt = (
            "bestvideo[height<=1080][vcodec^=avc1]+bestaudio"
            "/best[height<=1080]"
            "/bestvideo+bestaudio/best"
        )

    cmd = core.base_cmd() + [
        "--newline",
        "--progress-template",
        "download:" + PROGRESS_PREFIX
        + "%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
        "-f", fmt,
        "--merge-output-format", "mp4",
        "--windows-filenames",
        "--no-overwrites",
    ]
    # 片段下载：标题后追加安全标签，完整版与片段版各自独立不覆盖
    suffix = ""
    if job.get("start_sec") is not None and job.get("end_sec") is not None:
        suffix = core.section_tag(job["start_sec"], job["end_sec"])
    cmd += ["-o", os.path.join(OUTDIR, "%(title)s" + suffix + ".%(ext)s")]
    # 只有探测到 ffmpeg 目录才传 --ffmpeg-location；否则让 yt-dlp 自己从 PATH 找
    if core.FFMPEG_DIR:
        cmd += ["--ffmpeg-location", core.FFMPEG_DIR]
    if job.get("start_sec") is not None and job.get("end_sec") is not None:
        # --download-sections 让 yt-dlp 用 ffmpeg 只拉取指定区间，不用先下完整视频
        cmd += [
            "--download-sections",
            f"*{core.yt_timestamp(job['start_sec'])}-{core.yt_timestamp(job['end_sec'])}",
        ]
    if job["items"]:
        cmd += ["--playlist-items", job["items"]]
    if cookies_ready():
        cmd += ["--cookies", COOKIES_FILE]
    cmd.append(job["url"])
    return cmd


def parse_progress_line(line):
    """解析 @P@百分比|速度|剩余 这一行，返回 (percent, speed, eta)。"""
    body = line[len(PROGRESS_PREFIX):]
    pieces = (body.split("|") + ["", "", ""])[:3]
    percent = None
    try:
        percent = float(pieces[0].strip().rstrip("%"))
    except (ValueError, AttributeError):
        pass
    speed = pieces[1].strip()
    eta = pieces[2].strip()
    if speed.lower() in ("unknown", "n/a"):
        speed = ""
    if eta.lower() in ("unknown", "n/a"):
        eta = ""
    return percent, speed, eta


def run_douyin_job(jid, job):
    """
    执行抖音下载任务：
    1. 重新解析一次链接拿最新播放直链（分享页里的地址有有效期）；
    2. 调 douyin_dl.download 边下边报进度；
    3. 把结果写回任务状态。
    """
    update_job(jid, status="downloading", phase="解析中", progress=0.0)

    info = douyin_dl.probe(job["url"])
    if "__error__" in info:
        update_job(jid, status="error", phase="失败", error=info["__error__"], speed="", eta="")
        return

    section = None
    if job.get("start_sec") is not None and job.get("end_sec") is not None:
        section = (job["start_sec"], job["end_sec"])
    phase_text = "裁剪片段" if section else "下载视频"

    def on_progress(pct, speed, eta):
        update_job(jid, phase=phase_text, progress=max(0.0, min(100.0, pct)), speed=speed, eta=eta)

    out = douyin_dl.download(
        info, OUTDIR, progress_cb=on_progress,
        section=section, ffmpeg_dir=core.FFMPEG_DIR,
    )
    status = out.get("status")

    if status == "done":
        update_job(
            jid,
            status="done",
            progress=100.0,
            phase="已完成",
            filename=out.get("filename", ""),
            path=os.path.join(OUTDIR, out.get("filename", "")) if out.get("filename") else "",
            size=out.get("size", 0),
            speed="",
            eta="",
        )
    elif status == "skipped":
        update_job(
            jid,
            status="skipped",
            phase="已跳过",
            filename=out.get("filename", ""),
            path=os.path.join(OUTDIR, out.get("filename", "")) if out.get("filename") else "",
            size=out.get("size", 0),
            speed="",
            eta="",
        )
    else:
        update_job(
            jid,
            status="error",
            phase="失败",
            error=out.get("error") or "下载失败",
            speed="",
            eta="",
        )


def run_job(jid):
    """工作线程里真正执行一个下载任务。"""
    with LOCK:
        job = dict(JOBS.get(jid) or {})
    if not job:
        return

    # 转 MP3 任务：按来源分三条路（本地文件 / 抖音 / B 站）
    if job.get("kind") == "mp3":
        if job.get("platform") == "local":
            run_local_mp3_job(jid, job)
        elif job.get("platform") == "douyin":
            run_douyin_mp3_job(jid, job)
        else:
            run_bili_mp3_job(jid, job)
        return

    # 抖音走独立分支：不经过 yt-dlp，直接请求分享页拿无水印直链再流式下载
    if job.get("platform") == "douyin":
        run_douyin_job(jid, job)
        return

    has_section = job.get("start_sec") is not None and job.get("end_sec") is not None
    update_job(jid, status="downloading", phase="下载片段" if has_section else "准备中", progress=0.0)

    # 下载前给下载目录拍快照：完成后靠差集判断这次新增了哪个文件
    before = core.snapshot_videos(OUTDIR)
    cmd = build_job_cmd(job)
    err_line = ""

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except Exception as exc:  # 连进程都起不来（比如 python 环境被删）
        update_job(jid, status="error", error=f"启动下载器失败：{exc}", phase="")
        return

    # 逐行读输出：进度行喂给前端，错误行记下来
    for raw in iter(proc.stdout.readline, b""):
        line = core.decode_output(raw).strip()
        if not line:
            continue

        if line.startswith(PROGRESS_PREFIX):
            percent, speed, eta = parse_progress_line(line)
            fields = {"speed": speed, "eta": eta}
            if percent is not None:
                fields["progress"] = max(0.0, min(100.0, percent))
            update_job(jid, **fields)
            continue

        if "Destination:" in line:
            if has_section:
                # 分段下载时 yt-dlp 走 ffmpeg 下载器，阶段统一显示"下载片段"
                update_job(jid, phase="下载片段")
            else:
                # 目标文件名里带 .m4a 的是音轨流，其余（.fXXXX.mp4）是视频流
                phase = "下载音轨" if line.lower().endswith(".m4a") else "下载视频"
                update_job(jid, phase=phase)
        elif "[Merger]" in line:
            update_job(jid, status="merging", phase="合并音视频", progress=100.0)
        elif line.upper().startswith("ERROR:"):
            err_line = line[6:].strip()
        elif "premium member" in line:
            # 会员画质缺失的提示：不算错误，只在进度阶段旁注一下
            pass

    rc = proc.wait()

    # 比对下载前后的文件，确认到底有没有产生新文件
    after = core.snapshot_videos(OUTDIR)
    new_files = sorted(name for name in after if name not in before)

    if new_files:
        name = new_files[0]
        update_job(
            jid,
            status="done",
            progress=100.0,
            phase="已完成",
            filename=name,
            path=os.path.join(OUTDIR, name),
            size=after.get(name, 0),
            speed="",
            eta="",
        )
    elif rc == 0:
        # 正常退出但没有新文件：同名文件已存在，yt-dlp 按 --no-overwrites 跳过了
        update_job(jid, status="skipped", phase="已跳过", speed="", eta="")
    else:
        update_job(
            jid,
            status="error",
            phase="失败",
            error=err_line or f"下载器返回错误码 {rc}",
            speed="",
            eta="",
        )


# ------------------------------------------------------------
# 二·五、视频转 MP3
# ------------------------------------------------------------

def snapshot_mp3(directory):
    """给目录里的 .mp3 文件拍快照（名字 -> 大小），用来判断这次转换到底产出了什么。"""
    snap = {}
    try:
        for name in os.listdir(directory):
            if name.lower().endswith(".mp3"):
                try:
                    snap[name] = os.path.getsize(os.path.join(directory, name))
                except OSError:
                    continue
    except OSError:
        pass
    return snap


def build_mp3_cmd(job):
    """
    给 B 站视频拼「直接转 MP3」的 yt-dlp 命令。

    关键参数：
      -f bestaudio/best     只取音频流，不下载视频画面，省带宽也快
      -x --audio-format mp3 下载完交给 ffmpeg 抽取并转码为 MP3
      --audio-quality 0     最高音质（VBR 约 245kbps）
      --download-sections   选了片段时只拉取该区间，再转成 MP3
    """
    cmd = core.base_cmd() + [
        "--newline",
        "--progress-template",
        "download:" + PROGRESS_PREFIX
        + "%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
        "-f", "bestaudio/best",
        "-x",
        "--audio-format", "mp3",
        "--audio-quality", "0",
        "--windows-filenames",
        "--no-overwrites",
    ]
    suffix = ""
    if job.get("start_sec") is not None and job.get("end_sec") is not None:
        suffix = core.section_tag(job["start_sec"], job["end_sec"])
    cmd += ["-o", os.path.join(OUTDIR, "%(title)s" + suffix + ".%(ext)s")]
    if core.FFMPEG_DIR:
        cmd += ["--ffmpeg-location", core.FFMPEG_DIR]
    if job.get("start_sec") is not None and job.get("end_sec") is not None:
        cmd += [
            "--download-sections",
            f"*{core.yt_timestamp(job['start_sec'])}-{core.yt_timestamp(job['end_sec'])}",
        ]
    if job.get("items"):
        cmd += ["--playlist-items", job["items"]]
    if cookies_ready():
        cmd += ["--cookies", COOKIES_FILE]
    cmd.append(job["url"])
    return cmd


def run_bili_mp3_job(jid, job):
    """B 站转 MP3：yt-dlp 只下音频并直接转成 mp3。"""
    has_section = job.get("start_sec") is not None and job.get("end_sec") is not None
    update_job(jid, status="downloading", phase="下载音频", progress=0.0)

    before = snapshot_mp3(OUTDIR)
    cmd = build_mp3_cmd(job)
    err_line = ""

    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception as exc:
        update_job(jid, status="error", phase="失败", error=f"启动下载器失败：{exc}")
        return

    for raw in iter(proc.stdout.readline, b""):
        line = core.decode_output(raw).strip()
        if not line:
            continue
        if line.startswith(PROGRESS_PREFIX):
            percent, speed, eta = parse_progress_line(line)
            fields = {"speed": speed, "eta": eta}
            if percent is not None:
                fields["progress"] = max(0.0, min(100.0, percent))
            update_job(jid, **fields)
        elif "Destination:" in line:
            update_job(jid, phase="下载音频")
        elif "[ExtractAudio]" in line:
            # 下载完开始调用 ffmpeg 转码；前端对 mp3 任务把 merging 显示为「转换中」
            update_job(jid, status="merging", phase="转换为 MP3", progress=100.0, speed="", eta="")
        elif line.upper().startswith("ERROR:"):
            err_line = line[6:].strip()

    rc = proc.wait()
    after = snapshot_mp3(OUTDIR)
    new_files = sorted(name for name in after if name not in before)

    if new_files:
        name = new_files[0]
        update_job(jid, status="done", progress=100.0, phase="已完成",
                   filename=name, path=os.path.join(OUTDIR, name),
                   size=after.get(name, 0), speed="", eta="")
    elif rc == 0:
        # 正常退出但没有新文件：同名 mp3 已存在，yt-dlp 按 --no-overwrites 跳过了
        update_job(jid, status="skipped", phase="已跳过", speed="", eta="")
    else:
        update_job(jid, status="error", phase="失败",
                   error=err_line or f"转换器返回错误码 {rc}", speed="", eta="")


def run_douyin_mp3_job(jid, job):
    """
    抖音转 MP3：
    1. 抖音直链需要特定请求头，交给 douyin_dl 先把视频（或选定片段）下到临时目录；
    2. 再用 ffmpeg 抽音轨转成 MP3 放到下载目录；
    3. 无论成功失败都清理临时目录。
    进度分配：下载占 0~60%，转码占 60~100%。
    """
    update_job(jid, status="downloading", phase="解析中", progress=0.0)
    info = douyin_dl.probe(job["url"])
    if "__error__" in info:
        update_job(jid, status="error", phase="失败", error=info["__error__"], speed="", eta="")
        return

    section = None
    if job.get("start_sec") is not None and job.get("end_sec") is not None:
        section = (job["start_sec"], job["end_sec"])

    tmpdir = tempfile.mkdtemp(prefix="shiying_dy_")
    try:
        def on_dl(pct, speed, eta):
            update_job(jid, status="downloading", phase="下载音频",
                       progress=max(0.0, min(100.0, pct)) * 0.6, speed=speed, eta=eta)

        out = douyin_dl.download(info, tmpdir, progress_cb=on_dl,
                                 section=section, ffmpeg_dir=core.FFMPEG_DIR)
        if out.get("status") != "done":
            update_job(jid, status="error", phase="失败",
                       error=out.get("error") or "下载音频失败", speed="", eta="")
            return

        src_name = out.get("filename", "")
        src_path = os.path.join(tmpdir, src_name)
        # 文件名：把 .mp4 换成 .mp3（片段后缀 [片段 ...] 会原样保留）
        stem = src_name[:-4] if src_name.lower().endswith(".mp4") else os.path.splitext(src_name)[0]
        mp3_name = stem + ".mp3"
        dst = os.path.join(OUTDIR, mp3_name)

        if os.path.isfile(dst):
            update_job(jid, status="skipped", phase="已跳过", filename=mp3_name,
                       path=dst, size=os.path.getsize(dst), speed="", eta="")
            return

        update_job(jid, status="downloading", phase="转换为 MP3", progress=60.0, speed="", eta="")

        def on_conv(pct, speed, eta):
            update_job(jid, status="downloading", phase="转换为 MP3",
                       progress=60.0 + max(0.0, min(100.0, pct)) * 0.4, speed=speed, eta="")

        res = mp3_convert.extract_audio(src_path, dst, progress_cb=on_conv, ffmpeg_dir=core.FFMPEG_DIR)
        if res.get("status") == "done":
            update_job(jid, status="done", progress=100.0, phase="已完成",
                       filename=mp3_name, path=dst, size=res.get("size", 0), speed="", eta="")
        else:
            update_job(jid, status="error", phase="失败",
                       error=res.get("error") or "转换为 MP3 失败", speed="", eta="")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def run_local_mp3_job(jid, job):
    """本地视频转 MP3：源文件是用户上传到临时目录的文件，转完清理掉。"""
    src = job.get("local_path") or ""
    name = os.path.basename(src)
    stem = os.path.splitext(name)[0]
    out_name = stem + ".mp3"
    dst = os.path.join(OUTDIR, out_name)
    try:
        update_job(jid, status="downloading", phase="转换为 MP3", progress=0.0)

        if os.path.isfile(dst):
            update_job(jid, status="skipped", phase="已跳过", filename=out_name,
                       path=dst, size=os.path.getsize(dst), speed="", eta="")
            return

        def on_conv(pct, speed, eta):
            update_job(jid, status="downloading", phase="转换为 MP3",
                       progress=max(0.0, min(100.0, pct)), speed=speed, eta="")

        res = mp3_convert.extract_audio(src, dst, progress_cb=on_conv, ffmpeg_dir=core.FFMPEG_DIR)
        if res.get("status") == "done":
            update_job(jid, status="done", progress=100.0, phase="已完成",
                       filename=out_name, path=dst, size=res.get("size", 0), speed="", eta="")
        else:
            update_job(jid, status="error", phase="失败",
                       error=res.get("error") or "转换为 MP3 失败", speed="", eta="")
    finally:
        # 上传的临时目录用完就删，不在磁盘上留副本
        tmpdir = job.get("local_dir") or ""
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)


def create_local_mp3_job(filename, local_path, local_dir):
    """给上传好的本地文件创建一个转 MP3 任务并放进队列。"""
    jid = uuid.uuid4().hex[:10]
    job = {
        "id": jid,
        "url": "",
        "kind": "mp3",
        "platform": "local",
        "items": "",
        "title": f"{os.path.splitext(filename)[0]} → MP3",
        "best": False,
        "start_sec": None,
        "end_sec": None,
        "local_path": local_path,
        "local_dir": local_dir,
        "status": "queued",
        "progress": 0.0,
        "speed": "",
        "eta": "",
        "phase": "排队中",
        "filename": "",
        "path": "",
        "size": 0,
        "error": "",
        "created": time.time(),
    }
    with LOCK:
        JOBS[jid] = job
        JOB_ORDER.append(jid)
    TASK_QUEUE.put(jid)
    return jid


def worker_loop():
    """单线程串行消费队列：同一时间只跑一个下载，避免抢带宽和文件冲突。"""
    while True:
        jid = TASK_QUEUE.get()
        try:
            run_job(jid)
        except Exception as exc:  # 兜底，工作线程绝不能死
            update_job(jid, status="error", phase="失败", error=str(exc))


# ------------------------------------------------------------
# 三、其他接口
# ------------------------------------------------------------

def api_clear():
    """清掉已结束的任务（done / skipped / error）。"""
    with LOCK:
        keep = [jid for jid in JOB_ORDER
                if JOBS.get(jid, {}).get("status") not in ("done", "skipped", "error")]
        for jid in list(JOB_ORDER):
            if jid not in keep:
                JOBS.pop(jid, None)
        JOB_ORDER[:] = keep
    return {"ok": True}


def api_open_folder(payload=None):
    """
    在资源管理器里打开下载目录。
    传了 path 时：是文件就打开所在文件夹并选中它，是文件夹就打开它。
    """
    target = ((payload or {}).get("path") or "").strip()
    try:
        if target and os.path.isfile(target):
            # explorer 的 /select 参数会让资源管理器打开文件夹并高亮该文件
            subprocess.Popen(["explorer", "/select,", target])
            return {"ok": True}
        folder = target if target and os.path.isdir(target) else OUTDIR
        os.makedirs(folder, exist_ok=True)
        os.startfile(folder)  # Windows 专用：等同于双击文件夹
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# 文件夹选择框辅助脚本：单独起一个子进程跑 tkinter，弹窗不会阻塞 HTTP 线程
PICK_HELPER = os.path.join(BASE_DIR, "pick_dir.py")


def has_active_jobs():
    """队列里是否还有没结束的任务。"""
    with LOCK:
        return any(JOBS.get(jid, {}).get("status") in ("queued", "downloading", "merging")
                   for jid in JOB_ORDER)


def api_set_dir(payload):
    """
    POST /api/dir/set：切换下载目录。
    切之前先把目录建好、试写一个探测文件确认能写；成功后写进 config.json 记住。
    """
    global OUTDIR
    # 用户可能把带引号的路径直接粘进来（复制自资源管理器地址栏），先去掉首尾引号
    raw = (payload.get("dir") or "").strip().strip('"').strip("'")
    if not raw:
        return {"ok": False, "error": "目录不能为空"}
    # 支持 %USERPROFILE% 这类环境变量和 ~
    path = os.path.normpath(os.path.expandvars(os.path.expanduser(raw)))
    if not os.path.isabs(path):
        return {"ok": False, "error": "请输入完整路径，例如 D:\\Videos"}
    if os.path.exists(path) and not os.path.isdir(path):
        return {"ok": False, "error": "这个路径是一个文件，不是文件夹"}
    # 有任务在跑时不让切：同一任务里前后会读写 OUTDIR，中途换目录会判断错文件
    if has_active_jobs():
        return {"ok": False, "error": "还有任务在进行中，等队列跑完再切换目录"}
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "error": f"无法创建文件夹：{exc}"}
    # 有些目录虽然存在但当前用户没有写权限，真写一个探测文件验证一下
    probe = os.path.join(path, f".shiying_write_test_{uuid.uuid4().hex[:6]}")
    try:
        with open(probe, "wb") as f:
            f.write(b"ok")
        os.remove(probe)
    except OSError as exc:
        return {"ok": False, "error": f"这个文件夹不可写：{exc}"}

    with LOCK:
        OUTDIR = path
    # 环境变量指定的目录（测试场景）不写配置文件，避免测试污染真实设置
    if not os.environ.get("BILI_OUTDIR"):
        cfg = _load_config()
        cfg["outdir"] = path
        try:
            _save_config(cfg)
        except OSError:
            pass  # 配置写不进去不影响这次使用，只是下次启动回到默认
    return {"ok": True, "dir": path}


def api_pick_dir():
    """POST /api/dir/pick：弹出系统「选择文件夹」对话框，返回选中的路径（取消则 cancelled）。"""
    try:
        proc = subprocess.run(
            [sys.executable, PICK_HELPER, OUTDIR],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:
        return {"ok": False, "error": f"打开选择框失败：{exc}"}
    text = proc.stdout.decode("utf-8", "replace").strip()
    if text.startswith("__ERR__"):
        return {"ok": False, "error": "系统文件夹选择框不可用：" + text[7:].strip()}
    if not text:
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
            return {"ok": False, "error": "选择框打开失败：" + (err[-1] if err else f"退出码 {proc.returncode}")}
        return {"ok": True, "cancelled": True}   # 用户点了取消
    return {"ok": True, "dir": os.path.normpath(text.splitlines()[-1].strip())}


def api_mp3_from_job(payload):
    """
    POST /api/mp3-from-job：把已下载完成的视频直接加入「转 MP3」队列。
    直接复用磁盘上已下载的原视频，不用重新下载，也不用用户去找文件拖进来。
    """
    jid = (payload.get("id") or "").strip()
    with LOCK:
        job = dict(JOBS.get(jid) or {})
    if not job:
        return {"ok": False, "error": "任务不存在"}
    if job.get("kind") == "mp3":
        return {"ok": False, "error": "这个任务本身就是 MP3"}
    if job.get("status") not in ("done", "skipped"):
        return {"ok": False, "error": "视频还没下载完成"}

    # 优先用任务记录的绝对路径；老任务没记 path 时退回到「当前下载目录 + 文件名」
    src = job.get("path") or ""
    if not (src and os.path.isfile(src)):
        name = job.get("filename") or ""
        cand = os.path.join(OUTDIR, name) if name else ""
        src = cand if cand and os.path.isfile(cand) else ""
    if not src:
        return {"ok": False, "error": "原视频文件不在了（可能已被移动或删除）"}

    # 同一个文件已经在转换队列里（或刚转完）就直接复用，避免连点两下建出重复任务
    with LOCK:
        for other_id in JOB_ORDER:
            other = JOBS.get(other_id) or {}
            if (other.get("kind") == "mp3" and other.get("platform") == "local"
                    and other.get("local_path") == src
                    and other.get("status") in ("queued", "downloading", "merging")):
                return {"ok": True, "id": other_id, "reused": True}

    # local_dir 传空字符串：run_local_mp3_job 收尾时只删非空的 local_dir，不会动原视频
    new_id = create_local_mp3_job(os.path.basename(src), src, "")
    return {"ok": True, "id": new_id}


# ------------------------------------------------------------
# 四、HTTP 服务
# ------------------------------------------------------------

class Handler(http.server.BaseHTTPRequestHandler):
    # 关掉默认的访问日志（pythonw 下没地方看，也没必要）
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # 禁止缓存：否则轮询拿到旧数据
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code=200):
        self._send(code, json.dumps(data, ensure_ascii=False))

    # ---------- GET ----------
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            try:
                with open(WEB_INDEX, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except OSError:
                self._send(500, "missing web/index.html", "text/plain; charset=utf-8")
            return

        # 矢量图标（页面顶栏品牌图标 + 浏览器标签页图标）
        if path == "/icon.svg":
            try:
                with open(WEB_ICON, "rb") as f:
                    self._send(200, f.read(), "image/svg+xml")
            except OSError:
                self._send(404, "missing web/icon.svg", "text/plain; charset=utf-8")
            return

        # 浏览器默认会来要 /favicon.ico，直接给多尺寸 ico
        if path == "/favicon.ico":
            try:
                with open(APP_ICON, "rb") as f:
                    self._send(200, f.read(), "image/x-icon")
            except OSError:
                self._send(404, "missing app.ico", "text/plain; charset=utf-8")
            return

        if path == "/api/state":
            with LOCK:
                jobs = [job_public(JOBS[jid]) for jid in JOB_ORDER if jid in JOBS]
            self._json({
                "ok": True,
                "jobs": jobs,
                "dir": OUTDIR,
                "cookies": cookies_ready(),
                "active": any(j["status"] in ("queued", "downloading", "merging") for j in jobs),
            })
            return

        self._json({"ok": False, "error": "not found"}, 404)

    # ---------- POST ----------
    def _handle_local_mp3(self):
        """
        接收本地视频上传（请求体是文件原始字节，文件名放在 X-File-Name 头里），
        边收边写入临时目录；收完立刻建一个转 MP3 任务，前端照常轮询任务状态。
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._json({"ok": False, "error": "没有收到文件内容"})
            return
        if length > 20 * 1024 * 1024 * 1024:
            self._json({"ok": False, "error": "文件太大（上限 20GB）"})
            return

        # 从请求头取文件名（前端用 encodeURIComponent 编码，这里解回中文）
        raw_name = unquote(self.headers.get("X-File-Name") or "").strip().strip('"')
        # 只保留文件名本身，去掉任何路径成分和非法字符
        filename = os.path.basename(raw_name.replace("\\", "/")).strip()
        filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename) or "video.mp4"
        if len(filename) > 120:
            stem, ext = os.path.splitext(filename)
            filename = stem[:100] + ext

        tmpdir = tempfile.mkdtemp(prefix="shiying_up_")
        local_path = os.path.join(tmpdir, filename)
        remaining = length
        try:
            with open(local_path, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
        except Exception as exc:
            shutil.rmtree(tmpdir, ignore_errors=True)
            self._json({"ok": False, "error": f"接收文件失败：{exc}"})
            return

        if remaining > 0:
            # 浏览器中途断开 / 网络中断，传了一半的文件不能拿去转码
            shutil.rmtree(tmpdir, ignore_errors=True)
            self._json({"ok": False, "error": "上传中断，文件不完整"})
            return

        try:
            os.makedirs(OUTDIR, exist_ok=True)
        except OSError:
            pass
        jid = create_local_mp3_job(filename, local_path, tmpdir)
        self._json({"ok": True, "id": jid})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/mp3-local":
            self._handle_local_mp3()
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            self._json({"ok": False, "error": "请求格式不对"}, 400)
            return

        if path == "/api/parse":
            self._json(api_parse(payload))
        elif path == "/api/jobs":
            self._json(api_create_job(payload))
        elif path == "/api/open":
            self._json(api_open_folder(payload))
        elif path == "/api/dir/set":
            self._json(api_set_dir(payload))
        elif path == "/api/dir/pick":
            self._json(api_pick_dir())
        elif path == "/api/mp3-from-job":
            self._json(api_mp3_from_job(payload))
        elif path == "/api/clear":
            self._json(api_clear())
        elif path == "/api/exit":
            self._json({"ok": True})
            # 稍微延迟一下再停机，保证响应先写回去
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._json({"ok": False, "error": "not found"}, 404)


# ------------------------------------------------------------
# 五、启动入口 + 打开独立窗口
# ------------------------------------------------------------

def find_browser():
    """按优先级找 Chrome，再找 Edge，返回可执行文件路径或 None。"""
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def open_app_window():
    """
    用 --app 模式打开本地页面：没有地址栏、没有标签页，像原生软件的窗口。
    页面加载失败也无所谓 —— 服务起来后会自动重试。
    环境变量 BILI_NO_WINDOW=1 时跳过开窗（自动化测试/调试用）。
    """
    if os.environ.get("BILI_NO_WINDOW") == "1":
        return
    url = f"http://{HOST}:{PORT}/"
    browser = find_browser()
    try:
        if browser:
            subprocess.Popen([
                browser,
                f"--app={url}",
                "--window-size=1220,860",
            ])
        else:
            import webbrowser
            webbrowser.open(url)
    except Exception:
        pass


class SingleInstanceHTTPServer(http.server.ThreadingHTTPServer):
    """
    禁止端口复用，保证"同一时间只有一个服务实例"。

    为什么必须关：Python 默认 allow_reuse_address=True，在 Windows 上对应
    SO_REUSEADDR，它允许第二个进程也绑定到同一端口。那样 main() 里
    "绑定失败 => 已有实例在跑" 的判断就会失效，结果会同时跑起两个服务，
    任务队列和进度各管各的，界面看起来像抽风。

    光关掉还不保险：Windows 的 SO_REUSEADDR 还有个"抢占"语义 —— 对方只要
    带了这个选项就能把端口从你手里抢走。所以这里再加一层 SO_EXCLUSIVEADDRUSE
    （Windows 专属），真正独占端口，第二个实例会立刻收到 OSError。
    """
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    # 确保下载目录存在（配置里记住的目录可能被用户手动删掉了）
    try:
        os.makedirs(OUTDIR, exist_ok=True)
    except OSError:
        pass

    # 尝试绑定端口。绑不上说明已经有一个实例在跑 → 直接给它开个窗口
    try:
        server = SingleInstanceHTTPServer((HOST, PORT), Handler)
    except OSError:
        open_app_window()
        return

    # 工作线程：消费下载队列
    threading.Thread(target=worker_loop, daemon=True).start()

    # 等服务真正就绪后再开窗口（serve_forever 马上会开始监听）
    threading.Timer(0.4, open_app_window).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
