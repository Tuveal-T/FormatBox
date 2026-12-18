# -*- coding: utf-8 -*-
"""
电子书模块 - v1.6
调用 Calibre 的 ebook-convert 转换电子书格式。全程本机。
用法：
    python book.py 书.epub mobi
    python book.py 书.azw3 epub

支持：epub / mobi / azw3 / txt / pdf / docx / fb2 / lit / pdb / html / rtf / odt

⚠ 重要限制：
- DRM 加密的电子书（Kindle 商店购买、部分正版 EPUB/MOBI）无法转换。
  Calibre 会报 DRM 相关错误。本工具不提供、也不会实现任何破解。
- PDF 做输入时排版还原较差，尤其是扫描版 PDF（本质是图片）
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import locate

CALIBRE_CANDIDATES = [
    r"C:\Program Files\Calibre2\ebook-convert.exe",
    r"C:\Program Files (x86)\Calibre2\ebook-convert.exe",
]
SUPPORTED = {".epub", ".mobi", ".azw3", ".txt", ".pdf", ".docx",
             ".fb2", ".lit", ".pdb", ".html", ".rtf", ".odt"}


def find_calibre():
    # 同理：Calibre 装在 D 盘或自定义目录时，只查固定路径会误判成"没装"。
    return locate.find_program(
        "calibre",
        ("ebook-convert.exe",),
        fixed=CALIBRE_CANDIDATES,
        reg_paths=(
            r"SOFTWARE\calibre",
            r"SOFTWARE\Kovid Goyal\calibre",
        ),
        patterns=(
            r"C:\Program Files\Calibre*\ebook-convert.exe",
            r"C:\Program Files (x86)\Calibre*\ebook-convert.exe",
            r"D:\*\Calibre*\ebook-convert.exe",
            r"E:\*\Calibre*\ebook-convert.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Calibre*\ebook-convert.exe"),
        ),
    )


def convert_book(source: Path, target_ext: str) -> Path:
    exe = find_calibre()
    if exe is None:
        print("未找到 Calibre，电子书转换功能不可用。")
        print("安装命令：winget install --id calibre.calibre")
        raise SystemExit(1)

    if source.suffix.lower() not in SUPPORTED:
        print(f"暂不支持的输入格式 {source.suffix}")
        print(f"支持：{' '.join(sorted(e.lstrip('.') for e in SUPPORTED))}")
        raise SystemExit(1)
    if target_ext not in SUPPORTED:
        print(f"暂不支持转成 {target_ext}")
        print(f"支持：{' '.join(sorted(e.lstrip('.') for e in SUPPORTED))}")
        raise SystemExit(1)

    target = source.with_suffix(target_ext)
    if target.exists():
        target = source.with_suffix(
            f".{time.strftime('%H%M%S')}{target_ext}"
        )

    print(f"开始转换：{source.name} → {target_ext}（本机转换，不上传）……")
    result = subprocess.run(
        [exe, str(source), str(target)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0 or not target.exists():
        detail = (result.stderr or result.stdout or "")
        low = detail.lower()
        if "drm" in low or "protected" in low or "encrypted" in low:
            print("失败原因：这个文件可能有 DRM 数字版权保护。")
            print("（本工具不提供破解功能，请使用出版社/商店提供的无 DRM 版本。）")
        elif "unsupported features" in low or "zip" in low:
            print("失败原因：这个文件不是有效/完整的电子书，或带有加密保护。")
            print("常见情况：商店购买的 DRM 电子书、下载不完整的文件。")
        else:
            print("Calibre 转换失败，最后几行信息：")
            print("\n".join(detail.splitlines()[-6:]) or "（无输出）")
        raise SystemExit(1)

    size = target.stat().st_size
    size_txt = f"{size / 1024:.0f} KB" if size >= 1024 else f"{size} 字节"
    print(f"完成！输出文件：{target}（{size_txt}）")
    return target


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    src = Path(sys.argv[1])
    if not src.exists():
        print(f"找不到文件：{src}")
        sys.exit(1)
    dst = "." + (sys.argv[2] if len(sys.argv) > 2 else "epub").lower().lstrip(".")
    convert_book(src, dst)
