# FormatBox · 本地格式转换器

一个**完全在本地运行、不联网**的格式转换桌面程序。视频、音频、图片、文档、电子书、字幕，六类格式互转。

Windows 桌面应用，界面用 WebView2 渲染，后端驱动本机的 FFmpeg / LibreOffice / Calibre 完成实际转换。

## 下载

到 [Releases](https://github.com/Seictet/FormatBox/releases) 页面下载：

| 文件 | 说明 |
|---|---|
| `FormatBox-Setup-x.y.z.exe` | **安装器**（推荐）。装完开始菜单和桌面有快捷方式，可从"添加或删除程序"里卸载。 |
| `FormatBox-portable.zip` | **便携版**。解压到任意文件夹，双击 `FormatBox.exe` 即可用，不写注册表。适合放 U 盘。 |
| `FormatBox-source.zip` | 源码包。给想自己改的人。 |

## 能做什么

| 类别 | 输入 | 输出 |
|---|---|---|
| 视频 | mp4 / mkv / mov / avi / webm / flv / wmv / m4v / ts | MP4、MKV、WEBM、GIF |
| 音频 | 同上（视频也能抽音轨） | MP3、M4A、FLAC、WAV |
| 图片 | jpg / png / webp / bmp / tiff / gif | JPG、PNG、WEBP、BMP、PDF |
| 文档 | doc / docx / rtf / odt / txt / html / pdf | PDF、DOCX、TXT、HTML、ODT、RTF |
| 电子书 | epub / mobi / azw3 / fb2 / lit / pdb | EPUB、MOBI、AZW3、PDF、DOCX、TXT、RTF |
| 字幕 | srt / vtt / ass / ssa | SRT、VTT、TXT |

另外还有：

- **视频压缩**：H.265 重编码，三档强度（轻压 / 标准 / 强力）。压完反而更大时会自动放弃并保留原文件。
- **视频转 GIF**：两段式调色板生成，画面不糊。
- **字幕转纯文本**：只留台词，丢掉时间轴和 `<i>`、`{\an8}` 之类的样式标记。

## 不能做什么（说清楚，不吹）

- **不转换有 DRM 加密的电子书**。程序会检测并明确告诉你，不会产出半成品。
- **电子书转 HTML / ODT 不行**。Calibre 实测做不出这两个，程序会直接拦住并说明原因，不会假装能转然后失败。
- **不联网**，所以没有在线翻译字幕、云端 OCR、AI 增强这类功能。
- 转换质量取决于背后的引擎。FFmpeg 转视频是重编码（有损），不是无损封装。

## 运行需要什么

程序本身不打包这些引擎（LibreOffice 约 700 MB、Calibre 约 400 MB，且有大量系统和注册表依赖，直接复制通常跑不起来），需要你的电脑上装有：

| 工具 | 管什么 | 安装 |
|---|---|---|
| **FFmpeg** | 视频、音频、图片、GIF | `winget install --id Gyan.FFmpeg` |
| **LibreOffice** | 文档互转、图片转 PDF | `winget install --id TheDocumentFoundation.LibreOffice` |
| **Calibre** | 电子书互转 | `winget install --id calibre.calibre` |

程序会自己找这三个工具：先查常见安装位置，再查系统 PATH，然后查注册表，最后扫常见目录。装在非标准位置也能认出来。

**只有字幕互转（srt ↔ vtt ↔ txt）是纯 Python 实现，不装任何东西也能用。**

缺哪个，界面日志里会直接告诉你缺什么、给什么安装命令，点转换会被拦下来，不会崩溃、不会产生损坏文件。

## 从源码运行

```bash
pip install pywebview
python webui.py
```

需要的 Python 包只有 `pywebview`。其余全部调用外部命令。

## 打包成 exe

```bash
pip install pyinstaller
python build_exe.py
```

产物在 `dist/FormatBox/`。

设计上的两个选择：

- **不用 `--onefile`**。单文件模式每次启动都要把 28 MB 解压到临时目录，慢几秒，而且容易被杀毒软件误报。目录模式启动快、行为可预期。
- **界面文件 `app.html` 打进程序包**，不散落在外面。放外面容易被误删、被旧同名文件覆盖，导致白屏。

改动分两种情况：

- **只改界面文字/颜色**：直接编辑程序目录下的 `_internal\app.html`，存盘重开程序就生效，不用重新打包。
- **改 `.py` 逻辑**：需要重新运行 `build_exe.py`。

## 自检

程序内置两个命令行自检入口，遇到问题可以先跑它们定位：

```bash
FormatBox.exe --selftest        # 检查模块、界面文件、三个外部工具是否齐全
FormatBox.exe --test-convert    # 真实跑一次字幕转换和 txt→pdf，验证链路通畅
FormatBox.exe --smoke           # 起真窗口，走完整 JS 桥调用链，做一次端到端转换
```

`--smoke` 会真的开窗口、真的调接口、真的产出一个 PDF，是最彻底的一条。它跑完窗口会自动关掉，并把结果写到 `%TEMP%\FormatBox-smoke结果.txt`。

## 代码结构

| 文件 | 职责 |
|---|---|
| `webui.py` | 程序入口。pywebview 窗口 + Python↔JS 桥 + 任务线程 + 三个自检入口 |
| `app.html` | 全部界面。等轴测立方体、三栏布局、日志区、进度条 |
| `dconv.py` | 转换路由。判断「这个源格式 + 这个目标格式」该交给哪个引擎 |
| `convert.py` | FFmpeg 视频/音频转码 |
| `shrink.py` | H.265 视频压缩，三档预设 |
| `img.py` | FFmpeg 图片转码，含透明底转白底处理 |
| `gif.py` | 视频↔GIF，调色板两段式 |
| `doc.py` | LibreOffice 文档转换 |
| `book.py` | Calibre 电子书转换，含 DRM 检测 |
| `sub.py` | SRT/VTT/ASS 解析与写出，纯 Python |
| `locate.py` | 外部程序查找（固定路径 → PATH → 注册表 → 目录扫描） |
| `build_exe.py` | PyInstaller 打包脚本 |
| `panel-3d.html` | 早期的等轴测面板原型，界面观感的来源 |
| `logo.html` / `logo-simple.html` | 图标源文件（SVG） |

## 几个实现细节（踩过坑的地方）

- **递归崩溃**：`Api` 类里如果放公开属性指向窗口对象（`self.win`），pywebview 会递归遍历它的整个 .NET 对象图直到栈溢出。属性名必须以下划线开头（`self._win`），因为 pywebview 遍历时会跳过下划线开头的名字。
- **JS 调用永久卡死**：不要在后台线程里调 `evaluate_js`。它的实现里有个信号量，如果 JS 返回的不是合法 JSON，回调不触发、信号量永不释放，整个后台线程死锁。本项目的做法是后台线程只往事件队列里写，网页侧主动轮询取。
- **对话框卡死**：不要在 JS 回调里创建 tkinter 窗口。pywebview 每个 JS 调用都在新线程里执行，而 tkinter 在 Windows 上必须在主线程建窗口。用 `win.create_file_dialog()` 代替。
- **拖拽拿不到路径**：WebView2 里 `File.path` 不存在（那是 Electron 的私有属性）。路径只能由 Python 侧通过 `Element.on('drop')` 拿到，网页自己 `addEventListener('drop')` 永远是空的。
- **界面改了不生效**：pywebview 通过内部 http 服务器分发本地文件，WebView2 按 URL 缓存。`_page_url()` 给 URL 拼上 `?v=<文件修改时间>` 来破缓存。
- **启动越来越慢**：pywebview 默认 `private_mode=True`，每次启动在 `%TEMP%` 新建一个随机命名的 WebView2 用户数据目录，且从不清理。改成固定 `storage_path` 后缓存目录只有一个。

## 许可

个人项目，自用为主。里面的实现随便看随便改。