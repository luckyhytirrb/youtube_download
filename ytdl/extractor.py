# -*- coding: utf-8 -*-
"""
提取器: 对应网页加载原理里的第 1-2 步。
  打开 watch 页 HTML -> 抠出内嵌的 ytInitialPlayerResponse JSON
  -> 找到播放器 base.js 地址 -> 下载 base.js 建 Cipher
  -> 把 streamingData.formats / adaptiveFormats 整理成 Format 列表
     (有明文 url 的直接用, 只有 signatureCipher 的解签后用)
"""
import json
import re
import urllib.parse
from dataclasses import dataclass, field

from .cipher import Cipher
from .http_util import fetch_text
from .node_bridge import extract_via_node


class ExtractError(Exception):
    pass


@dataclass
class Format:
    itag: int
    mime_type: str          # 如 video/mp4; codecs="avc1..."
    height: int = None      # 音频轨为 None
    fps: int = None
    bitrate: int = 0
    content_length: int = None
    url: str = ""
    has_video: bool = False
    has_audio: bool = False
    is_sabr: bool = False

    @property
    def is_adaptive(self):
        return self.has_video != self.has_audio  # 只有画或只有声 = 分离轨


@dataclass
class VideoInfo:
    video_id: str
    title: str
    duration: int = 0
    formats: list = field(default_factory=list)

    def qualities(self):
        """实际可选清晰度 (高度), 从高到低"""
        hs = {f.height for f in self.formats if f.has_video and f.height}
        return sorted(hs, reverse=True)

    def pick(self, height, prefer_mp4=True):
        """
        按清晰度选轨: 返回 (视频轨或合流轨, 音频轨或None)。
        策略: 同高度里优先 mp4 容器 (兼容性), 再按码率高低;
        音频优先 m4a, 其次 opus, 同样按码率。
        """
        videos = [f for f in self.formats if f.has_video and f.height == height]
        if not videos:
            # 没有正好这一档: 降到不超过它的最高档
            lower = [h for h in self.qualities() if h < height]
            if not lower:
                raise ExtractError(f"没有 {height}p 及以下的清晰度")
            return self.pick(lower[0], prefer_mp4)

        def vkey(f):
            return (prefer_mp4 and "mp4" in f.mime_type, f.bitrate)
        videos.sort(key=vkey, reverse=True)
        video = videos[0]
        if video.has_audio:            # 合流轨 (一般只有低清), 不需要音频轨
            return video, None
        audios = [f for f in self.formats if f.has_audio and not f.has_video]
        if not audios:
            raise ExtractError("有视频轨但没有音频轨")
        audios.sort(key=lambda f: ("mp4" in f.mime_type, f.bitrate), reverse=True)
        return video, audios[0]


def extract_player_response(html):
    """从 HTML 里抠 ytInitialPlayerResponse 的 JSON (按大括号配平扫描, 处理字符串内的括号和转义)"""
    marker = "ytInitialPlayerResponse"
    idx = html.find(marker)
    if idx < 0:
        raise ExtractError("页面里没找到 ytInitialPlayerResponse (可能被机器人验证拦了, 试试 --cookies)")
    start = html.find("{", idx)
    depth, in_str, esc = 0, False, False
    for i in range(start, len(html)):
        ch = html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(html[start:i + 1])
    raise ExtractError("ytInitialPlayerResponse JSON 不完整")


def find_player_js_url(html, page_url):
    m = re.search(r'"jsUrl"\s*:\s*"([^"]+base\.js)"', html) or \
        re.search(r'(/s/player/[a-zA-Z0-9_-]+/[^"]*?/base\.js)', html)
    if not m:
        raise ExtractError("没找到播放器 base.js 地址")
    return urllib.parse.urljoin(page_url, m.group(1).replace("\\/", "/"))


def extract_info(opener, watch_url, cookies_file=None):
    # 优先走 Node.js (youtubei.js + bgutil PO Token + JS 执行器解算 sig/n)
    try:
        node_data = extract_via_node(watch_url, cookies_file=cookies_file)
        fmts = [Format(**f) for f in node_data.get("formats", [])]
        if fmts:
            return VideoInfo(
                video_id=node_data.get("video_id", ""),
                title=node_data.get("title", "video"),
                duration=int(node_data.get("duration", 0) or 0),
                formats=fmts,
            )
    except Exception as node_err:
        # 若 Node 路径不可用或失败, 回退到纯 Python HTML 提取
        pass

    html = fetch_text(opener, watch_url)
    data = extract_player_response(html)
    status = data.get("playabilityStatus", {}).get("status")
    if status not in (None, "OK"):
        reason = data.get("playabilityStatus", {}).get("reason", status)
        raise ExtractError(f"视频不可播: {reason}")

    cipher = None  # 懒加载: 有明文 url 的格式不需要解签, 就不下 base.js
    formats = []
    streaming = data.get("streamingData", {})
    raw_formats = streaming.get("formats", []) + streaming.get("adaptiveFormats", [])
    for rf in raw_formats:
        url = rf.get("url")
        if not url and rf.get("signatureCipher"):
            if cipher is None:
                js_url = find_player_js_url(html, watch_url)
                cipher = Cipher(fetch_text(opener, js_url))
            try:
                url = cipher.decipher_url(rf["signatureCipher"])
            except Exception:
                continue  # 这一轨解签失败就跳过, 其他轨还能用
        if not url:
            continue
        mime = rf.get("mimeType", "")
        formats.append(Format(
            itag=rf.get("itag"),
            mime_type=mime,
            height=rf.get("height"),
            fps=rf.get("fps"),
            bitrate=rf.get("bitrate", 0),
            content_length=int(rf["contentLength"]) if rf.get("contentLength") else None,
            url=url,
            has_video="video" in mime,
            has_audio="audio" in mime or ("video" in mime and rf.get("audioQuality")),
        ))
    if not formats:
        raise ExtractError("streamingData 里没有任何可用格式 (可能需要登录, 试试 --cookies cookies.txt)")

    details = data.get("videoDetails", {})
    return VideoInfo(
        video_id=details.get("videoId", ""),
        title=details.get("title", "video"),
        duration=int(details.get("lengthSeconds", 0) or 0),
        formats=formats,
    )
