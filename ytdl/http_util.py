# -*- coding: utf-8 -*-
"""零依赖 HTTP (只用标准库 urllib)。可带 Netscape 格式 cookies.txt。"""
import http.cookiejar
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def make_opener(cookies_file=None):
    handlers = []
    if cookies_file:
        jar = http.cookiejar.MozillaCookieJar(cookies_file)
        # 不能用 jar.load():
        # 1) 它按系统默认编码打开文件, 中文 Windows 是 GBK, cookies.txt 是 UTF-8 会报错;
        # 2) 标准库 _really_load 会把 #HttpOnly_ 开头的行当注释跳过, 丢掉关键会话 Cookie。
        import io
        with open(cookies_file, encoding="utf-8", errors="replace") as f:
            cleaned = "".join(
                line[len("#HttpOnly_"):] if line.startswith("#HttpOnly_") else line
                for line in f
            )
        jar._really_load(io.StringIO(cleaned), cookies_file, True, True)
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    return urllib.request.build_opener(*handlers)


def fetch_text(opener, url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with opener.open(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")
