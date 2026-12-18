# -*- coding: utf-8 -*-
"""
动态 GIF 模块 - v1.4
把视频转成动态 GIF（保留运动），以及把动态 GIF 转成视频。
用 FFmpeg 的"调色板两段式"：先分析视频生成专属 256 色表，再用它渲染，
避免默认参数下的色块和锯齿。全程本机。
用法：
    python gif.py 视频.mp4                      （默认：宽 480，12fps，全片）
    python gif.py 视频.mp4 640 15               （宽 640，15fps）
    python gif.py 视频.mp4 480 12 0 5           （只要第 0 秒到第 5 秒）
    python gif.py 动图.gif mp4                  （GIF 转回视频，保留动态）
说明：
- GIF 只支持 256 色，画质天生不如视频，这是格式限制不是 bug
- 宽度越大、帧率越高，文件越大；GIF 体积随"秒数×帧率×面积"暴涨
- GIF 没有声音（格式不支持音频）
"""
import subprocess
import sys
import time
from pathlib import Path

GIF_EXTS = {".gif"}
VIDEO_OUT = {".mp4", ".webm"}


def video_to_gif(source: Path, width: int = 480, fps: int = 12,
                 start: float = 0.0, duration: float = 0.0) -> Path:
    target = source.with_suffix(".gif")
    if target.exists():
        target = source.with_suffix(f".{time.strftime('%H%M%S')}.gif")

    cmd = ["ffmpeg", "-hide_banner", "-y"]
    if start > 0:
        cmd += ["-ss", str(start)]
    cmd += ["-i", str(source)]
    if duration > 0:
        cmd += ["-t", str(duration)]

    # 两段式：palettegen 生成专属色表 → paletteuse 用色表渲染
    chain = (
        f"fps={fps},scale={width}:-1:flags=lanczos,"
        "split[a][b];"
        "[a]palettegen=max_colors=256:stats_mode=diff[p];"
        "[b][p]paletteuse=dither=bayer:bayer_scale=4"
    )
    cmd += ["-filter_complex", chain, "-loop", "0", str(target)]

    print(f"生成动态 GIF：宽 {width}px，{fps}fps"
          + (f"，起始 {start} 秒" if start > 0 else "")
          + (f"，长度 {duration} 秒" if duration > 0 else "")
          + "（本机转换，不上传）……")
    result = subprocess.run(
        cmd, capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0 or not target.exists():
        tail = "\n".join(result.stderr.splitlines()[-10:])
        print("FFmpeg 生成 GIF 失败，最后几行信息：")
        print(tail)
        raise SystemExit(1)
    print(f"完成！输出文件：{target}（{target.stat().st_size / 1024:.0f} KB）")
    return target


def gif_to_video(source: Path, target_ext: str = ".mp4") -> Path:
    target = source.with_suffix(target_ext)
    if target.exists():
        target = source.with_suffix(
            f".{time.strftime('%H%M%S')}{target_ext}"
        )

    # 空循环（-loop 0）对输入无效，但要保证每一帧都被读入并编码
    cmd = [
        "ffmpeg", "-hide_banner", "-y", "-i", str(source),
        "-movflags", "+faststart", "-pix_fmt", "yuv420p",
        str(target),
    ]
    print(f"GIF 转 {target_ext}（保留全部帧，本机转换，不上传）……")
    result = subprocess.run(
        cmd, capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0 or not target.exists():
        tail = "\n".join(result.stderr.splitlines()[-10:])
        print("FFmpeg 转换失败，最后几行信息：")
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

    ext = src.suffix.lower()

    if ext in GIF_EXTS:
        # GIF → 视频
        dst = "." + (sys.argv[2] if len(sys.argv) > 2 else "mp4").lower().lstrip(".")
        if dst not in VIDEO_OUT:
            print(f"暂不支持 GIF 转 {dst}，可选：mp4 / webm")
            sys.exit(1)
        gif_to_video(src, dst)
    else:
        # 视频 → 动态 GIF
        width = int(sys.argv[2]) if len(sys.argv) > 2 else 480
        fps = int(sys.argv[3]) if len(sys.argv) > 3 else 12
        start = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0
        duration = float(sys.argv[5]) if len(sys.argv) > 5 else 0.0
        video_to_gif(src, width, fps, start, duration)
