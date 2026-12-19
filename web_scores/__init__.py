# -*- coding: utf-8 -*-
"""成绩表的统计与权限化查询 —— 核心包。

六层：入口(main.py) -> 读取(reader) -> 修复(reader.build_records)
      -> 存储与权限(records) -> 统计(stats) -> 输出(output)。
"""

from .constants import ROLE_ADMIN, ROLE_STUDENT
from .core import run
from .errors import DataError, PermissionDenied

__all__ = ["run", "DataError", "PermissionDenied", "ROLE_ADMIN", "ROLE_STUDENT"]
