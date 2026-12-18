# -*- coding: utf-8 -*-
"""找一个外部程序装在哪。

原来的做法只查两个固定安装路径，用户把 LibreOffice 装在 D 盘、或者装在
"Program Files" 之外的自定义目录时，程序就永远认为"没装"。

这里按"越可靠越先试"的顺序找：
  1. 固定安装路径 —— 最常见，一次 stat 就够，最快
  2. 系统 PATH —— 用户把它加进 PATH 时能命中（shutil.which）
  3. 注册表登记 —— 安装程序写进去的，装在 D 盘也能被记到
  4. 常见位置扫一遍 —— Program Files*、各盘根目录、%LOCALAPPDATA%\\Programs

只扫已知目录、不做全盘遍历：全盘扫要几十秒，而且没意义。
找到就缓存；没找到不缓存（用户装完再点一次就能认出来，不用重启）。

注册表这块必须往下钻子键，因为真实布局是这样的（实测）：
  HKLM\\SOFTWARE\\LibreOffice\\LibreOffice\\26.8   Path        = ...\\soffice.exe
  HKLM\\SOFTWARE\\LibreOffice\\UNO\\InstallPath     (默认值)    = ...\\LibreOffice\\program
  HKLM\\SOFTWARE\\calibre 64bit\\Installer          InstallPath = C:\\Program Files\\Calibre2\\
版本号那层（26.8）会随升级变，所以不能写死路径，只能整棵子树找值。
"""
from __future__ import annotations

import glob
import os
import shutil
from pathlib import Path

_hits: dict[str, str | None] = {}

# 注册表里最多往下看两层就够（上面那些真实布局都在第 1-2 层）
_MAX_DEPTH = 2


def _reg_values(root_path: str, depth: int = _MAX_DEPTH) -> list[str]:
    """把一棵注册表子树里所有"看起来像路径"的字符串值收集出来。"""
    try:
        import winreg
    except ImportError:      # 非 Windows：这套找法本来就用不上
        return []

    out: list[str] = []

    def walk(hive, path: str, level: int):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                key = winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with key:
                # 先读本键的所有值
                i = 0
                while True:
                    try:
                        name, val, _ = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    i += 1
                    if isinstance(val, str) and val.strip():
                        v = val.strip().strip('"')
                        # 只留像路径的：盘符开头或 UNC 开头，避免把版本号之类当路径
                        if (len(v) > 2 and v[1] == ":") or v.startswith("\\\\"):
                            if v not in out:
                                out.append(v)
                # 再往下钻子键
                if level < depth:
                    j = 0
                    while True:
                        try:
                            sub = winreg.EnumKey(key, j)
                        except OSError:
                            break
                        j += 1
                        walk(hive, path + "\\" + sub, level + 1)

    import winreg
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        walk(hive, root_path, 0)
    return out


def _probe(candidate: Path, exe_names) -> str | None:
    """给一个路径（可能是 exe，也可能是安装目录），找出里面的目标 exe。"""
    if candidate.is_file():
        if candidate.name.lower() in {n.lower() for n in exe_names}:
            return str(candidate)
        return None
    if not candidate.is_dir():
        return None
    for name in exe_names:
        for sub in ("", "program", "bin", "Program", "app"):
            p = candidate / sub / name if sub else candidate / name
            if p.is_file():
                return str(p)
    return None


def find_program(key: str, exe_names, fixed=(), reg_paths=(), patterns=()) -> str | None:
    """按固定路径 → PATH → 注册表 → 常见位置 的顺序找 exe，返回完整路径。

    key 只用来做缓存的名字，和调用方对得上就行。
    """
    if _hits.get(key):       # 已经找到过，直接用
        return _hits[key]

    found = None

    for p in fixed:
        if Path(p).is_file():
            found = str(p)
            break

    if not found:
        for name in exe_names:
            got = shutil.which(name)
            if got:
                found = got
                break

    if not found:
        for rp in reg_paths:
            for val in _reg_values(rp):
                # 值可能直接是 exe，也可能是个安装目录
                got = _probe(Path(val), exe_names)
                if got:
                    found = got
                    break
            if found:
                break

    if not found:
        for pat in patterns:
            for hit in sorted(glob.glob(os.path.expandvars(pat))):
                if Path(hit).is_file():
                    found = hit
                    break
            if found:
                break

    if found:
        _hits[key] = found
    return found