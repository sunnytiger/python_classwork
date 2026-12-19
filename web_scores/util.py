# -*- coding: utf-8 -*-
"""基础工具：规范化、分数解析、原子写入。"""

import os
import unicodedata

from .constants import SCORE_MIN, SCORE_MAX


def norm(value):
    """统一全角/半角、去首尾空白，避免 '９０'、' 90 ' 这类隐形脏值。"""
    if value is None:
        return ""
    return unicodedata.normalize("NFKC", str(value)).strip()


def parse_score(raw):
    """返回 (分数, 状态)。状态: ok / empty / non_numeric / out_of_range。"""
    text = norm(raw)
    if text == "":
        return None, "empty"
    try:
        value = float(text)
    except ValueError:
        return None, "non_numeric"
    if value != value or value in (float("inf"), float("-inf")):
        return None, "non_numeric"
    if value < SCORE_MIN or value > SCORE_MAX:
        return value, "out_of_range"
    return value, "ok"


def atomic_write_text(path, text, encoding="utf-8"):
    """临时文件中转 + os.replace 原子替换；失败时清理临时文件，原文件保持不变。"""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding=encoding, newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
