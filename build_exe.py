# -*- mode: python ; coding: utf-8 -*-
"""FormatBox 打包配置（PyInstaller）。

用法（在本目录下）：
    python build_exe.py

产物：dist/FormatBox/FormatBox.exe

几个刻意的决定：
  · app.html / FormatBox.ico 打进 exe 里（--add-data）。它们不被人手工修改，
    放在外面反而是事故来源：被挪走、被误删、被旧的同名文件盖住，结果就是
    启动后白屏。要改界面就改源文件再重新打包，只多花一两分钟。
    需要"改完立刻看效果"时，直接 `python webui.py` 跑源码即可。
  · 不加 --onefile：单文件每次启动要把自己解压到临时目录，慢好几秒，
    且杀毒软件更容易误报。用目录形式，双击 dist/FormatBox/FormatBox.exe 即可。
  · 只藏控制台（--windowed）。保留控制台会让用户看到一个黑窗口。
"""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
BUILD = HERE / "build"
NAME = "FormatBox"

# 这些模块是 dconv 间接导入的，PyInstaller 的静态分析偶尔会漏，显式列出来更保险
HIDDEN = ["dconv", "convert", "shrink", "doc", "img", "gif", "book", "sub", "locate"]

ARGS = [
    sys.executable, "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--windowed",
    f"--name={NAME}",
    "--distpath", str(DIST),
    "--workpath", str(BUILD),
    "--specpath", str(BUILD),
    # 图标：任务栏和 exe 文件本身都用它
    "--icon", str(HERE / "FormatBox.ico"),
    # 界面文件与图标打进 exe：程序运行时从包里解出来用（见 webui.py 的 _res_dir）
    f"--add-data={HERE / 'app.html'}{';'}.",
    f"--add-data={HERE / 'FormatBox.ico'}{';'}.",
]
for m in HIDDEN:
    ARGS += ["--hidden-import", m]
ARGS += [str(HERE / "webui.py")]

print("打包中，大约需要 1-3 分钟……")
proc = subprocess.run(ARGS, cwd=str(HERE))
if proc.returncode != 0:
    print("\n打包失败，请把上面的最后 20 行贴给我。")
    raise SystemExit(1)

exe = DIST / NAME / f"{NAME}.exe"
print(f"\n完成：{exe}")

# 界面文件现在打进 exe 里了（运行时从 sys._MEIPASS 解出来用）。
# 这里要做的只是把以前的"外置副本"清掉：留在外面会和包里的版本打架。
if exe.exists():
    top = DIST / NAME
    for fname in ("app.html", "FormatBox.ico"):
        stray = top / fname
        if stray.exists():
            stray.unlink()
            print(f"清理旧的外置副本：{stray}")
    total = sum(f.stat().st_size for f in top.rglob("*") if f.is_file())
    print(f"整个文件夹体积：{total / 1024 / 1024:.1f} MB")
else:
    print("\n警告：没找到 exe")

# 把用户自己的测试素材排除在任何输出之外；顺便把启动器也放一份到输出目录
launcher = DIST / NAME / "启动 FormatBox.bat"
launcher.write_text(
    "@echo off\r\n"
    "cd /d \"%~dp0\"\r\n"
    f"start \"\" \"{NAME}.exe\"\r\n",
    encoding="gbk",
)
print(f"启动器：{launcher}")