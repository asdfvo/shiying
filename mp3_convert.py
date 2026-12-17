# -*- coding: utf-8 -*-
"""
视频 / 音频 → MP3 转换
======================

职责单一：给定一个本地媒体文件（mp4 / mkv / mov / flv / m4a / wav ...），
用 ffmpeg 抽出第一条音轨，编码成高品质 MP3，并边转边回调进度。

谁在用：
    server.py 的「转为 MP3」任务：
      - 本地视频上传后：直接调用 extract_audio()
      - 抖音视频：先用 douyin_dl 把 mp4 下到临时目录，再调用 extract_audio()
      - B 站视频：yt-dlp 自带 -x --audio-format mp3，不走这里

进度怎么来的：
    ffmpeg 加 `-progress pipe:1 -nostats` 后，会把机器可读的进度按
    "key=value" 一行行写到标准输出（out_time_us=... / speed=... / progress=end）。
    同时 ffmpeg 的普通日志（含 "Duration: 00:03:30.12"）在标准错误里；
    我们把 stderr 合并进 stdout，用一个管道读完，就能既拿到总时长又拿到已转时长，
    再算百分比。
"""

import os
import re
import subprocess
import time

from douyin_dl import find_ffmpeg


def _dbg(line):
    """只保留可能有用的日志行（错误 / 警告 / 流信息），忽略逐帧刷屏。"""
    low = line.lower()
    return ("error" in low or "invalid" in low or "failed" in low
            or "no such" in low or "does not contain" in low or "matches no streams" in low)


def extract_audio(src, dst, progress_cb=None, ffmpeg_dir=""):
    """
    把 src 的音频抽出来编码为 MP3 写到 dst。

    参数：
        src          源媒体文件路径
        dst          目标 .mp3 路径（先写 dst.part，成功后再原子改名）
        progress_cb  可选回调 progress_cb(percent, speed_text, eta_text)
                     percent 为 0~100 的 float（拿不到总时长时为 None）
        ffmpeg_dir   可选 ffmpeg 所在目录（默认走和抖音下载相同的探测逻辑）

    返回（和 douyin_dl.download 的风格保持一致）：
        {"status": "done",  "filename": 文件名, "size": 字节数}
        {"status": "error", "error": "中文错误说明"}
    """
    ffmpeg = find_ffmpeg(ffmpeg_dir)
    if not ffmpeg:
        return {"status": "error", "error": "未找到 ffmpeg，请把 ffmpeg.exe 所在目录加入 PATH 或放在项目 ffmpeg/ 目录"}

    # 先写临时文件，转换完成后再改名：中途失败 / 用户退出不会留下半截 mp3
    tmp = dst + ".part"
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-y",                       # 覆盖已存在的 .part 临时文件
        "-i", src,                  # 输入文件
        "-vn",                      # 不要视频流，只要音频
        "-map", "0:a:0",            # 明确取第一条音轨
        "-c:a", "libmp3lame",       # MP3 编码器
        "-q:a", "2",                # VBR 高品质（约 190~250kbps，听感接近 320k）
        "-id3v2_version", "3",      # ID3v2.3，Windows 资源管理器/播放器兼容性最好
        "-f", "mp3",                # 输出格式必须显式指定：临时文件后缀是 .part，ffmpeg 猜不出格式
        "-progress", "pipe:1",      # 进度输出到标准输出，机器可读
        "-nostats",                 # 关掉默认那行不断刷新的进度条
        tmp,
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,   # 日志合并进同一根管道，避免两个管道互相堵死
            bufsize=0,
        )
    except Exception as exc:
        return {"status": "error", "error": f"启动 ffmpeg 失败：{exc}"}

    duration_sec = 0.0      # 总时长（秒），从 "Duration: 00:00:05.00" 解析
    last_cb = 0.0           # 上次回调的时间，用于节流
    last_speed = [""]       # 最近一次 ffmpeg 报的速度（如 "12.3x"），跟进度一起回调
    log_tail = []           # 最近的错误日志行，失败时拿去拼错误信息
    done_ok = False

    try:
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line:
                continue

            # ---- 1) 头部日志里找总时长 ----
            if line.startswith("Duration:"):
                m = re.search(r"Duration://s*(//d+):(//d+):(//d+(?://.//d+)?)", line)
                if m:
                    duration_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                continue

            # ---- 2) 进度行：ffmpeg -progress 输出的 key=value ----
            if line.startswith("out_time_us="):
                val = line.split("=", 1)[1].strip()
                if val.isdigit() and duration_sec > 0:
                    elapsed = int(val) / 1_000_000.0
                    percent = max(0.0, min(99.9, elapsed / duration_sec * 100.0))
                    now = time.time()
                    # 最多每 0.35 秒回调一次，避免频繁写任务状态
                    if progress_cb and (now - last_cb) >= 0.35:
                        last_cb = now
                        progress_cb(percent, last_speed[0], "")
                continue
            if line.startswith("speed="):
                sp = line.split("=", 1)[1].strip()
                last_speed[0] = "" if sp in ("", "N/A") else sp
                continue
            if line == "progress=end":
                done_ok = True
                continue
            if line.startswith(("out_time", "frame=", "fps=", "stream_", "bitrate=",
                                "total_size=", "dup_frames", "drop_frames")):
                continue

            # ---- 3) 其余是 ffmpeg 普通日志：只留可能有用的错误行 ----
            if _dbg(line):
                log_tail.append(line)
                log_tail = log_tail[-6:]
    finally:
        rc = proc.wait()

    # 退出码非 0，或者既没收到结束标记也没生成文件 => 视为失败
    if rc != 0 or (not done_ok and not (os.path.isfile(tmp) and os.path.getsize(tmp) > 0)):
        _cleanup(tmp)
        msg = _friendly_error(" ".join(log_tail))
        return {"status": "error", "error": msg}

    if not os.path.isfile(tmp) or os.path.getsize(tmp) <= 0:
        _cleanup(tmp)
        return {"status": "error", "error": "转换完成但没有生成有效的 MP3 文件"}

    try:
        os.replace(tmp, dst)    # 原子改名，最终文件一定是完整的
    except OSError as exc:
        _cleanup(tmp)
        return {"status": "error", "error": f"保存 MP3 失败：{exc}"}

    if progress_cb:
        progress_cb(100.0, "", "")
    return {"status": "done", "filename": os.path.basename(dst), "size": os.path.getsize(dst)}


def _cleanup(path):
    """删掉转换失败的临时文件，别给用户留垃圾。"""
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _friendly_error(log_text):
    """把 ffmpeg 的英文报错翻译成用户看得懂的一句话。"""
    low = log_text.lower()
    if "matches no streams" in low or "does not contain any stream" in low:
        return "这个文件里没有可用的音频轨道，无法转换"
    if "invalid data found" in low or "moov atom not found" in low:
        return "文件格式损坏或不是可识别的音视频文件"
    if "permission denied" in low:
        return "没有权限读写文件（目标文件可能正被占用）"
    if "no space left" in low:
        return "磁盘空间不足"
    if log_text.strip():
        return "转换失败：" + log_text.strip()[:200]
    return "转换失败（ffmpeg 返回异常）"
