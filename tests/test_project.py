# -*- coding: utf-8 -*-
"""离线单元测试: 不联网, 验证切分/解签/JSON抠取/选轨四个核心逻辑。
运行: python -m unittest discover -s tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ytdl.utils import split_range, parse_time
from ytdl.cipher import Cipher
from ytdl.extractor import extract_player_response, VideoInfo, Format
from ytdl.http_util import make_opener
from ytdl.node_bridge import extract_video_id


class TestUtils(unittest.TestCase):
    def test_split_range(self):
        self.assertEqual(split_range(10, 4), [(0, 3), (4, 7), (8, 9)])
        self.assertEqual(split_range(8, 4), [(0, 3), (4, 7)])
        self.assertEqual(split_range(1, 100), [(0, 0)])

    def test_parse_time(self):
        self.assertEqual(parse_time("1:08:01"), 4081)
        self.assertEqual(parse_time("4081"), 4081)


# 一段仿 base.js 的签名函数: 操作序列 = swap(3) -> reverse -> splice(2) -> swap(5)
FAKE_JS = r"""
var AB={x1:function(a,b){var c=a[0];a[0]=a[b%a.length];a[b%a.length]=c},
x2:function(a){a.reverse()},
x3:function(a,b){a.splice(0,b)}};
var sigFn=function(a){a=a.split("");AB.x1(a,3);AB.x2(a);AB.x3(a,2);AB.x1(a,5);return a.join("")};
"""


class TestCipher(unittest.TestCase):
    def test_decipher_matches_manual(self):
        sig = "0123456789ABCDEF"
        chars = list(sig)
        # 手工重放: swap(3)
        chars[0], chars[3] = chars[3], chars[0]
        chars.reverse()
        del chars[:2]
        idx = 5 % len(chars)
        chars[0], chars[idx] = chars[idx], chars[0]
        expected = "".join(chars)
        self.assertEqual(Cipher(FAKE_JS).decipher(sig), expected)


class TestExtractor(unittest.TestCase):
    def test_extract_json_with_braces_in_strings(self):
        html = 'xxx var ytInitialPlayerResponse = {"a":{"t":"有{括号}和\\"引号"},"n":1}; var ytInitialData = {}'
        data = extract_player_response(html)
        self.assertEqual(data["n"], 1)
        self.assertIn("{括号}", data["a"]["t"])

    def test_pick_quality_and_audio(self):
        def fmt(itag, mime, h, br, audio=False, video=True):
            return Format(itag=itag, mime_type=mime, height=h, bitrate=br,
                          has_video=video, has_audio=audio, url="u")
        info = VideoInfo("id", "t", formats=[
            fmt(137, "video/mp4", 1080, 4000),
            fmt(399, "video/webm", 1080, 5000),
            fmt(136, "video/mp4", 720, 2000),
            fmt(140, "audio/mp4", None, 128, audio=True, video=False),
            fmt(251, "audio/webm", None, 160, audio=True, video=False),
        ])
        self.assertEqual(info.qualities(), [1080, 720])
        v, a = info.pick(1080)
        self.assertEqual(v.itag, 137)   # 兼容优先: 同高度选 mp4 而非码率更高的 webm
        self.assertEqual(a.itag, 140)   # 音频优先 m4a
        v2, _ = info.pick(900)          # 没有 900p -> 降到 720p
        self.assertEqual(v2.itag, 136)


class TestNodeAndCookies(unittest.TestCase):
    def test_extract_video_id(self):
        self.assertEqual(extract_video_id("https://www.youtube.com/watch?v=0sNzUl2JVZQ&t=28s"), "0sNzUl2JVZQ")
        self.assertEqual(extract_video_id("https://youtu.be/jCqcZEKMKFs"), "jCqcZEKMKFs")
        self.assertEqual(extract_video_id("jCqcZEKMKFs"), "jCqcZEKMKFs")

    def test_httponly_cookie_loading(self):
        import tempfile
        content = "# Netscape HTTP Cookie File\n#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t1893456000\t__Secure-1PSIDTS\tabc123\n"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, suffix=".txt") as f:
            f.write(content)
            path = f.name
        try:
            opener = make_opener(path)
            jar = next(h.cookiejar for h in opener.handlers if hasattr(h, "cookiejar"))
            names = [c.name for c in jar]
            self.assertIn("__Secure-1PSIDTS", names)
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
