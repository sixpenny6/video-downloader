# 万能视频下载器

## [下载 Windows 安装包（.exe，约 89 MiB）](https://github.com/sixpenny6/video-downloader/releases/download/v1.8.1-links/Video-Downloader-1.8.1-links-Setup-x64.exe)

**1.8.1-links 分享链接版** · Windows 10 / 11 64 位 · 已包含 FFmpeg，无需另装 Python。

下载后双击安装。打开软件，复制视频分享链接，点击 **粘贴并下载**。

[使用说明](使用说明.md) · [全部版本](https://github.com/sixpenny6/video-downloader/releases) · [SHA-256 校验文件](https://github.com/sixpenny6/video-downloader/releases/download/v1.8.1-links/video-SHA256SUMS.txt)

## 软件简介

可以直接粘贴整段分享文字，程序会提取链接、去重并分别建立任务。下载前可以从网站返回的格式中选择画质。

本仓库提供 **1.8.1-links 分享链接版** 的 Python 源码、测试和 Windows 打包脚本。它基于 1.8.1 独立整理，不含微信视频号抓取、证书安装和解密功能。请仅保存自己有权下载的内容，并遵守网站条款。

## 功能

- 识别抖音、小红书和 B 站等分享链接，其他网站由 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 处理。网站改版、网络环境和账号权限会影响可用性。
- 按次选择画质或预设分辨率，支持播放列表、仅音频、任务取消与重新下载。
- 可选账号登录、剪贴板监听、并发任务数和浅色或深色界面。
- 使用 [FFmpeg](https://ffmpeg.org/) 合并音视频、导出 MP3 或进行播放兼容转换。

GitHub 的 **Code → Download ZIP** 提供源码。直接安装请用页面顶部的 `.exe` 链接。

## 从源码启动

准备带 Tk 的 Python 3.12 x64，在仓库根目录打开 PowerShell。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

如需合并音视频，请将 `ffmpeg.exe` 和 `ffprobe.exe` 所在目录加入 PATH，或把它们和所需的 DLL 放在项目根目录下的 `ffmpeg\`。部分网站的登录依赖 Microsoft Edge。

## 离线检查

```powershell
.\.venv\Scripts\python.exe tests\test_engine.py
.\.venv\Scripts\python.exe tests\test_site_login.py
.\.venv\Scripts\python.exe tests\gui_offline.py
```

这些测试使用模拟数据或临时目录，覆盖链接提取、画质选择、登录状态隔离、界面导航和任务列表。另有 `tests/gui_smoke.py` 用来手动测试真实链接，会联网并把文件保存到 `test-output\gui`。

## 构建 Windows 程序

在独立的虚拟环境里安装构建依赖。发布脚本需要 FFmpeg 共享版，下载脚本会访问 GitHub 并把文件解压到 `vendor\ffmpeg`。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -I tools\fetch_ffmpeg.py
.\build.ps1
.\release.ps1 -NoBuild
```

程序目录为 `dist\万能视频下载器`，发布压缩包和 SHA-256 校验文件在 `release\`。如果上游已替换 FFmpeg 构建，请先核对下载脚本中的版本、来源和许可文件。第三方组件按各自许可证使用。

## 隐私

设置和登录状态默认写在程序旁的 `data\`，也可通过 `VDL_DATA_DIR` 指定独立目录。程序目录不可写时，软件会尝试用户目录等备用位置。Cookie 可以代表你的登录身份，请勿分享数据目录、浏览器配置或运行中的程序文件夹。提交问题前请删去日志中的私人链接、令牌和本机路径。
