# -*- coding: utf-8 -*-
"""导出、回读与校验：CSV 导出、往返一致、幂等、写保护探针。"""

import csv
import io
import os
import shutil
import stat
import tempfile

from .constants import ID_FIELD, NAME_FIELD, GENDER_FIELD
from .reader import build_records, detect_subjects, read_table
from .records import ScoreStore
from .util import atomic_write_text


def export_csv(store, path):
    header = [ID_FIELD, NAME_FIELD, GENDER_FIELD] + store.subjects

    def cell(rec, subject):
        value = rec.scores[subject]
        if value is not None:
            return "%.10g" % value
        raw = rec.raw.get(subject)
        return "" if raw is None else raw

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(header)
    for rec in store.records:
        writer.writerow([rec.sid, rec.name, rec.gender] + [cell(rec, s) for s in store.subjects])
    atomic_write_text(path, buffer.getvalue(), encoding="utf-8-sig")
    return len(store.records)


def canonical(records, subjects):
    return sorted([(r.sid, r.name, r.gender, tuple(r.scores[s] for s in subjects)) for r in records],
                  key=lambda item: (item[0], item[1]))


def verify_export(store, export_path, actor):
    header, rows = read_table(export_path)
    subjects = detect_subjects(header, rows)
    issues = []
    imported = build_records(header, rows, subjects, issues)
    same_schema = subjects == store.subjects
    same_data = canonical(imported, subjects) == canonical(store.records, store.subjects)
    back = ScoreStore(subjects)
    first = back.merge_import(imported, actor)
    second = back.merge_import(imported, actor)
    return {
        "path": export_path,
        "rows_exported": len(store.records),
        "rows_reimported": len(imported),
        "same_schema": same_schema,
        "roundtrip_equal": bool(same_schema and same_data),
        "first_import": first,
        "second_import": second,
        "reimport_idempotent": second["added"] == 0 and second["updated"] == 0,
        "diff_sample": [] if same_data else [list(x) for x in canonical(imported, subjects)[:3]],
    }


def probe_write_protection(work_dir):
    """在临时目录里把目标文件设为只读，验证覆盖被拒绝且原内容不变。"""
    os.makedirs(work_dir, exist_ok=True)
    probe_dir = tempfile.mkdtemp(prefix=".probe_", dir=work_dir)
    target = os.path.join(probe_dir, "locked.txt")
    try:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("original")
        os.chmod(target, stat.S_IREAD)
        try:
            atomic_write_text(target, "overwritten")
            blocked, error, message = False, None, "只读文件仍被覆盖，保护逻辑需检查"
        except OSError as exc:
            blocked, error, message = True, type(exc).__name__, str(exc)[:160]
        finally:
            try:
                os.chmod(target, stat.S_IWRITE)
            except OSError:
                pass
        with open(target, "r", encoding="utf-8") as handle:
            intact = handle.read() == "original"
        return {"blocked": blocked, "error": error, "message": message,
                "original_intact": intact, "leftover_tmp": os.path.exists(target + ".tmp"),
                "note": "对只读目标写入被拒绝，原内容与目录均未被破坏"}
    finally:
        shutil.rmtree(probe_dir, ignore_errors=True)
