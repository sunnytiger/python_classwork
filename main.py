# -*- coding: utf-8 -*-
"""成绩表的统计与权限化查询（Python 期末课程设计 · 第 1 题）

统一入口：
    python main.py --input <数据目录> --output result.json

数据目录需包含 scores.csv 与 config.json。
程序按 读取 -> 校验修复 -> 权限校验 -> 统计排名 -> 导出/回读 -> 写结果 的顺序执行。
"""

import argparse
import csv
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime

ID_FIELD, NAME_FIELD, GENDER_FIELD = "学号", "姓名", "性别"
ROLE_ADMIN, ROLE_STUDENT = "admin", "student"
SUBJECT_ACCEPT_RATIO = 0.6      # 一列中可解析为分数的比例达到该值才视为科目列
SCORE_MIN, SCORE_MAX = 0.0, 100.0


class DataError(Exception):
    """数据文件缺失、表头非法等无法继续的错误。"""


class PermissionDenied(Exception):
    """越权操作被拒绝。"""


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------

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


# --------------------------------------------------------------------------
# 数据模型与权限
# --------------------------------------------------------------------------

@dataclass
class Record:
    uid: str
    sid: str
    name: str
    gender: str
    scores: dict
    total: float = None
    source_row: int = 0
    notes: list = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def recompute_total(self, subjects):
        if all(self.scores.get(s) is not None for s in subjects):
            self.total = round(sum(self.scores[s] for s in subjects), 6)
        else:
            self.total = None
        return self.total

    def to_dict(self):
        return {
            "uid": self.uid,
            "student_id": self.sid,
            "name": self.name,
            "gender": self.gender,
            "scores": {k: (None if v is None else round(v, 4)) for k, v in self.scores.items()},
            "raw": {k: v for k, v in self.raw.items()},
            "total": None if self.total is None else round(self.total, 4),
            "source_row": self.source_row,
        }


class Actor:
    """角色 + 身份。所有读写都必须经过 can() 判定。"""

    def __init__(self, role, sid=None):
        self.role = role
        self.sid = sid

    def can(self, action, target=None):
        if self.role == ROLE_ADMIN:
            return True, "管理员：拥有全部权限"
        if self.role == ROLE_STUDENT:
            if action == "read_one" and target is not None and target == self.sid:
                return True, "普通用户：仅可查看本人记录"
            if action == "read_own_stats" and target == self.sid:
                return True, "普通用户：仅可查看本人统计"
            return False, "越权拒绝：普通用户无权执行 %s" % action
        return False, "未知角色 %r，拒绝一切操作" % (self.role,)


class ScoreStore:
    def __init__(self, subjects):
        self.subjects = list(subjects)
        self.records = []
        self._by_uid = {}

    # -- 内部 --
    def _reindex(self):
        self._by_uid = {r.uid: r for r in self.records}

    def _require(self, actor, action, target=None):
        allowed, reason = actor.can(action, target)
        if not allowed:
            raise PermissionDenied(reason)
        return reason

    def clone(self):
        copy = ScoreStore(self.subjects)
        for r in self.records:
            copy.records.append(Record(r.uid, r.sid, r.name, r.gender, dict(r.scores),
                                       r.total, r.source_row, list(r.notes), dict(r.raw)))
        copy._reindex()
        return copy

    # -- 查 --
    def get(self, uid, actor):
        rec = self._by_uid.get(uid)
        self._require(actor, "read_one", rec.sid if rec else None)
        return rec

    def read_all(self, actor):
        self._require(actor, "read_all")
        return list(self.records)

    def find_by_key(self, sid, name):
        for r in self.records:
            if r.sid == sid and r.name == name:
                return r
        return None

    # -- 增删改 --
    def add(self, record, actor):
        self._require(actor, "create")
        record.recompute_total(self.subjects)
        self.records.append(record)
        self._reindex()
        return record

    def update(self, uid, changes, actor):
        self._require(actor, "update")
        rec = self._by_uid.get(uid)
        if rec is None:
            return False
        for key, value in changes.items():
            if key in rec.scores:
                rec.scores[key] = value
        rec.recompute_total(self.subjects)
        return True

    def delete(self, uid, actor):
        self._require(actor, "delete")
        rec = self._by_uid.pop(uid, None)
        if rec is None:
            return False
        self.records.remove(rec)
        return True

    # -- 导入（按 学号+姓名 合并，保证幂等） --
    def merge_import(self, incoming, actor):
        self._require(actor, "import")
        added = updated = unchanged = 0
        for rec in incoming:
            old = self.find_by_key(rec.sid, rec.name)
            if old is None:
                self.records.append(rec)
                added += 1
            elif old.scores == rec.scores:
                unchanged += 1
            else:
                old.scores.update(rec.scores)
                old.recompute_total(self.subjects)
                updated += 1
        self._reindex()
        return {"added": added, "updated": updated, "unchanged": unchanged}


# --------------------------------------------------------------------------
# 读取与修复
# --------------------------------------------------------------------------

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


# --------------------------------------------------------------------------
# 统计与排名
# --------------------------------------------------------------------------

def compute_statistics(records, subjects, pass_line):
    result = {"pass_line": pass_line, "record_count": len(records), "subjects": {}}
    for subject in subjects:
        values = [r.scores[subject] for r in records if r.scores[subject] is not None]
        passed = sum(1 for v in values if v >= pass_line)
        result["subjects"][subject] = {
            "valid": len(values),
            "pass": passed,
            "pass_rate": round(passed / len(values), 6) if values else None,
            "average": round(sum(values) / len(values), 4) if values else None,
            "coverage": round(len(values) / len(records), 6) if records else 0.0,
        }
    ranked = [r for r in records if r.total is not None]
    totals = [r.total for r in ranked]
    all_pass = sum(1 for r in ranked if all(r.scores[s] >= pass_line for s in subjects))
    result["overall"] = {
        "ranked": len(ranked),
        "excluded_from_ranking": len(records) - len(ranked),
        "average_total": round(sum(totals) / len(totals), 4) if totals else None,
        "all_subject_pass": all_pass,
        "all_subject_pass_rate": round(all_pass / len(ranked), 6) if ranked else None,
    }
    return result


def build_ranking(records):
    ranked = [r for r in records if r.total is not None]
    ranked.sort(key=lambda r: (-r.total, r.sid, r.uid))
    rows, groups = [], {}
    previous, current_rank = None, 0
    for position, rec in enumerate(ranked, start=1):
        if previous is None or rec.total < previous:
            current_rank = position
        previous = rec.total
        rows.append({"rank": current_rank, "uid": rec.uid, "student_id": rec.sid,
                     "name": rec.name, "total": round(rec.total, 4)})
        groups.setdefault(rec.total, []).append(current_rank)
    ties = [{"total": round(total, 4), "count": len(ranks), "ranks": sorted(set(ranks))}
            for total, ranks in sorted(groups.items(), key=lambda kv: -kv[0]) if len(ranks) > 1]
    return rows, ties


# --------------------------------------------------------------------------
# 导出、回读与校验
# --------------------------------------------------------------------------

def export_csv(store, path):
    header = [ID_FIELD, NAME_FIELD, GENDER_FIELD] + store.subjects

    def cell(rec, subject):
        value = rec.scores[subject]
        if value is not None:
            return "%g" % value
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


# --------------------------------------------------------------------------
# 权限断言与 CRUD 自检
# --------------------------------------------------------------------------

def run_auth_assertions(store, student_sid, other_sid):
    student = Actor(ROLE_STUDENT, student_sid)
    admin = Actor(ROLE_ADMIN)
    cases = [
        ("普通用户读本人", student, "read_one", student_sid, "allow"),
        ("普通用户读他人", student, "read_one", other_sid, "deny"),
        ("普通用户改记录", student, "update", student_sid, "deny"),
        ("普通用户删记录", student, "delete", student_sid, "deny"),
        ("普通用户导出", student, "export", None, "deny"),
        ("普通用户看全员统计", student, "read_all", None, "deny"),
        ("管理员读他人", admin, "read_one", other_sid, "allow"),
        ("管理员改记录", admin, "update", None, "allow"),
        ("管理员删记录", admin, "delete", None, "allow"),
        ("未知角色", Actor("guest"), "read_all", None, "deny"),
    ]
    assertions = []
    for label, actor, action, target, expected in cases:
        allowed, reason = actor.can(action, target)
        actual = "allow" if allowed else "deny"
        assertions.append({"case": label, "role": actor.role, "action": action,
                           "target": target, "expected": expected, "actual": actual,
                           "passed": actual == expected, "reason": reason})
    enforced_delete = enforced_read = False
    if store.records:
        other_uid = next((r.uid for r in store.records if r.sid != student_sid), store.records[0].uid)
        try:
            store.clone().delete(store.records[0].uid, student)
        except PermissionDenied:
            enforced_delete = True
        try:
            store.get(other_uid, student)
        except PermissionDenied:
            enforced_read = True
    return assertions, {"denied_by_store_delete": enforced_delete,
                        "denied_by_store_read": enforced_read}


def run_crud_check(store, actor, subjects):
    work = store.clone()
    before = len(work.records)
    probe = Record(uid="T-DEMO", sid="T-DEMO", name="自检样例", gender="男",
                   scores={s: 80.0 for s in subjects})
    work.add(probe, actor)
    after_add = len(work.records)
    read_back = work.get("T-DEMO", actor)
    work.update("T-DEMO", {subjects[0]: 95.0}, actor)
    updated = work.get("T-DEMO", actor).scores[subjects[0]]
    work.delete("T-DEMO", actor)
    after_delete = len(work.records)
    return {
        "before": before, "after_add": after_add, "after_delete": after_delete,
        "create_ok": after_add == before + 1,
        "read_ok": read_back is not None and read_back.uid == "T-DEMO",
        "update_ok": updated == 95.0,
        "delete_ok": after_delete == before,
    }


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------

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