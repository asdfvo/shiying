# -*- coding: utf-8 -*-
"""
抖音视频解析与下载（拾影内置模块）
=====================================

为什么单独写一个模块，而不是交给 yt-dlp：
    yt-dlp 自带的 Douyin 提取器走的是抖音网页版接口，需要带签名的
    `s_v_web_id` 等 Cookie，匿名请求会直接报
    "Fresh cookies (not necessarily logged in) are needed"。
    实测走另一条公开路径更稳：
      1. 短链 v.douyin.com/xxx 跟随 302 跳转，拿到视频 ID；
      2. 请求移动端分享页 iesdouyin.com/share/video/<ID>/，
         页面里 window._ROUTER_DATA 有完整的视频信息（免登录、免 Cookie）；
      3. 取 video.play_addr.url_list[0]，把 playwm 换成 play 得到无水印直链，
         ratio=720p 改成 ratio=1080p 取清晰档位（免登录最高 1080P）。

对外接口：
    extract_urls(text)        从整段分享文案里抠出所有链接
    is_douyin_url(url)        判断是否抖音链接
    probe(text_or_url)        解析链接，返回视频信息 dict（失败返回 {"__error__": ...}）
    download(info, outdir, progress_cb=None)
                              下载到指定目录，返回 {"status": ..., ...}
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

# 移动端 UA：分享页只对移动端 UA 返回带 _ROUTER_DATA 的完整 HTML
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
    "Mobile/15E148 Safari/604.1"
)

HEADERS = {
    "User-Agent": MOBILE_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# 分享页地址模板：移动端页面，数据直接嵌在 HTML 里
SHARE_PAGE = "https://www.iesdouyin.com/share/video/{vid}/"

# 从一段文字里找 http(s) 链接
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)

# 从链接里提取视频 ID 的几种常见形态
VIDEO_ID_PATTERNS = (
    re.compile(r"/(?:share/)?video/(\d+)"),
    re.compile(r"/(?:share/)?note/(\d+)"),
    re.compile(r"[?&]modal_id=(\d+)"),
    re.compile(r"[?&]aweme_id=(\d+)"),
)

# 链接末尾可能粘上的中英文标点（分享文案里常见）
_TRAILING_PUNCT = ".,;:!?)]}>，。；：！？）】》」』\"'"


class DouyinError(Exception):
    """解析失败时抛出，消息直接给用户看。"""


def extract_urls(text):
    """
    从输入里抠出所有 http(s) 链接。
    用户从抖音复制的往往是一整段分享文案（口令 + 标题 + 链接），
    这里只取真正以 http 开头的部分，并去掉尾随标点。
    """
    urls = []
    for m in URL_RE.finditer(text or ""):
        url = m.group(0).rstrip(_TRAILING_PUNCT)
        if url:
            urls.append(url)
    return urls


def is_douyin_url(url):
    """判断一个 URL 是否属于抖音（含短链域名和 iesdouyin 分享页）。"""
    try:
        host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    except Exception:
        return False
    return host == "douyin.com" or host.endswith(".douyin.com") or host == "iesdouyin.com" or host.endswith(".iesdouyin.com")


def _make_opener(proxy=""):
    """
    构造 urllib 的 opener。
    默认显式传入空 ProxyHandler({})，强制直连、忽略系统里的 http_proxy 环境变量
    （本机 clash 端口经常失效，继承环境变量容易 502）。
    proxy 非空时才走指定代理。
    """
    if proxy:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _match_video_id(text):
    """从链接或 HTML 文本里按顺序匹配视频 ID，匹配不到返回空字符串。"""
    for pat in VIDEO_ID_PATTERNS:
        m = pat.search(text or "")
        if m:
            return m.group(1)
    return ""


def resolve_video_id(url, opener):
    """
    把各种形态的抖音链接统一成视频 ID：
      - www.douyin.com/video/<id>、iesdouyin.com/share/video/<id> 直接取 ID
      - v.douyin.com/xxx 等短链：跟随跳转，取最终地址里的 ID
    """
    vid = _match_video_id(url)
    if vid:
        return vid

    # 首页 / 推荐页这类链接不是单个作品，提前给一句更准确的提示
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.path in ("", "/") and not parsed.query:
            raise DouyinError("这是抖音首页/推荐页，不是单个视频，请粘贴具体视频的分享链接")
    except ValueError:
        pass

    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with opener.open(req, timeout=30) as resp:
            final_url = resp.geturl()
            body = resp.read(400000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise DouyinError(f"短链跳转失败：HTTP {exc.code}")
    except urllib.error.URLError as exc:
        raise DouyinError(f"网络不通，解析不了短链：{exc.reason}")
    except Exception as exc:
        raise DouyinError(f"解析短链失败：{exc}")

    vid = _match_video_id(final_url) or _match_video_id(body)
    if not vid:
        raise DouyinError("没在短链里找到视频 ID，可能链接已失效或不是视频作品")
    return vid


def _find_video_info_res(obj):
    """在 _ROUTER_DATA 的 JSON 里递归找带 videoInfoRes 的那个节点。"""
    if isinstance(obj, dict):
        res = obj.get("videoInfoRes")
        if isinstance(res, dict):
            return res
        for value in obj.values():
            found = _find_video_info_res(value)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _find_video_info_res(value)
            if found is not None:
                return found
    return None


def _parse_router_data(html):
    """从分享页 HTML 里取出 window._ROUTER_DATA 的 JSON 对象。"""
    m = re.search(r"window\._ROUTER_DATA\s*=\s*", html)
    if not m:
        raise DouyinError("分享页结构变了（没有找到 _ROUTER_DATA），平台可能更新了页面")
    try:
        data, _ = json.JSONDecoder().raw_decode(html[m.end():])
    except json.JSONDecodeError:
        raise DouyinError("分享页数据解析失败")
    return data


def _to_no_watermark(url):
    """
    把带水印的播放地址改成无水印地址，并尝试拉到 1080P 档。
    抖音的播放地址形如：
      https://aweme.snssdk.com/aweme/v1/playwm/?video_id=xxx&ratio=720p&line=0
    把路径里的 playwm 换成 play 即可去掉水印；ratio 换成 1080p 取清晰档。
    """
    new_url = url.replace("/playwm/", "/play/").replace("playwm", "play")
    if "ratio=" in new_url:
        new_url = re.sub(r"ratio=\d+p", "ratio=1080p", new_url)
    else:
        new_url += ("&" if "?" in new_url else "?") + "ratio=1080p&line=0"
    return new_url


def _duration_seconds(video, item):
    """
    取视频时长（秒）。
    抖音分享页里 video.duration 是毫秒（例如 864767 表示 14 分 24 秒），
    偶尔会有直接给秒的字段，这里做一次兼容判断。
    """
    raw = video.get("duration") or item.get("duration") or 0
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if val <= 0:
        return 0.0
    # 大于 24 小时按毫秒看肯定已经超了；这里用 1000 作为分界：
    # 小于 1000 视为已经是秒，大于等于 1000 视为毫秒
    return val / 1000.0 if val >= 1000 else val


def _safe_filename(title, video_id, max_len=70):
    """
    生成 Windows 可用的文件名（不含扩展名）。
    去掉 \\ / : * ? " < > | 以及换行制表符，压缩连续空白，限制长度。
    """
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    if not name:
        name = f"抖音视频_{video_id}"
    # Windows 设备保留名（CON、PRN、AUX、NUL、COM1…）不能直接当文件名
    if name.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(COM|LPT)\d", name.upper()):
        name = f"{name}_{video_id}"
    return name


def fetch_info(video_id, opener):
    """请求分享页并解析出视频信息 dict。"""
    page_url = SHARE_PAGE.format(vid=video_id)
    try:
        req = urllib.request.Request(page_url, headers=HEADERS)
        with opener.open(req, timeout=30) as resp:
            html = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise DouyinError(f"打开分享页失败：HTTP {exc.code}")
    except urllib.error.URLError as exc:
        raise DouyinError(f"网络不通，打不开抖音分享页：{exc.reason}")
    except Exception as exc:
        raise DouyinError(f"打开分享页失败：{exc}")

    data = _parse_router_data(html)
    res = _find_video_info_res(data)
    if not res:
        raise DouyinError("分享页里没有视频数据（链接可能不是视频作品）")

    item_list = res.get("item_list") or []
    if not item_list:
        raise DouyinError("视频不存在、已删除，或需要登录才能查看")
    item = item_list[0] or {}

    # 图文 / 图集作品没有视频流，这套解析拿不到
    if item.get("images"):
        raise DouyinError("这个作品是图文/图集，暂不支持下载")

    video = item.get("video") or {}
    play_addr = video.get("play_addr") or {}
    raw_urls = []
    for u in play_addr.get("url_list") or []:
        if u and u not in raw_urls:
            raw_urls.append(u)
    # bit_rate 里有时会有额外的清晰度档位，作为备选地址
    for br in video.get("bit_rate") or []:
        for u in ((br or {}).get("play_addr") or {}).get("url_list") or []:
            if u and u not in raw_urls:
                raw_urls.append(u)

    if not raw_urls:
        raise DouyinError("没拿到视频播放地址（作品可能已下架或受限）")

    # 首选无水印 1080P 地址，其次保留原始地址兜底
    play_urls = []
    for u in raw_urls:
        clean = _to_no_watermark(u)
        if clean not in play_urls:
            play_urls.append(clean)
        if u not in play_urls:
            play_urls.append(u)

    title = re.sub(r"\s+", " ", item.get("desc") or "").strip() or f"抖音视频_{video_id}"
    author = item.get("author") or {}
    uploader = (author.get("nickname") or "").strip() or "抖音用户"
    duration = _duration_seconds(video, item)
    actual_id = str(item.get("aweme_id") or video_id)

    return {
        "id": actual_id,
        "video_id": video_id,
        "title": title,
        "uploader": uploader,
        "duration": duration,
        "play_url": play_urls[0],
        "play_urls": play_urls,
        "filename": _safe_filename(title, actual_id) + ".mp4",
        "page_url": f"https://www.douyin.com/video/{actual_id}",
        "platform": "douyin",
    }


def probe(text_or_url, proxy=""):
    """
    解析抖音链接或整段分享文案，返回视频信息 dict。
    失败时返回 {"__error__": "人话错误原因"}，不会抛异常。
    """
    text = (text_or_url or "").strip().strip('"').strip("'")
    if not text:
        return {"__error__": "先粘贴一个抖音链接"}

    url = ""
    for u in extract_urls(text):
        if is_douyin_url(u):
            url = u
            break
    if not url and is_douyin_url(text):
        url = text
    if not url:
        return {"__error__": "没有找到抖音链接"}

    opener = _make_opener(proxy)
    try:
        video_id = resolve_video_id(url, opener)
        info = fetch_info(video_id, opener)
    except DouyinError as exc:
        return {"__error__": str(exc)}
    except Exception as exc:  # 兜底，别让服务端崩掉
        return {"__error__": f"解析抖音链接时出错：{exc}"}

    info["input_url"] = url
    return info


def human_speed(bps):
    """把字节/秒转成 2.3 MB/s 这种可读速度。"""
    size = float(bps)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}/s" if unit != "B" else f"{int(size)} B/s"
        size /= 1024


def fmt_eta(seconds):
    """把剩余秒数转成 1:23 这种写法。"""
    try:
        seconds = int(max(0, seconds))
    except (TypeError, ValueError):
        return ""
    m, s = divmod(seconds, 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def download(info, outdir, progress_cb=None, proxy=""):
    """
    把解析好的视频下载到 outdir。

    参数：
        info          probe() 返回的 dict
        outdir        下载目录
        progress_cb   进度回调 progress_cb(percent, speed_text, eta_text)
        proxy         可选代理地址（默认直连）

    返回：
        {"status": "done", "filename": ..., "size": ...}
        {"status": "skipped", "filename": ..., "size": ...}   同名文件已存在
        {"status": "error", "error": "..."}
    """
    try:
        os.makedirs(outdir, exist_ok=True)
    except OSError as exc:
        return {"status": "error", "error": f"无法创建下载目录：{exc}"}

    filename = info.get("filename") or f"抖音视频_{info.get('id', '')}.mp4"
    target = os.path.join(outdir, filename)

    # 同名文件已存在就跳过，和 yt-dlp 的 --no-overwrites 行为保持一致
    if os.path.isfile(target):
        try:
            size = os.path.getsize(target)
        except OSError:
            size = 0
        return {"status": "skipped", "filename": filename, "size": size}

    tmp_path = target + ".part"
    opener = _make_opener(proxy)
    urls = list(info.get("play_urls") or [])
    if info.get("play_url") and info["play_url"] not in urls:
        urls.insert(0, info["play_url"])
    if not urls:
        return {"status": "error", "error": "没有可用的播放地址"}

    last_error = "下载失败"
    for idx, url in enumerate(urls):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with opener.open(req, timeout=90) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                last_time = time.time()
                last_done = 0
                # 进度回调节流：最多每 0.4 秒回调一次，避免刷屏 / 频繁写锁
                last_cb = 0.0
                with open(tmp_path, "wb") as f:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)

                        now = time.time()
                        if now - last_time >= 0.5:
                            elapsed = max(0.001, now - last_time)
                            speed_bps = (done - last_done) / elapsed
                            speed_text = human_speed(speed_bps)
                            if total > 0:
                                pct = done * 100.0 / total
                                eta_text = fmt_eta((total - done) / speed_bps) if speed_bps > 0 else ""
                            else:
                                pct = 0.0
                                eta_text = ""
                            if progress_cb and (now - last_cb) >= 0.4:
                                progress_cb(pct, speed_text, eta_text)
                                last_cb = now
                            last_time = now
                            last_done = done

                if done <= 0:
                    raise IOError("服务器返回了空文件")

            # 全部写完再改名，避免中途失败留下一个看似完整的半截 mp4
            os.replace(tmp_path, target)
            if progress_cb:
                progress_cb(100.0, "", "")
            return {"status": "done", "filename": filename, "size": done}

        except urllib.error.HTTPError as exc:
            last_error = f"下载失败：HTTP {exc.code}"
        except urllib.error.URLError as exc:
            last_error = f"下载失败：{exc.reason}"
        except Exception as exc:
            last_error = f"下载失败：{exc}"
        finally:
            # 这一路失败就清理半截文件，换下一个地址重试
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    return {"status": "error", "error": last_error}
