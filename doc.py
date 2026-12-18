# -*- coding: utf-8 -*-
"""
文档转换模块 - v1.1
用 LibreOffice 无头模式转换 docx/pdf。
只在 LibreOffice 已安装时可用；失败不影响其他模块。
"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import locate

SOFFICE_CANDIDATES = [
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
]

# LibreOffice 需要明确导出滤镜的目标格式（裸后缀它有时认不出默认滤镜）
EXPORT_FILTERS = {
    ".docx": "docx:MS Word 2007 XML",
    ".doc": "doc:MS Word 97",
    ".rtf": "rtf",
    ".odt": "odt",
    ".txt": "txt:Text",
    ".html": "html:HTML (StarWriter)",
    ".pdf": "pdf",
}

# 目标格式换名：txt/html 用 "txt:Text" 这类写法时，实际文件扩展名仍是后缀
DOC_INPUTS = {".docx", ".doc", ".rtf", ".odt", ".txt", ".html", ".pdf"}

# 图片能进 LibreOffice（走 Draw 画布），但只能导出 PDF：
# 实测 png → pdf 用的是 draw_pdf_Export 滤镜，7197 字节，正常。
IMAGE_INPUTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif", ".gif"}


def find_soffice():
    # 装了但不在 C:\Program Files 的情况很常见（装到 D 盘、自定义目录）。
    # locate 会依次查固定路径、PATH、注册表、各盘的常见位置。
    return locate.find_program(
        "soffice",
        ("soffice.exe", "soffice"),
        fixed=SOFFICE_CANDIDATES,
        reg_paths=(
            r"SOFTWARE\LibreOffice",
            r"SOFTWARE\The Document Foundation",
        ),
        patterns=(
            r"C:\Program Files\LibreOffice*\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice*\program\soffice.exe",
            r"D:\*\LibreOffice*\program\soffice.exe",
            r"E:\*\LibreOffice*\program\soffice.exe",
            r"C:\Program Files*\LibreOffice*\program\soffice.exe",
        ),
    )


def convert_doc(source: Path, target_ext: str) -> Path:
    soffice = find_soffice()
    if soffice is None:
        print("未找到 LibreOffice，文档转换功能不可用。")
        print("安装命令：winget install --id TheDocumentFoundation.LibreOffice")
        raise SystemExit(1)

    if source.suffix.lower() not in DOC_INPUTS:
        if source.suffix.lower() in IMAGE_INPUTS and target_ext == ".pdf":
            # 图片走 Draw 画布导出 PDF，合法
            pass
        else:
            print(f"暂不支持的文档格式 {source.suffix}。"
                  f"支持：{' '.join(sorted(e.lstrip('.') for e in DOC_INPUTS))}")
            raise SystemExit(1)
    if target_ext not in EXPORT_FILTERS:
        if source.suffix.lower() in IMAGE_INPUTS and target_ext == ".pdf":
            pass
        else:
            print(f"暂不支持转成 {target_ext}。"
                  f"支持：{' '.join(sorted(e.lstrip('.') for e in EXPORT_FILTERS))}")
            raise SystemExit(1)

    fmt = EXPORT_FILTERS[target_ext]
    cmd = [soffice, "--headless", "--norestore"]
    if source.suffix.lower() == ".pdf":
        # LibreOffice 默认把 PDF 当"画布"导入，画布没有导出 Word 的滤镜；
        # 强制走 Writer 文字处理导入，docx 才能导出
        cmd.append("--infilter=writer_pdf_import")

    # 让 LibreOffice 先转进一个空的临时文件夹再搬回目标位置：
    # 它会静默覆盖同名文件，绝不能让它直接写用户的目标目录
    with tempfile.TemporaryDirectory() as tmp:
        cmd += ["--convert-to", fmt, "--outdir", tmp, str(source)]
        result = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        produced = list(Path(tmp).iterdir())
        if result.returncode != 0 or not produced:
            tail = "\n".join((result.stderr or result.stdout or "").splitlines()[-8:])
            print("LibreOffice 转换失败，最后几行信息：")
            print(tail or "（无输出，可能是另一个 LibreOffice 窗口正开着，请先关闭它）")
            raise SystemExit(1)

        final = source.with_suffix(target_ext)
        if final.exists():
            final = source.with_suffix(f".{time.strftime('%H%M%S')}{target_ext}")
        shutil.move(str(produced[0]), str(final))
    return final


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    src = Path(sys.argv[1])
    if not src.exists():
        print(f"找不到文件：{src}")
        sys.exit(1)
    ext = "." + (sys.argv[2] if len(sys.argv) > 2 else "pdf").lower().lstrip(".")
    print(f"开始转换：{src.name} → {ext}（本机转换，不上传）")
    out = convert_doc(src, ext)
    print(f"完成！输出文件：{out}")
