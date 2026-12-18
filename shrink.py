# -*- coding: utf-8 -*-
"""
视频压缩模块 - v1.2
把大视频压小。三档：轻压 / 标准 / 强力。
用 FFmpeg 的 H.265 编码（同画质体积更小），全程本机。
用法：
    python shrink.py 视频文件            （默认标准档）
    python shrink.py 视频文件 strong     （强力档）
    python shrink.py 视频文件 light      （轻压档）
"""
import subprocess
import sys
import time
from pathlib import Path

# 三档预设：CRF 越大体积越小、画质越低；presets 越慢压缩率越好
PRESETS = {
    "light":  {"crf": 22, "preset": "fast",     "label": "轻压（画质几乎无损）"},
    "normal": {"crf": 26, "preset": "medium",   "label": "标准（推荐）"},
    "strong": {"crf": 31, "preset": "medium",   "label": "强力（体积最小）"},
}
# 音频统一压成 128kbps AAC：对听感几乎无影响，但占的体积小
AUDIO_KBPS = "128k"


def probe_size(path: Path) -> int:
    """用 ffprobe 查文件大小（字节），查不到返回 0。"""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=size",
             "-of", "csv=p=0", str(path)],
            capture_output=True, encoding="utf-8", errors="replace", check=True,
        )
        return int(r.stdout.strip() or 0)
    except (subprocess.CalledProcessError, ValueError, FileNotFoundError):
        return 0


def shrink(source: Path, level: str = "normal") -> Path:
    # 非法档位要说人话，不能直接 KeyError 崩给用户看
    if level not in PRESETS:
        print(f"未知的压缩档位「{level}」，可选：light / normal / strong")
        raise SystemExit(1)
    p = PRESETS[level]

    target = source.with_suffix(".compressed.mp4")
    if target.exists():
        target = source.with_suffix(
            f".compressed.{time.strftime('%H%M%S')}.mp4"
        )

    before = probe_size(source)

    print(f"压缩档位：{p['label']}，开始处理（大文件会比较久，耐心等）……")
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-y",
         "-i", str(source),
         "-c:v", "libx265", "-crf", str(p["crf"]), "-preset", p["preset"],
         "-c:a", "aac", "-b:a", AUDIO_KBPS,
         "-movflags", "+faststart",
         str(target)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0 or not target.exists():
        tail = "\n".join(result.stderr.splitlines()[-10:])
        print("FFmpeg 压缩失败，最后几行信息：")
        print(tail)
        raise SystemExit(1)

    after = target.stat().st_size
    mb = 1024 * 1024

    # 压完反而更大说明这个文件本身码率已经很低，重新编码只会增加体积。
    # 此时删掉产物，保留原文件，而不是留一个更大的"压缩版"误导用户。
    if before > 0 and after >= before:
        target.unlink(missing_ok=True)
        print(f"这个视频已经压得很紧了（{before / mb:.1f} MB），再压反而变大。")
        print("已放弃，原文件保持不变。可换 strong 档再试一次。")
        raise SystemExit(1)

    if before > 0:
        pct = (1 - after / before) * 100
        print(f"压缩完成：{before / mb:.1f} MB → {after / mb:.1f} MB（省了 {pct:.0f}%）")
    else:
        print(f"压缩完成：输出 {after / mb:.1f} MB")
    print(f"输出文件：{target}")
    return target


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    src = Path(sys.argv[1])
    if not src.exists():
        print(f"找不到文件：{src}")
        sys.exit(1)
    level = (sys.argv[2] if len(sys.argv) > 2 else "normal").lower()
    if level not in PRESETS:
        print(f"未知档位 {level}，可选：light / normal / strong")
        sys.exit(1)
    shrink(src, level)
