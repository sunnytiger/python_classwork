# -*- coding: utf-8 -*-
"""成绩表的统计与权限化查询（Python 期末课程设计 · 第 1 题）

统一入口：
    python main.py --input <数据目录> --output result.json

数据目录需包含 scores.csv 与 config.json。核心实现见 web_scores 包，
按 读取 -> 校验修复 -> 权限校验 -> 统计排名 -> 导出/回读 -> 写结果 的顺序执行。
"""

import argparse
import sys

from web_scores import DataError, PermissionDenied, ROLE_ADMIN, ROLE_STUDENT, run


def main(argv=None):
    parser = argparse.ArgumentParser(description="成绩表统计与权限化查询")
    parser.add_argument("--input", required=True, help="数据目录")
    parser.add_argument("--output", required=True, help="result.json 路径")
    parser.add_argument("--role", default=ROLE_ADMIN, choices=[ROLE_ADMIN, ROLE_STUDENT])
    parser.add_argument("--sid", default=None, help="普通用户模式下的本人学号")
    args = parser.parse_args(argv)
    try:
        result = run(args.input, args.output, args.role, args.sid)
    except (DataError, PermissionDenied, OSError) as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 2
    stats = result["statistics"]["subjects"]
    detail = "，".join("%s 及格率 %.2f%%" % (k, (v["pass_rate"] or 0) * 100) for k, v in stats.items())
    print("已处理 %d 条记录，%s；结果写入 %s" % (result["summary"]["records"], detail, args.output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
