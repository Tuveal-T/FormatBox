# -*- coding: utf-8 -*-
"""
字幕模块 - v1.5
SRT ↔ VTT 互转。纯文本格式，不依赖任何外部软件。全程本机。
用法：
    python sub.py 字幕.srt vtt
    python sub.py 字幕.vtt srt

会丢失/改变的东西（重要）：
- VTT 支持更多样式（位置、对齐、颜色、<b><i> 标签），转成 SRT 时这些样式会丢失，
  只保留纯文本
- VTT 若使用"百分比定位"（line:0% position:50%），SRT 无法表达，会丢失
- 时间轴本身会精确保留（只做格式改写，时间值原样搬运）
"""
import re
import sys
import time
from pathlib import Path

# 时间行：00:00:01,000 --> 00:00:04,000（SRT 用逗号）或 00:00:01.000 --> 00:00:04.000（VTT 用点）
TS = r"(\d{1,3}:\d{2}:\d{2})[.,](\d{3})"
SRT_TIME = re.compile(rf"{TS}\s*-->\s*{TS}")
VTT_TIME = re.compile(rf"{TS}\s*-->\s*{TS}")


def _to_sec(hms: str, ms: str) -> float:
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def _fmt(sec: float, sep: str) -> str:
    ms_total = int(round(sec * 1000))
    h, rem = divmod(ms_total, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def parse(path: Path):
    """解析成 [(start秒, end秒, 正文)]，SRT/VTT 通用。"""
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    # 去掉 VTT 头部（WEBVTT、NOTE、STYLE、REGION 块）
    raw = re.sub(r"^\s*WEBVTT[^\n]*\n", "", raw, count=1, flags=re.I)
    raw = re.sub(r"(?m)^(NOTE|STYLE|REGION)\b.*?(?=\n\s*\n|\Z)", "", raw, flags=re.I | re.S)

    entries = []
    blocks = re.split(r"\n\s*\n", raw.replace("\r\n", "\n").replace("\r", "\n"))
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        ti = next((i for i, ln in enumerate(lines) if SRT_TIME.search(ln)), None)
        if ti is None:
            continue
        m = SRT_TIME.search(lines[ti])
        start = _to_sec(m.group(1), m.group(2))
        end = _to_sec(m.group(3), m.group(4))
        # 时间行里冒号后面的定位参数（VTT 的 line:、position:）一律丢弃
        body = "\n".join(lines[ti + 1:]).strip()
        if body:
            entries.append((start, end, body))
    return entries


def write(entries, path: Path, target: str) -> Path:
    out = path.with_suffix(target)
    if out.exists():
        out = path.with_suffix(f".{time.strftime('%H%M%S')}{target}")

    if target == ".srt":
        parts = []
        for i, (a, b, txt) in enumerate(entries, 1):
            parts.append(f"{i}\n{_fmt(a, ',')} --> {_fmt(b, ',')}\n{txt}\n")
        content = "\n".join(parts)
        out.write_text(content, encoding="utf-8")
    else:  # .vtt
        parts = ["WEBVTT", ""]
        for a, b, txt in entries:
            parts.append(f"{_fmt(a, '.')} --> {_fmt(b, '.')}\n{txt}\n")
        out.write_text("\n".join(parts), encoding="utf-8")
    return out


# 字幕里常见的样式/定位标记：<i> <b> <u> <font ...> 以及 ASS 的 {\an8} {\pos(...)}
TAG = re.compile(r"</?[a-zA-Z][^>]*>|\{\\[^}]*\}")


def to_text(entries, path: Path) -> Path:
    """字幕转成纯文本：只要台词，丢掉时间轴和所有样式标记。"""
    out = path.with_suffix(".txt")
    if out.exists():
        out = path.with_suffix(f".{time.strftime('%H%M%S')}.txt")
    lines = []
    for _a, _b, txt in entries:
        clean = TAG.sub("", txt)
        clean = re.sub(r"[ \t]+", " ", clean).strip()
        if clean:
            lines.append(clean)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    src = Path(sys.argv[1])
    if not src.exists():
        print(f"找不到文件：{src}")
        sys.exit(1)
    if src.suffix.lower() not in {".srt", ".vtt"}:
        print(f"暂不支持 {src.suffix}。只支持 srt / vtt")
        sys.exit(1)
    target = "." + (sys.argv[2] if len(sys.argv) > 2 else
                     ("vtt" if src.suffix.lower() == ".srt" else "srt")).lower().lstrip(".")
    if target not in {".srt", ".vtt"}:
        print(f"暂不支持转成 {target}。只支持 srt / vtt")
        sys.exit(1)
    if target == src.suffix.lower():
        print("源文件和目标格式相同，不需要转换。")
        sys.exit(0)

    entries = parse(src)
    if not entries:
        print("没有解析到任何字幕条目。文件可能不是标准 SRT/VTT，或内容为空。")
        print("提示：VTT 文件必须以 WEBVTT 开头（程序会自动兼容缺失的情况）")
        sys.exit(1)

    out = write(entries, src, target)
    print(f"开始转换：{src.name} → {target}（本机转换，不上传）")
    print(f"完成！共 {len(entries)} 条字幕，输出文件：{out}")
    print("注意：原有样式（粗体/斜体/位置/对齐/颜色）不保留，只保留文本与时间。")
