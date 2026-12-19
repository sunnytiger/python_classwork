# -*- coding: utf-8 -*-
"""主流程：把六层串起来，输出 result.json。"""

import json
import os
import tempfile
from datetime import datetime

from .auth_checks import run_auth_assertions, run_crud_check
from .constants import GENDER_FIELD, NAME_FIELD, ROLE_ADMIN, ROLE_STUDENT
from .errors import DataError
from .output import export_csv, probe_write_protection, verify_export
from .reader import build_records, detect_subjects, read_config, read_table
from .records import Actor, ScoreStore
from .stats import build_ranking, compute_statistics
from .util import atomic_write_text, norm


def run(input_dir, output_path, role=ROLE_ADMIN, sid=None):
    config = read_config(input_dir)
    pass_line = config["pass_line"]
    header, rows = read_table(os.path.join(input_dir, "scores.csv"))
    subjects = detect_subjects(header, rows)
    issues = []
    for column in (NAME_FIELD, GENDER_FIELD):
        if column not in header:
            issues.append({"row": 1, "type": "missing_column", "field": column,
                           "decision": "fill_empty",
                           "note": "表头缺少 %s 列，按空值处理，不影响其余字段" % column})
    records = build_records(header, rows, subjects, issues)

    store = ScoreStore(subjects)
    admin = Actor(ROLE_ADMIN)
    for rec in records:
        store.add(rec, admin)

    student_sid = sid or next((r.sid for r in records if r.name), None) or "NO_STUDENT"
    other_sid = next((r.sid for r in records if r.sid != student_sid), None) or "NO_OTHER"

    statistics = compute_statistics(records, subjects, pass_line)
    ranking, ties = build_ranking(records)
    assertions, enforcement = run_auth_assertions(store, student_sid, other_sid)
    crud = run_crud_check(store, admin, subjects)

    output_dir = os.path.dirname(os.path.abspath(output_path))
    if config["need_export"]:
        export_target = os.path.join(output_dir, "export_scores.csv")
    else:
        # 配置明确不导出时只在临时目录做往返校验，不在输出目录留文件
        export_target = os.path.join(tempfile.mkdtemp(prefix="export_check_"), "export_scores.csv")

    if role == ROLE_ADMIN:
        exported = export_csv(store, export_target)
        export_check = verify_export(store, export_target, admin)
        export_check["rows_exported"] = exported
        export_check["need_export"] = bool(config["need_export"])
        scope_statistics, scope_ranking = statistics, {"list": ranking, "tie_groups": ties}
    else:
        # 普通用户没有导出权限：拒绝并留痕，而不是静默跳过
        allowed, reason = Actor(ROLE_STUDENT, student_sid).can("export")
        export_check = {"skipped": True, "blocked": not allowed, "reason": reason,
                        "rows_exported": 0, "rows_reimported": 0, "same_schema": None,
                        "roundtrip_equal": None, "first_import": None, "second_import": None,
                        "reimport_idempotent": None, "diff_sample": [], "need_export": bool(config["need_export"])}
        me = next((r for r in records if r.sid == student_sid), None)
        if me is None:
            raise DataError("普通用户 %r 在数据中不存在" % student_sid)
        scope_statistics = compute_statistics([me], subjects, pass_line)
        own_rank = next((row for row in ranking if row["uid"] == me.uid), None)
        scope_ranking = {"list": [own_rank] if own_rank else [], "tie_groups": []}

    result = {
        "task": "web_scores",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "input_dir": os.path.abspath(input_dir),
        "role": role,
        "scope": "all" if role == ROLE_ADMIN else "self",
        "config": {"pass_line": pass_line, "need_export": bool(config["need_export"])},
        "summary": {
            "raw_rows": len([r for r in rows if any(norm(c) for c in r)]),
            "records": len(store.records),
            "records_preserved": len(store.records) == len([r for r in rows if any(norm(c) for c in r)]),
            "valid_totals": len([r for r in store.records if r.total is not None]),
            "issue_count": len(issues),
            "subjects": subjects,
        },
        "statistics": scope_statistics,
        "ranking": scope_ranking,
        "auth_assertions": {"assertions": assertions, "enforcement": enforcement,
                            "all_passed": all(a["passed"] for a in assertions)
                                          and (enforcement["denied_by_store_delete"]
                                               and enforcement["denied_by_store_read"]
                                               if store.records else True)},
        "crud_check": crud,
        "issues": issues,
        "repair_log": {
            "policy": {
                "empty": "按缺失处理，不猜测填充",
                "non_numeric": "保留原值并标记缺失",
                "out_of_range": "保留原值，不截断，不参与统计",
                "duplicate_id": "全部保留，内部键追加序号",
                "missing_id": "生成临时键，记录不丢",
                "missing_column": "整列缺失时补空值，不中断流程",
            },
            "total_issues": len(issues),
            "by_type": {t: sum(1 for i in issues if i["type"] == t)
                        for t in sorted({i["type"] for i in issues})},
        },
        "export_check": export_check,
        "write_protection": {
            "atomic_write": True,
            "probe": probe_write_protection(output_dir),
        },
    }

    if role == ROLE_STUDENT:
        me = next((r for r in records if r.sid == student_sid), None)
        result["student_view"] = {
            "record": me.to_dict(),
            "rank": next((row for row in ranking if row["uid"] == me.uid), None),
            "statistics": compute_statistics([me], subjects, pass_line),
        }

    text = json.dumps(result, ensure_ascii=False, indent=2)
    atomic_write_text(output_path, text)
    return result
