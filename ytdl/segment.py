# -*- coding: utf-8 -*-
"""
分片下载器: 对应原理里的第 4 步。
  先用 Range: bytes=0-0 探出总大小 (回包头 Content-Range: bytes 0-0/总数)
  -> 按 chunk_size 切段 -> 多线程并发逐段下载 (每段一个 .part 文件, 天然支持断点续传:
     已下完且大小对的段直接跳过) -> 全部到齐后按顺序拼成完整文件 -> 校验总大小。
服务器回 403 一般是签名地址过期 (约 6 小时), 重新运行程序重新提取即可。
"""
import os
import re
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .http_util import UA
from .utils import split_range, format_bytes


class DownloadError(Exception):
    pass


def probe_total_size(opener, url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Range": "bytes=0-0"})
    with opener.open(req, timeout=30) as resp:
        cr = resp.headers.get("Content-Range", "")
        m = re.search(r"/(\d+)\s*$", cr)
        if m:
            return int(m.group(1))
        length = resp.headers.get("Content-Length")
        return int(length) if length else None


def _download_chunk(opener, url, start, end, path, retries=5):
    expected = end - start + 1
    if os.path.exists(path) and os.path.getsize(path) == expected:
        return expected  # 断点续传: 这一段已经下完
    last_err = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": UA, "Range": f"bytes={start}-{end}"})
            with opener.open(req, timeout=60) as resp, open(path, "wb") as fh:
                while True:
                    buf = resp.read(256 * 1024)
                    if not buf:
                        break
                    fh.write(buf)
            if os.path.getsize(path) == expected:
                return expected
            last_err = DownloadError("分片大小不对")
        except Exception as e:  # 网络抖动 / 403 等, 重试
            last_err = e
    raise DownloadError(f"分片 {start}-{end} 下载失败: {last_err}")


def download_file(opener, url, dest, workers=8, chunk_size=10 * 1024 * 1024, log=print):
    """把 url 对应的完整文件分片下到 dest, 返回字节数。"""
    total = probe_total_size(opener, url)
    if not total:
        raise DownloadError("探不到文件总大小 (地址可能已过期, 重新运行提取)")
    log(f"  总大小 {format_bytes(total)}, 切成 {(total + chunk_size - 1)//chunk_size} 段, {workers} 路并发")
    chunks = split_range(total, chunk_size)
    parts_dir = dest + ".parts"
    os.makedirs(parts_dir, exist_ok=True)

    done = {"n": 0}
    lock = threading.Lock()

    def job(i, start, end):
        path = os.path.join(parts_dir, f"{i:05d}.part")
        got = _download_chunk(opener, url, start, end, path)
        with lock:
            done["n"] += got
            log(f"\r  进度 {done['n'] * 100 // total}%  ({format_bytes(done['n'])}/{format_bytes(total)})",
                end="" if done["n"] < total else "\n")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(job, i, s, e) for i, (s, e) in enumerate(chunks)]
        for fu in futures:
            fu.result()  # 任一分片最终失败会在这里抛出

    # 按顺序拼合
    with open(dest, "wb") as out:
        for i in range(len(chunks)):
            with open(os.path.join(parts_dir, f"{i:05d}.part"), "rb") as fh:
                while True:
                    buf = fh.read(1024 * 1024)
                    if not buf:
                        break
                    out.write(buf)
    if os.path.getsize(dest) != total:
        raise DownloadError("拼合后大小对不上, 文件可能损坏")
    for name in os.listdir(parts_dir):
        os.remove(os.path.join(parts_dir, name))
    os.rmdir(parts_dir)
    return total
