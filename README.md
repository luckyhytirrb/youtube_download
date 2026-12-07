# youtube-downloader（按网页加载原理实现）

不依赖 yt-dlp，只用 Python 标准库，把 YouTube 网页自己的加载流程复刻成下载流程。

## 原理对应

| 网页播放时做的事 | 本项目对应的模块 |
|---|---|
| 打开 watch 页，HTML 里内嵌 `ytInitialPlayerResponse` | `ytdl/extractor.py` 按大括号配平抠出这段 JSON |
| 播放数据在 `streamingData.formats / adaptiveFormats`，音画分离 | `extractor.VideoInfo.pick()` 按清晰度选视频轨 + 音频轨 |
| 地址藏在 `signatureCipher` 里，要用 `base.js` 的签名函数解 | `ytdl/cipher.py` 从 base.js 解析 reverse/splice/swap 操作序列并在 Python 里重放 |
| 播放器向 `*.googlevideo.com/videoplayback` 发 Range 请求分段取流（MSE 拼播） | `ytdl/segment.py` 先 `Range: bytes=0-0` 探总大小，切段、多线程并发下载、按序拼合 |
| 浏览器里音画两轨同步播放 | `ytdl/merge.py` 用 `ffmpeg -c copy` 把两轨封装成一个 mp4（不重编码） |

## 运行

准备：Python 3.10+，ffmpeg 在 PATH 里（`ffmpeg -version` 能运行）。不用 pip 装任何东西。

```bash
python main.py "https://www.youtube.com/watch?v=jCqcZEKMKFs"
python main.py "链接" -q 1080            # 指定清晰度（高度），或 -q best
python main.py "链接" -q 720 -w 16       # 16 路分片并发
```

被机器人验证拦住时：用浏览器插件（如 Get cookies.txt LOCALLY）导出 youtube.com 的
cookies.txt，放到本目录后加参数：

```bash
python main.py "链接" -q 1080 --cookies cookies.txt
```

## 特性

- 按清晰度选轨：同高度优先 MP4 容器（兼容性），没有该档位时自动降到下一档
- 分片并发 + 断点续传：每段一个 `.parts/xxxxx.part` 文件，下完且大小正确的段跳过；
  中断后重新运行接着下
- 签名地址约 6 小时过期，下载回 403 时重新运行即可（会重新提取新地址）

## 已知边界（诚实说明）

- `n` 参数未做变换：YouTube 用它限速，不处理的影响是可能下载偏慢，不影响能否下
- 需要登录/年龄限制的视频必须带 `--cookies`
- YouTube 改版 `base.js` 后解签规则可能失效，需要跟着更新 `cipher.py` 的解析，
  这是所有同类工具的固有维护成本
- SABR（服务器端自适应）是网页播放器现在实际用的协议，本项目走的是
  `streamingData` 里的直连分段地址，效果等价：同一批分段、同一批服务器

## 测试

```bash
python -m unittest discover -s tests -v
```
离线测试覆盖：范围切分、时间解析、仿 base.js 的解签重放、JSON 抠取、选轨策略。

## 结构

```
main.py               命令行入口（选清晰度 -> 下载 -> 合并）
ytdl/extractor.py     提取 ytInitialPlayerResponse 和格式列表
ytdl/cipher.py        signatureCipher 解签
ytdl/segment.py       Range 分片并发下载 + 拼合
ytdl/merge.py         ffmpeg 合并音画
ytdl/http_util.py     标准库 HTTP + cookies.txt 支持
ytdl/utils.py         时间/文件名/范围切分工具
tests/test_project.py 离线单元测试
```
