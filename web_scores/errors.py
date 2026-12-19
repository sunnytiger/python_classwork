# -*- coding: utf-8 -*-
"""程序级异常。"""


class DataError(Exception):
    """数据文件缺失、表头非法等无法继续的错误。"""


class PermissionDenied(Exception):
    """越权操作被拒绝。"""
