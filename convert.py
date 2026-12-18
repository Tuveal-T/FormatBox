# -*- coding: utf-8 -*-
"""
本地格式转换器 - v0.1（最小可用版）
功能：把一个视频或音频文件转换成 MP4 或 MP3
用法（在命令窗口里）：
    python convert.py 视频文件名
    python convert.py 音乐文件名 mp3
所有转换在本机由 FFmpeg 完成，文件不上传。
"""
import subprocess
import sys
from pathlib import Path

# 安全格式：FFmpeg 支持的常见目标容器。超出此清单一律拒绝，防止意外行为。
VIDEO_TARGETS = {".mp4": "mp4", ".mkv": "matroska", ".webm": "webm"}
AUDIO_TARGETS = {".mp3": "mp3", ".m4a": "ipod", ".flac": "flac", ".wav": "wav"}


def convert(source: Path, target_ext: str) -> Path:
    """把 source 转换为目标格式，返回输出文件路径。"""
    target = source.with_suffix(target_ext)

    # 同名输出文件已存在时加时间戳，避免覆盖用户旧文件
    if target.exists():
        import time
        target = source.with_suffix(
            f".{time.strftime('%H%M%S')}{target_ext}"
        )

    fmt = AUDIO_TARGETS.get(target_ext) or VIDEO_TARGETS[target_ext]

    # 关键安全点：所有输入都以"列表项"传给 ffmpeg，
    # 每一项是独立参数，路径里有空格、括号也不会出问题
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-y", "-i", str(source), "-f", fmt, str(target)],
        capture_output=True,
        # encoding="utf-8" + errors="replace"：FFmpeg 输出按 UTF-8 读，
        # 遇到个别怪字节就替换成问号，绝不因编码问题中断
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        # FFmpeg 的报错信息都在 stderr 里，取最后几行给用户看
        tail = "\n".join(result.stderr.splitlines()[-10:])
        print("FFmpeg 报告了错误，最后几行信息是：")
        print(tail)
        raise SystemExit(1)
    return target


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    raw = sys.argv[1]
    source = Path(raw)
    if not source.is_absolute():
        source = Path.cwd() / source

    if not source.exists():
        print(f"找不到文件：{source}")
        print("提示：文件要和 convert.py 在同一个文件夹里，或者用完整路径。")
        sys.exit(1)

    # 决定目标格式：命令里没写就用默认规则
    if len(sys.argv) >= 3:
        target_ext = "." + sys.argv[2].lower().lstrip(".")
    elif source.suffix.lower() in AUDIO_TARGETS or source.suffix.lower() == ".wav":
        target_ext = ".mp3"   # 音频输入默认转 MP3
    else:
        target_ext = ".mp4"   # 其他输入默认转 MP4

    if target_ext not in AUDIO_TARGETS and target_ext not in VIDEO_TARGETS:
        print(f"暂不支持的目标格式：{target_ext}")
        print(f"当前支持：{'、'.join(sorted(AUDIO_TARGETS | VIDEO_TARGETS))}")
        sys.exit(1)

    print(f"开始转换：{source.name} → {target_ext}（全程本机，不上传）")
    output = convert(source, target_ext)
    print(f"完成！输出文件：{output}")


if __name__ == "__main__":
    main()
