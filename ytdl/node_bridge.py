# -*- coding: utf-8 -*-
"""
Node.js 桥接模块:
  1. 复用系统代理 (Windows 代理不会自动进 Node fetch, 这里从 urllib.request.getproxies() 注入)
  2. 可选调用 pot-provider/server/build/generate_once.js 生成 PO Token
  3. 调用 ytdl/node_extract.mjs 用 youtubei.js + Node JS 执行器完成提取及 sig/n 参数解算
"""
import json
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT_DIR = os.path.dirname(_PKG_DIR)
_EXTRACT_JS = os.path.join(_PKG_DIR, "node_extract.mjs")
_SABR_JS = os.path.join(_PKG_DIR, "node_sabr.mjs")
_POT_JS = os.path.join(_ROOT_DIR, "pot-provider", "server", "build", "generate_once.js")


def extract_video_id(url):
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query)
    if "v" in qs and qs["v"]:
        return qs["v"][0]
    for pattern in (r"youtu\.be/([A-Za-z0-9_-]{11})", r"/(?:shorts|embed|live)/([A-Za-z0-9_-]{11})"):
        m = re.search(pattern, url)
        if m:
            return m.group(1)
    raise ValueError(f"无法从链接中识别视频 ID: {url}")


def _node_env():
    env = os.environ.copy()
    proxies = urllib.request.getproxies()
    https_proxy = proxies.get("https") or proxies.get("http") or proxies.get(" https") or proxies.get(" http")
    if https_proxy:
        env.setdefault("HTTPS_PROXY", https_proxy)
        env.setdefault("HTTP_PROXY", proxies.get("http") or proxies.get(" http") or https_proxy)
    return env


def generate_po_token(content_binding, timeout=30):
    if not shutil.which("node") or not os.path.exists(_POT_JS):
        return ""
    try:
        res = subprocess.run(
            ["node", "--use-env-proxy", _POT_JS, "-c", content_binding],
            capture_output=True, text=True, timeout=timeout, env=_node_env(),
        )
        if res.returncode != 0:
            return ""
        last_line = res.stdout.strip().splitlines()[-1]
        return json.loads(last_line).get("poToken", "")
    except Exception:
        return ""


def extract_via_node(watch_url, cookies_file=None, use_pot=True, timeout=60):
    if not shutil.which("node"):
        raise RuntimeError("未找到 node, 请先安装 Node.js (>=22)")
    video_id = extract_video_id(watch_url)
    po_token = generate_po_token(video_id) if use_pot else ""
    cmd = [
        "node", "--use-env-proxy", _EXTRACT_JS,
        video_id, cookies_file or "", po_token,
    ]
    res = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=_node_env(),
    )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(f"Node 提取失败: {err[-1000:]}")
    return json.loads(res.stdout)


def download_via_sabr(watch_url, video_itag, audio_itag, video_out, audio_out, cookies_file=None, use_pot=True):
    if not shutil.which("node"):
        raise RuntimeError("未找到 node, 请先安装 Node.js (>=22)")
    video_id = extract_video_id(watch_url)
    po_token = generate_po_token(video_id) if use_pot else ""
    cmd = [
        "node", "--use-env-proxy", _SABR_JS,
        video_id, str(video_itag), str(audio_itag),
        video_out, audio_out, cookies_file or "", po_token,
    ]
    res = subprocess.run(cmd, env=_node_env())
    if res.returncode != 0:
        raise RuntimeError(f"SABR 下载失败 (退出码 {res.returncode})")

