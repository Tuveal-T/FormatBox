# -*- coding: utf-8 -*-
"""
FormatBox 主界面（pywebview + 网页版）

网页（app.html）负责长相，Python 负责转换：
  - 选文件：网页里点「选择文件」或把文件拖进窗口（拖拽路径由网页侧拿到）
  - 转换 / 压缩：复用 dconv / shrink 模块，在后台线程跑，
    日志写进事件队列，网页每 300ms 轮询取走显示。
全程本机转换，文件不上传。外部命令全部以参数列表方式传递，不拼接 shell 字符串。

启动：双击 启动 FormatBox.bat，或 python webui.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import webview

import dconv
import shrink as shrink_mod


def _app_dir() -> Path:
    """程序可写入的目录（写自检结果之类的文件用）。

    打包成 exe 后 __file__ 指向 PyInstaller 解压出来的临时目录（_MEIPASS），
    程序一关就没了，所以这里取 exe 自己所在的目录。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _res_dir() -> Path:
    """随程序一起发布的只读资源（app.html、图标）所在目录。

    这些文件是**打进 exe 里**的：它们不会被人手工改，放在外面反而容易被
    挪走、被误删、被旧的同名文件覆盖，结果就是启动后白屏（真踩过这个坑）。
    PyInstaller 把它们解包到 sys._MEIPASS；源码运行时就是脚本所在目录。
    """
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent


APP_DIR = _app_dir()
RES_DIR = _res_dir()

# 视频压缩只认这些后缀（音频/字幕等压不了）
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv", ".m4v", ".ts"}

# 事件队列：后台线程把日志/进度放进来，网页轮询取走。
# 不从工作线程直接调 evaluate_js（某些 pywebview 版本上不可靠，会丢日志）。
#
# 每条事件都带 task（本次任务的编号）。队列是所有任务共享的，若按"队首 id > since"
# 过滤，两个任务同时跑时后一个任务的事件会被前一个的 done 一起吞掉；
# 所以 poll 必须按 task 精确过滤。
EVENTS = deque()
_SEQ = [0]
_TASK = [0]


def _emit(evt: dict, task: int | None = None):
    evt["id"] = _SEQ[0]
    _SEQ[0] += 1
    if task is not None:
        evt["task"] = task
    EVENTS.append(evt)


def _log(text, cls="", task: int | None = None):
    _emit({"type": "log", "text": text, "cls": cls}, task)


# ── 拖拽进来的文件路径 ──
# 网页里的 File 对象没有路径（那是 Electron 的私有属性，WebView2 没有）。
# pywebview 能拿到真实路径，但只有通过 Python 侧的 Element.on('drop') 注册监听时
# 才会把路径塞进事件里；网页自己 addEventListener 是拿不到的。
# 所以这里注册一个 Python 监听，把路径收进 DROPPED，网页再取走。
DROPPED = deque()


def _on_drop(event):
    files = (event.get("dataTransfer") or {}).get("files") or []
    for f in files:
        p = f.get("pywebviewFullPath") if isinstance(f, dict) else None
        if p:
            DROPPED.append(p)


def _wire_drop(win) -> bool:
    """在页面 body 上注册 drop 监听。页面可能还没加载完，所以重试几次。"""
    for _ in range(40):
        try:
            body = win.dom.get_element("body")
            if body is not None:
                body.on("drop", _on_drop)
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


class Api:
    """网页通过 window.pywebview.api.xxx() 调这些方法。"""

    def __init__(self):
        # 必须是私有名：pywebview 注入桥时用 dir(Api) 递归展开每个公开属性
        # （webview/util.py get_functions），遇到 Window 对象就会顺着
        # .native.AccessibilityObject.Owner... 一路爬到底层 .NET 对象图，
        # 直到 RecursionError 才停，控制台刷出几百个 ".A.A.A…"。
        # 以下划线开头会被跳过，所以窗口引用一律存 _win。
        self._win = None  # create_window 之后由 main() 填上
        self._maximized = False

    # ── 界面用的对话框 ──
    def pick_files(self):
        """多选文件对话框。用 pywebview 原生对话框：
        不用 tkinter —— tkinter 必须在主线程建窗口，而本方法运行在
        pywebview 的工作线程里，会在 Windows 上直接把界面卡死（未响应）。
        """
        exts = sorted(dconv.MEDIA_INPUTS | dconv.IMAGE_INPUTS | dconv.SUB_INPUTS
                      | set(dconv.EXPORT_FILTERS) | set(dconv.BOOK_SUPPORTED))
        pattern = ";".join("*" + e for e in exts)
        file_types = (f"支持的文件 ({pattern})", "所有文件 (*.*)")
        try:
            paths = self._win.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=True,
                file_types=file_types,
            )
        except Exception:
            return []
        return list(paths) if paths else []

    def quit(self):
        if self._win:
            self._win.destroy()

    def minimize(self):
        if self._win:
            self._win.minimize()

    def toggle_maximize(self):
        if not self._win:
            return
        # 自己维护最大化状态：pywebview 的 window.state 在无边框窗口上不可靠
        if self._maximized:
            self._win.restore()
            self._maximized = False
        else:
            self._win.maximize()
            self._maximized = True

    def check_deps(self):
        """检查三个外部工具在不在。"""
        return {
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "libreoffice": dconv.find_soffice() is not None,
            "calibre": dconv.find_calibre() is not None,
        }

    # ── 取走拖拽进来的路径 ──
    def take_dropped(self):
        out = []
        while DROPPED:
            out.append(DROPPED.popleft())
        return out

    # ── 网页轮询：取走这个任务的事件 ──
    def poll(self, task=0, since=-1):
        """只返回 task 这个任务、id 大于 since 的事件。

        按任务号过滤是必须的：队列是全局共享的，两个任务同时跑时，
        如果只按 id 过滤，后一个任务的 done 会被前一个任务的 done 一起丢掉，
        界面就永远等不到结束（BUG-2）。

        since 默认 -1 而不是 0：事件 id 从 0 开始，默认 0 会把第一条吞掉。
        """
        out = []
        keep = deque()
        while EVENTS:
            e = EVENTS.popleft()
            if e.get("task") != task:
                keep.append(e)       # 别顺手扔掉别的任务的事件
            elif e["id"] > since:
                out.append(e)
        EVENTS.extend(keep)
        return out

    # ── 转换（后台线程）──
    def convert(self, files, target, opts):
        task = _TASK[0]
        _TASK[0] += 1
        # 传进来的可能是一个路径字符串（命令行/脚本调用时很自然），
        # 直接 list() 会把它拆成一个个字符，最后报一堆"找不到文件：C"。
        if isinstance(files, str):
            files = [files]
        elif files is None:
            files = []
        threading.Thread(
            target=self._run_convert,
            args=(list(files), target, opts or {}, task),
            daemon=True,
        ).start()
        return task

    def _run_convert(self, files, target, opts, task):
        try:
            self._run_convert_inner(files, target, opts or {}, task)
        except Exception as e:  # 参数异常等意外：不能让线程静默死掉
            _log(f"[失败] 转换线程异常：{type(e).__name__} {e}", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)

    def _run_convert_inner(self, files, target, opts, task):
        target = "." + str(target).lower().lstrip(".")
        tname = target.lstrip(".")  # 显示用：不带点
        args = SimpleNamespace(
            size=int(opts.get("size") or 0),
            width=int(opts.get("width") or 480),
            fps=int(opts.get("fps") or 12),
            start=float(opts.get("start") or 0.0),
            duration=float(opts.get("duration") or 0.0),
        )
        ok = fail = skip = 0

        if target not in dconv.ALL_TARGETS:
            _log(f"不支持的目标格式：{tname}", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)
            return

        if not files:
            _log("没有选中任何文件", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)
            return

        # 依赖预检：缺哪个工具就提前说清楚，别等点到一半才报错
        if target in dconv.EXPORT_FILTERS and dconv.find_soffice() is None:
            _log("文档转换需要 LibreOffice，但没找到。安装：winget install --id TheDocumentFoundation.LibreOffice", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)
            return
        if target in dconv.BOOK_SUPPORTED and dconv.find_calibre() is None:
            _log("电子书转换需要 Calibre，但没找到。安装：winget install --id calibre.calibre", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)
            return

        for i, raw in enumerate(files):
            src = Path(raw)
            if not src.is_file():
                _log(f"[跳过] 找不到：{raw}", "warn", task)
                skip += 1
                continue
            if src.suffix.lower() == target:
                _log(f"[跳过] {src.name} 已经是 {tname}", "warn", task)
                skip += 1
                continue
            reason = dconv.check_pair(src.suffix.lower(), target)
            if reason:
                _log(f"[跳过] {src.name}：{reason}", "warn", task)
                skip += 1
                continue

            _emit({"type": "progress", "value": round(i / len(files) * 100)}, task)
            _log(f"=== {src.name} → {tname} ===", "", task)
            try:
                produced = dconv.route(src, target, args)
                _log(f"[完成] {produced}", "ok", task)
                ok += 1
            except SystemExit:
                _log(f"[失败] {src.name}（外部工具报错）", "fail", task)
                fail += 1
            except ValueError as e:
                _log(f"[失败] {src.name}：{e}", "fail", task)
                fail += 1
            except Exception as e:  # 兜底：任何意外错误都不该让界面卡死
                _log(f"[失败] {src.name}：{type(e).__name__} {e}", "fail", task)
                fail += 1

        _emit({"type": "done", "ok": ok, "fail": fail, "skip": skip}, task)

    # ── 压缩（后台线程）──
    def shrink(self, files, level):
        task = _TASK[0]
        _TASK[0] += 1
        if isinstance(files, str):
            files = [files]
        elif files is None:
            files = []
        threading.Thread(
            target=self._run_shrink,
            args=(list(files), level, task),
            daemon=True,
        ).start()
        return task

    def _run_shrink(self, files, level, task):
        try:
            self._run_shrink_inner(files, level, task)
        except Exception as e:
            _log(f"[失败] 压缩线程异常：{type(e).__name__} {e}", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)

    def _run_shrink_inner(self, files, level, task):
        if level not in shrink_mod.PRESETS:
            _log(f"未知的压缩档位「{level}」，可选：轻压 / 标准 / 强力", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)
            return

        videos = [Path(f) for f in files
                  if Path(f).is_file() and Path(f).suffix.lower() in VIDEO_EXTS]
        others = len(files) - len(videos)
        if others:
            _log(f"[跳过] {others} 个不是视频文件的，压不了", "warn", task)

        if not videos:
            _log("没有可压缩的视频", "fail", task)
            _emit({"type": "done", "ok": 0, "fail": 1, "skip": 0}, task)
            return

        ok = fail = 0
        for i, src in enumerate(videos):
            _emit({"type": "progress", "value": round(i / len(videos) * 100)}, task)
            _log(f"=== 压缩 {src.name}（{shrink_mod.PRESETS[level]['label']}）===", "", task)
            try:
                # shrink 模块内部 print 的话接过来显示在输出条里
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    produced = shrink_mod.shrink(src, level)
                for line in buf.getvalue().splitlines():
                    _log(line, "" if "失败" in line else "sys", task)
                _log(f"[完成] {produced}", "ok", task)
                ok += 1
            except SystemExit as e:
                for line in buf.getvalue().splitlines():
                    _log(line, "sys", task)
                _log(f"[失败] {src.name}：{e}", "fail", task)
                fail += 1
            except Exception as e:
                _log(f"[失败] {src.name}：{type(e).__name__} {e}", "fail", task)
                fail += 1

        _emit({"type": "done", "ok": ok, "fail": fail, "skip": 0}, task)


def _cache_dir() -> Path:
    """WebView2 的固定缓存目录。

    pywebview 默认 private_mode=True，会在 %TEMP% 每次新建一个随机
    WebView2 用户数据目录：导致每次启动都是冷启动（慢），并且这些目录
    从不清理（实测启动几十次会堆出上百 MB）。改成固定目录后可复用缓存，
    启动快且不再产生垃圾。
    """
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    p = Path(base) / "FormatBox" / "webview"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _page_url() -> str:
    """页面地址，带一个随文件修改时间变化的参数。

    pywebview 通过内部 http 服务器分发本地文件（http://127.0.0.1:PORT/app.html），
    WebView2 会按 URL 缓存它。结果是：改了 app.html 但窗口里还是旧页面。
    把文件修改时间拼进查询串，文件一变 URL 就变，缓存自然失效；
    文件没变时 URL 也不变，仍然命中缓存、启动不额外变慢。
    """
    page = RES_DIR / "app.html"
    if not page.is_file():
        raise SystemExit(
            f"程序包里找不到界面文件 app.html。\n"
            f"期望位置：{page}\n\n"
            f"这通常说明 exe 打包不完整，请重新打包；"
            f"或者你把 app.html 放到上面这个路径再启动。"
        )
    try:
        stamp = int(page.stat().st_mtime)
    except OSError:
        stamp = 0
    return f"{page}?v={stamp}"


def _attach_console():
    """让 --windowed 打包出来的 exe 在自检时也能往 cmd 里打印。

    没有这一步，exe 的 stdout 是空的，自检结果会"看不见"。
    """
    if not getattr(sys, "frozen", False):
        return
    try:
        import ctypes
        ctypes.windll.kernel32.AttachConsole(-1)  # -1 = 父进程的控制台
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        sys.stderr = sys.stdout
    except Exception:
        pass


def _report_file(fname: str) -> Path:
    """自检报告写到系统临时目录，不写进程序目录。

    以前写在 exe 旁边，结果交付文件夹里躺着「自检结果.txt」「smoke结果.txt」，
    用户不知道该不该删。（这段注释解释的就是为什么不在 APP_DIR 里）
    """
    return Path(tempfile.gettempdir()) / fname


def _smoke() -> int:
    """真开窗口，由网页侧发起真实桥调用，验证 js_api 桥在打包后仍然是通的。

    为什么非要这一条：递归崩溃（几百行 maximum recursion depth exceeded）发生在
    pywebview 注入 js_api 的那一刻（webview/util.py:180 的 get_functions 递归展开
    Api 的公开属性）。--selftest / --test-convert 直接 SystemExit，根本不建窗口，
    也就永远测不到这条路径。

    这里让网页自己依次调用 check_deps → convert → poll，直到收到 done，
    再把过程写进窗口标题、事件队列和 stderr，由命令行读回来。
    用法：FormatBox.exe --smoke
    """
    _attach_console()
    print("正在启动窗口并等待网页调用桥……")

    # 打包成 --windowed 后 stdout 会被 AttachConsole 引到父进程控制台，
    # 重定向到文件时拿不到内容；所以结论同时写一份到文件，外部以文件和
    # 退出码为准（退出码 0 = 通过）。print 只是给人看。
    rep = []
    verdict = [1]

    def say(s=""):
        rep.append(str(s))
        print(s)

    api = Api()
    created = threading.Event()

    def _watch():
        # 等到窗口真的建好、页面起来之后，再让网页跑一遍桥调用
        for _ in range(200):          # 最多 20 秒
            if webview.windows:
                break
            time.sleep(0.1)
        if not webview.windows:
            say("[失败] smoke：20 秒内窗口没起来")
            verdict[0] = 1
            return
        api._win = webview.windows[0]
        win = api._win

        # 等页面脚本就绪（bridge 注入是异步的，网页里靠 pywebviewready 事件）
        ready = False
        for _ in range(200):
            try:
                ok = win.evaluate_js("typeof pywebview !== 'undefined' "
                                     "&& typeof pywebview.api.check_deps === 'function'")
                if ok:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        if not ready:
            say("[失败] smoke：20 秒内桥没注入")
            verdict[0] = 1
            try:
                win.destroy()
            except Exception:
                pass
            return
        say("[OK] smoke：桥已注入（pywebview.api.check_deps 可调用）")

        # 造一个真文件，由网页侧发起全部调用
        tmp = Path(tempfile.mkdtemp(prefix="fbsmoke_"))
        src = tmp / "smoke.txt"
        src.write_text("FormatBox smoke\n第二行\n", encoding="utf-8")

        # 注意：evaluate_js 内部是 ExecuteScriptAsync，它不会 await Promise，
        # 直接把 async 函数的返回值读回来只会得到 {}。所以这里只负责"点火"，
        # 结果写进 window.__smoke，再由 Python 侧轮询这个全局变量。
        kick = """
        window.__smoke = {done:false, data:null};
        (async () => {
          const out = { steps: [] };
          try {
            const deps = await pywebview.api.check_deps();
            out.steps.push('check_deps -> ' + JSON.stringify(deps));
            const task = await pywebview.api.convert(%s, 'PDF', {size:0, width:480, fps:12});
            out.steps.push('convert -> task ' + task);
            let guard = 0, done = null, logs = [];
            while (guard++ < 400 && !done) {
              await new Promise(r => setTimeout(r, 100));
              const evs = await pywebview.api.poll(task, -1);
              for (const e of evs) {
                if (e.type === 'log') logs.push(e.cls + ':' + e.text);
                if (e.type === 'done') done = e;
              }
            }
            out.steps.push('poll -> ' + JSON.stringify(done));
            out.logs = logs;
            out.ok = !!done && done.ok === 1 && done.fail === 0;
          } catch (err) {
            out.error = String(err && err.stack || err);
            out.ok = false;
          }
          window.__smoke = {done:true, data: JSON.stringify(out)};
        })();
        'kicked';
        """ % json.dumps(str(src))
        win.evaluate_js(kick)

        raw, res = None, {"ok": False, "error": "40 秒内网页没跑完"}
        try:
            for _ in range(400):          # 最多 40 秒
                time.sleep(0.1)
                got = win.evaluate_js("window.__smoke && window.__smoke.done ? window.__smoke.data : ''")
                if isinstance(got, str) and got:
                    raw = got
                    break
            if raw:
                res = json.loads(raw)
        except Exception as e:
            res = {"ok": False, "error": f"{type(e).__name__}: {e}"}

        for s in res.get("steps", []):
            say("  " + s)
            _log("  " + s, "sys")
        for s in res.get("logs", [])[:20]:
            say("  [网页日志] " + s)
            _log("  [网页日志] " + s, "sys")
        if res.get("error"):
            say("  [错误] " + res["error"])
            _log("  [错误] " + res["error"], "fail")

        pdf = tmp / "smoke.pdf"
        pdf_ok = pdf.is_file() and pdf.stat().st_size > 500
        size = pdf.stat().st_size if pdf.is_file() else 0
        say(f"  产物：{pdf}（{'%d 字节' % size if pdf_ok else '没有产出'}）")

        bridge_ok = bool(res.get("ok"))
        final = bridge_ok and pdf_ok
        say("")
        say("桥链路：" + ("通过" if bridge_ok else "失败")
            + "　真实转换：" + ("成功 %d 字节" % size if pdf_ok else "没有产出"))
        say("smoke 结果：" + ("全部通过。" if final else "有失败项，请把上面的内容贴给我。"))
        verdict[0] = 0 if final else 1
        _log("smoke 结果：" + ("全部通过" if final else "有失败"), "sys" if final else "fail")

        # 把结论写进窗口标题，方便外部截图/查标题核对这不是旧进程
        try:
            win.set_title("FormatBox [smoke " + ("PASS" if final else "FAIL") + "]")
        except Exception:
            pass
        time.sleep(1.2)

        shutil.rmtree(tmp, ignore_errors=True)
        try:
            win.destroy()
        except Exception:
            pass
        created.set()

    threading.Thread(target=_watch, daemon=True).start()

    webview.create_window(
        "FormatBox · 本地格式转换器",
        _page_url(),
        js_api=api,
        width=1120,
        height=760,
        frameless=True,
        easy_drag=True,
    )
    webview.start(debug=False, private_mode=False, storage_path=str(_cache_dir()))

    # 窗口循环结束后落盘：--windowed 的 exe 看不到控制台，这是唯一的证据来源
    out_file = _report_file("FormatBox-smoke结果.txt")
    try:
        out_file.write_text("\n".join(rep) + "\n", encoding="utf-8")
        print(f"\n结果已写入 {out_file}")
    except Exception as e:
        print(f"写结果文件失败：{type(e).__name__} {e}")
    return verdict[0]


def _selftest() -> int:
    """不弹窗，只检查打包后各模块是否真的在、外部工具是否找得到。

    打包最容易出的问题是某个子模块没被收进去，而它在界面里要等用户
    点下去才报错。这个自检把问题提前暴露在命令行里。
    用法（在 exe 目录下开 cmd）：FormatBox.exe --selftest
    """
    _attach_console()
    lines = []

    def say(s):
        lines.append(s)
        print(s)

    import importlib
    ok = True
    for name in ("dconv", "convert", "shrink", "doc", "img", "gif", "book", "sub", "locate"):
        try:
            importlib.import_module(name)
            say(f"[OK]   模块 {name}")
        except Exception as e:
            ok = False
            say(f"[失败] 模块 {name}: {type(e).__name__}: {e}")

    page = RES_DIR / "app.html"
    if page.is_file():
        say(f"[OK]   界面文件 app.html（{page.stat().st_size} 字节）")
    else:
        ok = False      # 少了它，窗口一开就是空白，必须算失败
        say(f"[失败] 找不到界面文件 {page}")

    say("[OK]   ffmpeg" if shutil.which("ffmpeg")
        else "[注意] 没找到 ffmpeg —— 视频/音频/图片/GIF 都用不了")
    say("[OK]   LibreOffice" if dconv.find_soffice()
        else "[注意] 没找到 LibreOffice —— 文档转换用不了")
    say("[OK]   Calibre" if dconv.find_calibre()
        else "[注意] 没找到 Calibre —— 电子书转换用不了")

    say("\n全部正常。" if ok else "\n有模块加载失败，请把上面的内容贴给我。")

    # 控制台接不上时（比如双击运行），把结果写成文件，用户总能找到
    try:
        rep_file = _report_file("FormatBox-自检结果.txt")
        rep_file.write_text("\n".join(lines), encoding="utf-8")
        print(f"\n结果已写入 {rep_file}")
    except Exception:
        pass
    return 0 if ok else 1


def _test_convert() -> int:
    """真正跑一次转换，验证打包后的程序能把文件转出来。

    模块导入成功只说明代码在，不代表外部工具调用、临时文件、路径处理
    这些环节没问题。这里用临时目录里的小文件实测，不碰用户任何文件。
    """
    _attach_console()
    import tempfile

    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)

        # 1) 纯 Python 的字幕转换（srt → vtt → txt）
        srt = tmpdir / "t.srt"
        srt.write_text("1\n00:00:01,000 --> 00:00:03,000\n<i>你好</i>\n", encoding="utf-8")
        try:
            entries = dconv.parse_sub(srt)
            dconv.write_sub(entries, tmpdir / "t.vtt", ".vtt")
            dconv.write_sub(entries, tmpdir / "t.txt", ".txt")
            vtt_ok = (tmpdir / "t.vtt").is_file() and "WEBVTT" in (tmpdir / "t.vtt").read_text(encoding="utf-8")
            print(f"[{'OK' if vtt_ok else '失败'}]   字幕 srt→vtt / srt→txt")
            ok = ok and vtt_ok
        except Exception as e:
            ok = False
            print(f"[失败] 字幕转换: {type(e).__name__}: {e}")

        # 2) 文档转换：txt → pdf（走 LibreOffice，验证外部工具真能被调用）
        if dconv.find_soffice():
            try:
                doc_mod = __import__("doc")
                src = tmpdir / "d.txt"
                src.write_text("FormatBox 自检\n第二行\n", encoding="utf-8")
                out = doc_mod.convert_doc(src, ".pdf")
                pdf_ok = Path(out).is_file() and Path(out).stat().st_size > 500
                print(f"[{'OK' if pdf_ok else '失败'}]   文档 txt→pdf"
                      f"（{Path(out).stat().st_size} 字节）" if pdf_ok else "[失败] 文档 txt→pdf")
                ok = ok and pdf_ok
            except Exception as e:
                ok = False
                print(f"[失败] 文档转换: {type(e).__name__}: {e}")
        else:
            print("[跳过] 文档转换（没装 LibreOffice）")

    print("\n转换测试全部通过。" if ok else "\n转换测试有失败项，请把上面的内容贴给我。")
    return 0 if ok else 1


def main():
    # 命令行自检：打包后验证各模块是否都在（不弹窗口）
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        raise SystemExit(_selftest())
    # 命令行实测一次真实转换，确认打包后的程序真能用
    if len(sys.argv) > 1 and sys.argv[1] == "--test-convert":
        raise SystemExit(_test_convert())
    # 真开窗口，由网页侧发起桥调用，验证 js_api 桥在打包后仍然通
    if len(sys.argv) > 1 and sys.argv[1] == "--smoke":
        raise SystemExit(_smoke())

    api = Api()
    webview.create_window(
        "FormatBox · 本地格式转换器",
        _page_url(),
        js_api=api,
        width=1120,
        height=760,
        frameless=True,   # 去掉系统标题条，窗口控制由页面里的自定义按钮负责
        easy_drag=True,   # 按住顶栏拖动即可移动窗口
    )
    api._win = webview.windows[0]

    # 页面加载完再挂拖拽监听（另起线程，不阻塞 UI 主循环）
    threading.Thread(target=_wire_drop, args=(api._win,), daemon=True).start()

    webview.start(debug=False, private_mode=False, storage_path=str(_cache_dir()))


if __name__ == "__main__":
    main()
