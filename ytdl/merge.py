# -*- coding: utf-8 -*-
"""合并: 视频轨 + 音频轨 -> 一个 mp4。只是换容器 (-c copy), 不重新编码, 无损且快。"""
import shutil
import subprocess


class MergeError(Exception):
    pass


def merge_av(video_path, audio_path, output_path):
    if shutil.which("ffmpeg") is None:
        raise MergeError("找不到 ffmpeg, 先安装并确认 ffmpeg -version 能运行")
    if audio_path is None:
        shutil.copyfile(video_path, output_path)
        return output_path
    cmd = ["ffmpeg", "-y", "-i", video_path, "-i", audio_path,
           "-c", "copy", output_path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise MergeError("ffmpeg 合并失败:\n" + result.stderr[-2000:])
    return output_path
