# -*- coding: utf-8 -*-
"""读取与修复：config、表头、科目识别、逐行校验建记录。"""

import csv
import json
import os

from .constants import ID_FIELD, NAME_FIELD, GENDER_FIELD, SUBJECT_ACCEPT_RATIO
from .errors import DataError
from .records import Record
from .util import norm, parse_score


def read_config(input_dir):
    path = os.path.join(input_dir, "config.json")
    if not os.path.exists(path):
        raise DataError("缺少 config.json：%s" % path)
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            cfg = json.load(handle)
    except (OSError, ValueError) as exc:
        raise DataError("config.json 无法解析：%s" % exc)
    if "pass_line" not in cfg:
        raise DataError("config.json 缺少 pass_line 字段")
    try:
        cfg["pass_line"] = float(cfg["pass_line"])
    except (TypeError, ValueError):
        raise DataError("pass_line 不是数字：%r" % (cfg.get("pass_line"),))
    cfg.setdefault("need_export", True)
    return cfg


def read_table(path):
    if not os.path.exists(path):
        raise DataError("缺少成绩表：%s" % path)
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            rows = [row for row in csv.reader(handle)]
    except OSError as exc:
        raise DataError("成绩表读取失败：%s" % exc)
    if not rows:
        raise DataError("成绩表为空文件")
    header = [norm(h) for h in rows[0]]
    if ID_FIELD not in header:
        raise DataError("表头缺少 %s 列，实际表头：%s" % (ID_FIELD, header))
    return header, rows[1:]


def detect_subjects(header, data_rows):
    """除身份列外，可解析比例达标的列视为科目，避免把 班级/备注 误当分数。"""
    skip = {ID_FIELD, NAME_FIELD, GENDER_FIELD}
    candidates = [h for h in header if h and h not in skip]
    if not data_rows:
        if not candidates:
            raise DataError("表头中没有任何科目列：%s" % header)
        return candidates
    subjects = []
    for idx, name in enumerate(header):
        if not name or name in skip or name in subjects:
            continue
        seen = ok = 0
        for row in data_rows:
            if idx >= len(row):
                continue
            status = parse_score(row[idx])[1]
            if status == "empty":
                continue
            seen += 1
            if status in ("ok", "out_of_range"):
                ok += 1
        if seen and ok / seen >= SUBJECT_ACCEPT_RATIO:
            subjects.append(name)
    if not subjects:
        raise DataError("未识别到任何科目列，表头：%s" % header)
    return subjects


def build_records(header, data_rows, subjects, issues):
    """逐行校验并就地修复；所有行都保留，不因脏数据丢记录。"""
    index = {name: i for i, name in enumerate(header)}
    seen_ids = {}
    records = []
    for offset, raw in enumerate(data_rows, start=2):
        if not any(norm(cell) for cell in raw):
            continue
        row = list(raw) + [""] * (len(header) - len(raw))
        if len(raw) > len(header):
            issues.append({"row": offset, "type": "extra_field", "decision": "ignore_extra",
                           "note": "该行字段数多于表头，多余字段已忽略"})

        sid = norm(row[index[ID_FIELD]]) if ID_FIELD in index else ""
        name = norm(row[index[NAME_FIELD]]) if NAME_FIELD in index else ""
        gender = norm(row[index[GENDER_FIELD]]) if GENDER_FIELD in index else ""

        if not sid:
            sid = "ROW%d" % offset
            issues.append({"row": offset, "type": "missing_id", "student_id": "",
                           "decision": "assign_placeholder",
                           "note": "学号缺失，生成临时键 %s，记录保留" % sid})

        uid = sid
        if sid in seen_ids:
            seen_ids[sid] += 1
            uid = "%s#%d" % (sid, seen_ids[sid])
            issues.append({"row": offset, "type": "duplicate_id", "student_id": sid,
                           "decision": "keep_both",
                           "note": "学号重复第 %d 次，保留全部记录，内部键改为 %s" % (seen_ids[sid], uid)})
        else:
            seen_ids[sid] = 1

        scores = {}
        raw_scores = {}
        for subject in subjects:
            raw_value = row[index[subject]]
            value, status = parse_score(raw_value)
            if status == "ok":
                scores[subject] = value
            else:
                scores[subject] = None
                raw_scores[subject] = norm(raw_value)
            if status != "ok":
                decisions = {"empty": "leave_missing", "non_numeric": "keep_raw_mark_missing",
                             "out_of_range": "keep_raw_exclude_from_stats"}
                issues.append({"row": offset, "student_id": sid, "field": subject,
                               "raw": norm(raw_value), "type": status,
                               "decision": decisions[status],
                               "note": {"empty": "空值按缺失处理，不计入该科分母",
                                        "non_numeric": "保留原值并标记缺失，不做猜测性填充",
                                        "out_of_range": "超出 0-100，保留原值但不参与统计"}[status]})

        rec = Record(uid=uid, sid=sid, name=name, gender=gender, scores=scores,
                     source_row=offset, raw=raw_scores)
        rec.recompute_total(subjects)
        records.append(rec)
    return records
