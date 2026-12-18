# -*- coding: utf-8 -*-
"""
统一转换命令 - v2.0
一条命令调用所有模块，根据"目标格式"自动挑选该用哪个模块。

用法：
    python dconv.py 文件.mp4 --to mp3
    python dconv.py 文件.mp4 --to mp3 --out D:\\输出
    python dconv.py 照片.png --to webp --size 1920
    python dconv.py 整个文件夹 --to mp3 --out D:\\输出
    python dconv.py 视频.mp4 --to gif --width 320 --fps 10
    python dconv.py 文档.docx --to pdf

支持的 --to 目标（会自动路由到对应模块）：
    mp4 mkv webm            → 视频（FFmpeg）
    mp3 m4a flac wav        → 音频（FFmpeg）
    gif                     → 动态 GIF（FFmpeg 调色板方案）
    jpg png webp bmp        → 图片（FFmpeg）
    pdf docx doc rtf odt txt html → 文档（LibreOffice）
    epub mobi azw3 fb2 lit pdb → 电子书（Calibre）
    srt vtt                 → 字幕（内置解析）

全程本机转换，文件不上传。所有外部命令都以参数列表方式传递，不拼接 shell 字符串。
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

from book import SUPPORTED as BOOK_SUPPORTED, convert_book, find_calibre
from convert import AUDIO_TARGETS, VIDEO_TARGETS, convert as convert_media
from doc import EXPORT_FILTERS, convert_doc, find_soffice
from gif import gif_to_video, video_to_gif
from img import IMAGE_TARGETS, convert_img
from sub import parse as parse_sub, write as write_sub, to_text as to_sub_text

MEDIA_INPUTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv",
                ".m4v", ".ts", ".mp3", ".wav", ".flac", ".m4a", ".aac",
                ".ogg", ".wma"}
IMAGE_INPUTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif"}
SUB_INPUTS = {".srt", ".vtt"}
EBOOK_INPUTS = {".epub", ".mobi", ".azw3", ".fb2", ".lit", ".pdb"}

ALL_TARGETS = (set(VIDEO_TARGETS) | set(AUDIO_TARGETS) | {".gif"}
               | set(IMAGE_TARGETS) | set(EXPORT_FILTERS)
               | set(BOOK_SUPPORTED) | SUB_INPUTS)


def can_book_out(src_ext: str, target: str) -> bool:
    """Calibre 能不能把这个源直接送成目标格式。

    Calibre 的输入能力很强（epub/mobi/azw3/docx/pdf/txt/rtf/pdf 都读），
    但输出只有 epub/mobi/azw3/fb2/lit/pdb/txt/pdf/docx/rtf 这一批；
    html / odt 它做不出来（实测都会失败），那两个只能交给 LibreOffice。
    """
    return target in BOOK_SUPPORTED and target not in {".html", ".odt"}


def check_pair(src_ext: str, target: str) -> str | None:
    """预检格式搭配是否合理，不合理就返回一句人话说明（避免甩 FFmpeg 报错）。"""
    if target in IMAGE_TARGETS:
        if src_ext in IMAGE_INPUTS or src_ext == ".gif":
            return None
        return f"{src_ext} 不是图片，不能转成图片格式"
    if target in SUB_INPUTS:
        if src_ext in SUB_INPUTS:
            return None
        return f"{src_ext} 不是字幕文件，不能转成字幕"

    # 字幕转纯文本：只要台词，比塞给 LibreOffice 干净
    if src_ext in SUB_INPUTS and target == ".txt":
        return None

    # 电子书转 PDF/TXT/DOCX/RTF：Calibre 最合适，优先它
    if can_book_out(src_ext, target) and (
        src_ext in EBOOK_INPUTS or src_ext in BOOK_SUPPORTED
    ):
        return None

    if target in EXPORT_FILTERS:
        # 文档模块只能读它自己那七种；图片也可以借 LibreOffice 塞进 PDF
        if src_ext in EXPORT_FILTERS:
            return None
        if target == ".pdf" and (src_ext in IMAGE_INPUTS or src_ext == ".gif"):
            return None
        if src_ext in EBOOK_INPUTS:
            return f"{src_ext} 是电子书格式，不能转成 {target}"
        return f"{src_ext} 文档模块不支持这个输入"
    if target == ".gif":
        if src_ext in MEDIA_INPUTS:
            return None
        return f"{src_ext} 不是视频，不能生成 GIF"
    if target in VIDEO_TARGETS or target in AUDIO_TARGETS:
        if src_ext in MEDIA_INPUTS or src_ext == ".gif":
            return None
        return f"{src_ext} 不是音视频，不能转成 {target}"
    return None


def route(source: Path, target: str, args) -> Path:
    """按目标格式把文件交给对应模块。"""
    src_ext = source.suffix.lower()

    if target == ".gif":
        if src_ext == ".gif":
            raise ValueError("源文件已经是 GIF")
        return video_to_gif(source, args.width, args.fps, args.start, args.duration)

    if src_ext == ".gif" and target in VIDEO_TARGETS:
        return gif_to_video(source, target)

    if target in VIDEO_TARGETS or target in AUDIO_TARGETS:
        return convert_media(source, target)

    if target in IMAGE_TARGETS:
        return convert_img(source, target, args.size)

    # 电子书想转 PDF/DOCX/TXT/RTF 时先走 Calibre（LibreOffice 读不了 epub/mobi/azw3）。
    # 但 "图片 → PDF" 要留在下面交给 LibreOffice。
    if can_book_out(src_ext, target) and src_ext in BOOK_SUPPORTED and (
        src_ext in EBOOK_INPUTS or src_ext in EXPORT_FILTERS
    ):
        if src_ext in EBOOK_INPUTS:
            return convert_book(source, target)
        # .txt/.html/.docx 这类既是文档又是电子书输入：只有目标是电子书格式时才走 Calibre
        if target in {".epub", ".mobi", ".azw3", ".fb2", ".lit", ".pdb"}:
            return convert_book(source, target)

    if target in EXPORT_FILTERS:
        # 字幕转纯文本：只留台词，别让 LibreOffice 把时间轴也写进去
        if src_ext in SUB_INPUTS and target == ".txt":
            entries = parse_sub(source)
            if not entries:
                raise ValueError("没有解析到字幕条目")
            return to_sub_text(entries, source)
        return convert_doc(source, target)

    if target in BOOK_SUPPORTED:
        return convert_book(source, target)

    if target in SUB_INPUTS:
        entries = parse_sub(source)
        if not entries:
            raise ValueError("没有解析到字幕条目")
        return write_sub(entries, source, target)

    raise ValueError(f"没有模块能处理 {target}")


def collect(inputs) -> list[Path]:
    """把输入展开成文件列表；目录则递归一层取里面的可用文件。"""
    files = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.iterdir()):
                if f.is_file() and f.suffix.lower() in (
                    MEDIA_INPUTS | IMAGE_INPUTS | SUB_INPUTS
                    | set(EXPORT_FILTERS) | set(BOOK_SUPPORTED)
                ):
                    files.append(f)
        elif p.is_file():
            files.append(p)
        else:
            print(f"[跳过] 找不到：{raw}")
    return files


def move_out(produced: Path, out_dir: Path) -> Path:
    """把产物搬到 --out 目录；同名不覆盖，改加时间戳。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / produced.name
    if dest.exists():
        dest = out_dir / f"{produced.stem}.{time.strftime('%H%M%S')}{produced.suffix}"
    shutil.move(str(produced), str(dest))
    return dest


def main():
    ap = argparse.ArgumentParser(
        prog="dconv",
        description="本地格式转换器统一命令（全部在本机完成，不上传文件）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="例：dconv 视频.mp4 --to mp3 --out D:\\输出",
    )
    ap.add_argument("inputs", nargs="*", help="输入文件，或文件夹（一次可给多个）")
    ap.add_argument("--to", help="目标格式，例如 mp3 / mp4 / png / pdf / epub / srt")
    ap.add_argument("--out", help="输出目录（不给就和源文件放一起）")
    ap.add_argument("--size", type=int, default=0, help="图片最长边像素，0=不改尺寸")
    ap.add_argument("--width", type=int, default=480, help="GIF 宽度，默认 480")
    ap.add_argument("--fps", type=int, default=12, help="GIF 帧率，默认 12")
    ap.add_argument("--start", type=float, default=0.0, help="GIF 起始秒")
    ap.add_argument("--duration", type=float, default=0.0, help="GIF 持续秒，0=到结尾")
    ap.add_argument("--list", action="store_true", help="列出所有支持的格式后退出")
    args = ap.parse_args()

    if args.list or not args.to:
        print("支持的格式：")
        def show(title, exts):
            print(f"  {title}：" + " ".join(sorted(e.lstrip('.') for e in exts)))
        show("视频", set(VIDEO_TARGETS))
        show("音频", set(AUDIO_TARGETS))
        show("动图", {".gif"})
        show("图片", set(IMAGE_TARGETS))
        show("文档", set(EXPORT_FILTERS))
        show("电子书", set(BOOK_SUPPORTED))
        show("字幕", SUB_INPUTS)
        if not args.to:
            print("\n请用 --to 指定目标格式，例如：dconv 文件.mp4 --to mp3")
        sys.exit(0)

    target = "." + args.to.lower().lstrip(".")
    if target not in ALL_TARGETS:
        print(f"不支持的 --to {args.to}")
        print("用 --list 查看全部支持的格式")
        sys.exit(1)

    # 依赖预检：需要哪个外部程序就只检查哪个
    if target in BOOK_SUPPORTED and find_calibre() is None:
        print("电子书转换需要 Calibre，但没有找到。")
        print("安装：winget install --id calibre.calibre")
        sys.exit(1)
    if target in EXPORT_FILTERS and find_soffice() is None:
        print("文档转换需要 LibreOffice，但没有找到。")
        print("安装：winget install --id TheDocumentFoundation.LibreOffice")
        sys.exit(1)

    files = collect(args.inputs)
    if not files:
        print("没有找到可转换的文件。")
        sys.exit(1)

    out_dir = Path(args.out) if args.out else None
    ok = fail = skip = 0

    for src in files:
        if src.suffix.lower() == target:
            print(f"[跳过] {src.name} 已经是 {target}")
            skip += 1
            continue
        reason = check_pair(src.suffix.lower(), target)
        if reason:
            print(f"[跳过] {src.name}：{reason}")
            skip += 1
            continue
        try:
            print(f"\n=== {src.name} → {target} ===")
            produced = route(src, target, args)
            if out_dir is not None:
                produced = move_out(produced, out_dir)
            print(f"[完成] {produced}")
            ok += 1
        except SystemExit:
            fail += 1
            print(f"[失败] {src.name}")
        except ValueError as e:
            fail += 1
            print(f"[失败] {src.name}：{e}")

    print(f"\n结束：成功 {ok}，失败 {fail}，跳过 {skip}")
    sys.exit(0 if fail == 0 else 2)


if __name__ == "__main__":
    main()
