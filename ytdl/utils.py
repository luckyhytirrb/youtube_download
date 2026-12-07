# -*- coding: utf-8 -*-
"""通用小工具: 时间解析 / 文件名清洗 / 字节范围切分"""
import re


def parse_time(s):
    """'1:08:01' / '68:01' / '4081' -> 秒 (float)。None 原样返回。"""
    if s is None:
        return None
    parts = [float(p) for p in str(s).split(":")]
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return total


def format_bytes(n):
    if n is None:
        return "未知"
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024:
            return f"{f:.1f}{unit}"
        f /= 1024
    return f"{f:.1f}TB"


def sanitize_filename(name, max_len=80):
    name = re.sub(r'[\\/:*?"<>|]', "_", name).strip()
    return name[:max_len] or "video"


def split_range(total, chunk_size):
    """
    把 [0, total) 切成若干 [start, end] 闭区间 (HTTP Range 用闭区间)。
    >>> split_range(10, 4)
    [(0, 3), (4, 7), (8, 9)]
    """
    if total <= 0:
        raise ValueError("total 必须为正数")
    chunks = []
    start = 0
    while start < total:
        end = min(start + chunk_size, total) - 1
        chunks.append((start, end))
        start = end + 1
    return chunks
