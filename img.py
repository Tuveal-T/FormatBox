# -*- coding: utf-8 -*-
"""
图片转换模块 - v1.3
格式互转：jpg / png / webp / bmp，可选"限制最长边"缩小。
用 FFmpeg（已随媒体模块装好），全程本机。
用法：
    python img.py 照片.png webp
    python img.py 照片.png webp 1920     （最长边缩到 1920 像素）
说明：
- 转 JPG 时透明背景会变成白色底（JPG 不支持透明）
- WebP 压照片最省体积；GIF 只取第一帧；手机 HEIC 暂不支持
"""
import subprocess
import sys
import time
from pathlib import Path

IMAGE_TARGETS = {".jpg", ".png", ".webp", ".bmp"}
IMAGE_INPUTS = IMAGE_TARGETS | {".jpeg", ".tiff", ".tif", ".gif"}


def convert_img(source: Path, target_ext: str, max_side: int = 0) -> Path:
    target = source.with_suffix(target_ext)
    if target.exists():
        target = source.with_suffix(
            f".{time.strftime('%H%M%S')}{target_ext}"
        )

    cmd = ["ffmpeg", "-hide_banner", "-y", "-i", str(source)]

    scale = ""
    if max_side > 0:
        scale = f"scale='min(iw,{max_side})':-2:flags=lanczos,"

    if target_ext == ".jpg":
        # JPG 不支持透明：先铺一层同尺寸白底，再把图片叠上去，避免出现黑底
        # color=white 默认是"电视色域"的 235 灰白，全程锁 rgb24 才是真白
        chain = (f"{scale}format=rgba[fg];"
                 "color=white,format=rgb24[bg];"
                 "[bg][fg]scale2ref[bg2][fg2];"
                 "[fg2][bg2]overlay=shortest=1,format=rgb24")
        cmd += ["-filter_complex", chain, "-q:v", "2"]
    else:
        if scale:
            cmd += ["-vf", scale.rstrip(",")]
        if target_ext == ".webp":
            cmd += ["-quality", "82"]

    cmd.append(str(target))
    result = subprocess.run(
        cmd, capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0 or not target.exists():
        tail = "\n".join(result.stderr.splitlines()[-10:])
        print("FFmpeg 图片转换失败，最后几行信息：")
        print(tail)
        raise SystemExit(1)
    print(f"完成！输出文件：{target}（{target.stat().st_size / 1024:.0f} KB）")
    return target


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    src = Path(sys.argv[1])
    if not src.exists():
        print(f"找不到文件：{src}")
        sys.exit(1)
    if src.suffix.lower() not in IMAGE_INPUTS:
        print(f"暂不支持的输入格式 {src.suffix}。支持：jpg png webp bmp tiff gif（gif 只取第一帧）")
        sys.exit(1)
    ext = "." + (sys.argv[2] if len(sys.argv) > 2 else "jpg").lower().lstrip(".")
    if ext not in IMAGE_TARGETS:
        print(f"暂不支持的目标格式 {ext}。支持：jpg png webp bmp")
        sys.exit(1)
    side = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    print(f"开始转换：{src.name} → {ext}（本机转换，不上传）")
    convert_img(src, ext, side)
