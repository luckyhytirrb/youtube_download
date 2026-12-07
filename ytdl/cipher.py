# -*- coding: utf-8 -*-
"""
签名解码: 对应网页加载原理里的第 3 步。

streamingData 里很多格式没有明文 url, 只有 signatureCipher:
    s=<被搅乱的签名>&sp=sig&url=<googlevideo地址>
搅乱规则写在播放器 base.js 里: 一个签名函数对字符串做一串
reverse(翻转) / splice(删前N个) / swap(首字符与第N个交换) 操作。
本模块从 base.js 里把这串操作解析出来, 在 Python 里重放一遍,
得到真签名, 再拼回 url。这正是 yt-dlp 等工具的核心动作之一。

注: url 里还有一个 n 参数也由 base.js 的函数变换, 不变换的后果
只是被限速 (下载慢), 不影响能否下载, 本项目保留原值不处理。
"""
import re
import urllib.parse


class CipherError(Exception):
    pass


_OP_PATTERNS = {
    "reverse": lambda body: "reverse" in body,
    "splice": lambda body: "splice" in body,
    # swap 的典型写法: var c=a[0];a[0]=a[b%a.length];a[b%a.length]=c
    "swap": lambda body: "%a.length" in body.replace(" ", "") or "% a.length" in body,
}


class Cipher:
    def __init__(self, js_code):
        self.js = js_code
        self._sig_ops = None  # [(op_name, arg_or_None), ...]

    # ---------- 签名函数定位 ----------
    def _find_sig_function(self):
        """
        签名函数的特征: 形参 a, 函数体以 a=a.split("") 开头,
        然后是一串 辅助对象.方法(a,数字) 调用, 最后 a.join("")。
        返回 (辅助对象名, [(方法名, 参数), ...])
        """
        pattern = re.compile(
            r"=\s*function\s*\(\s*(?P<arg>[a-zA-Z0-9_$]+)\s*\)\s*"
            r"\{\s*(?P=arg)\s*=\s*(?P=arg)\.split\(\s*\"\"\s*\)\s*;"
            r"(?P<body>.*?)"
            r"return\s+(?P=arg)\.join\(\s*\"\"\s*\)",
            re.DOTALL,
        )
        m = pattern.search(self.js)
        if not m:
            raise CipherError("在 base.js 里没找到签名函数 (YouTube 可能改版了)")
        body = m.group("body")
        calls = re.findall(
            r"([a-zA-Z0-9_$]+)\.([a-zA-Z0-9_$]+)\(\s*[a-zA-Z0-9_$]+\s*(?:,\s*(\d+)\s*)?\)",
            body,
        )
        if not calls:
            raise CipherError("签名函数里没解析出操作序列")
        obj_name = calls[0][0]
        steps = [(method, int(arg) if arg else None) for _, method, arg in calls]
        return obj_name, steps

    def _find_helper_ops(self, obj_name):
        """解析辅助对象 var OBJ={k1:function(a,b){...}, k2:...}, 把方法名映射到 reverse/splice/swap"""
        m = re.search(
            r"var\s+" + re.escape(obj_name) + r"\s*=\s*\{(?P<body>.*?)\};",
            self.js, re.DOTALL,
        )
        if not m:
            raise CipherError(f"没找到签名辅助对象 {obj_name}")
        entries = re.findall(
            r"([a-zA-Z0-9_$]+)\s*:\s*function\s*\([^)]*\)\s*\{(.*?)\}", m.group("body")
        )
        mapping = {}
        for key, body in entries:
            for op_name, test in _OP_PATTERNS.items():
                if test(body):
                    mapping[key] = op_name
                    break
        if not mapping:
            raise CipherError("辅助对象里没识别出任何操作")
        return mapping

    # ---------- 执行 ----------
    def decipher(self, sig):
        if self._sig_ops is None:
            obj_name, steps = self._find_sig_function()
            mapping = self._find_helper_ops(obj_name)
            self._sig_ops = []
            for method, arg in steps:
                if method not in mapping:
                    raise CipherError(f"辅助对象方法 {method} 无法识别")
                self._sig_ops.append((mapping[method], arg))
        chars = list(sig)
        for op, arg in self._sig_ops:
            if op == "reverse":
                chars.reverse()
            elif op == "splice":
                del chars[:arg]
            elif op == "swap":
                idx = arg % len(chars)
                chars[0], chars[idx] = chars[idx], chars[0]
        return "".join(chars)

    def decipher_url(self, signature_cipher):
        """signatureCipher 字符串 -> 拼好签名的 googlevideo 完整地址"""
        qs = urllib.parse.parse_qs(signature_cipher)
        url = qs["url"][0]
        sig = qs["s"][0]
        sp = qs.get("sp", ["sig"])[0]
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}{sp}={urllib.parse.quote(self.decipher(sig), safe='')}"
