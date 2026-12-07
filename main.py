# -*- coding: utf-8 -*-
"""
按清晰度下载 YouTube 视频 —— 按网页加载原理从零实现 (不依赖 yt-dlp)

流程 = 网页自己的加载流程:
  1. 取 watch 页 HTML, 抠 ytInitialPlayerResponse        (extractor)
  2. streamingData 里选对应清晰度的视频轨 + 音频轨,
     只有 signatureCipher 的轨先用 base.js 解签           (cipher)
  3. 每条轨向 googlevideo 发 Range 请求, 分片并发下载,
     支持断点续传                                          (segment)
  4. ffmpeg -c copy 把音画两轨合并成 mp4                  (merge)

准备:
  - Python 3.10+ (只用标准库, 不用 pip 装任何东西)
  - ffmpeg 在 PATH 里 (ffmpeg -version 能运行)

用法:
  python main.py "https://www.youtube.com/watch?v=jCqcZEKMKFs"
  python main.py "链接" -q 1080                 # 直接指定清晰度
  python main.py "链接" -q best                 # 最高清
  python main.py "链接" -q 720 --cookies cookies.txt   # 带登录 cookie (Netscape 格式, 浏览器插件可导出)
  python main.py "链接" -q 1080 -w 16           # 16 路分片并发

注意:
  - googlevideo 签名地址约 6 小时过期, 403 了重新运行即可 (会重新提取新地址,
    已下完的分片不会重下 —— 但换了新地址后分片目录还在原文件旁边, 可续传)
  - YouTube 改版 base.js 时解签可能失效, 这是这类工具的固有维护成本
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ytdl.extractor import extract_info, ExtractError
from ytdl.http_util import make_opener
from ytdl.merge import merge_av, MergeError
from ytdl.node_bridge import download_via_sabr
from ytdl.segment import download_file, DownloadError
from ytdl.utils import sanitize_filename, format_bytes


def main():
    ap = argparse.ArgumentParser(description="按网页原理实现的 YouTube 清晰度下载器")
    ap.add_argument("url", help="视频链接")
    ap.add_argument("-q", "--quality", default=None, help="清晰度: 1080/720/480... 或 best; 不填则列出让你选")
    ap.add_argument("-w", "--workers", type=int, default=8, help="分片并发数, 默认 8")
    ap.add_argument("--cookies", default=None, help="Netscape 格式 cookies.txt 路径 (过机器人验证/登录用)")
    ap.add_argument("-o", "--outdir", default="downloads", help="输出目录, 默认 downloads/")
    args = ap.parse_args()

    opener = make_opener(args.cookies)

    print("[1/4] 打开页面, 提取 ytInitialPlayerResponse ...")
    try:
        info = extract_info(opener, args.url, cookies_file=args.cookies)
    except Exception as e:
        print(f"提取失败: {e}")
        print("常见原因: 被机器人验证拦 -> 用浏览器插件导出 youtube.com 的 cookies.txt 后加 --cookies 重试")
        return 1
    print(f"      {info.title}  (时长 {info.duration // 60}分{info.duration % 60}秒, {len(info.formats)} 条轨)")

    qualities = info.qualities()
    if not qualities:
        print("没有视频轨, 退出。")
        return 1
    print("[2/4] 可选清晰度: " + " / ".join(f"{h}p" for h in qualities))

    if args.quality is None:
        for i, h in enumerate(qualities, 1):
            print(f"        {i}. {h}p")
        choice = input("      输入序号选择: ").strip()
        if not choice.isdigit() or not (1 <= int(choice) <= len(qualities)):
            print("序号不对, 退出。")
            return 1
        height = qualities[int(choice) - 1]
    elif args.quality == "best":
        height = qualities[0]
    else:
        height = int(args.quality)

    try:
        video, audio = info.pick(height)
    except ExtractError as e:
        print(f"选轨失败: {e}")
        return 1
    print(f"      选中: 视频 itag {video.itag} ({video.height}p, {format_bytes(video.content_length)})"
          + (f" + 音频 itag {audio.itag} ({format_bytes(audio.content_length)})" if audio else " (合流轨, 含音频)"))

    os.makedirs(args.outdir, exist_ok=True)
    base = os.path.join(args.outdir, sanitize_filename(info.title))
    ext = "mp4" if "mp4" in video.mime_type else "webm"
    video_path = f"{base}.video.{ext}"
    audio_path = f"{base}.audio.m4a" if audio else None
    output = f"{base}_{video.height}p.mp4"

    try:
        if video.is_sabr or (audio and audio.is_sabr):
            print("[3/4] SABR 协议拉取音视频轨 ...")
            download_via_sabr(
                args.url, video.itag, audio.itag,
                video_path, audio_path, cookies_file=args.cookies,
            )
        else:
            print("[3/4] 分片下载视频轨 ...")
            download_file(opener, video.url, video_path, workers=args.workers)
            if audio:
                print("      分片下载音频轨 ...")
                download_file(opener, audio.url, audio_path, workers=args.workers)
        print("[4/4] ffmpeg 合并音画 ...")
        merge_av(video_path, audio_path, output)
    except (DownloadError, MergeError, RuntimeError) as e:
        print(f"失败: {e}")
        print("已下好的分片保留在 .parts 目录里, 重新运行可续传。")
        return 1

    for p in (video_path, audio_path):
        if p and os.path.exists(p):
            os.remove(p)
    print(f"完成 ✔ {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
