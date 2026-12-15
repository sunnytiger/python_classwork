# -*- coding: utf-8 -*-
"""边界/异常用例生成与执行，输出用例表与对比结果。"""

import csv
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "..", "..", "..", "..", "Doubao", "chats")  # 占位，实际用 --src
CASES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cases")


def read_rows(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.reader(handle)]


def write_rows(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows(rows)


def make_case(name, rows, config, drop_config=False, bad_config=False, drop_scores=False):
    folder = os.path.join(CASES_DIR, name)
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(folder)
    if not drop_scores:
        write_rows(os.path.join(folder, "scores.csv"), rows)
    if not drop_config:
        with open(os.path.join(folder, "config.json"), "w", encoding="utf-8") as handle:
            if bad_config:
                handle.write('{"pass_line": 59, "need_export": true')
            else:
                json.dump(config, handle, ensure_ascii=False)
    return folder


def run_case(folder, output_name="result.json"):
    out_dir = os.path.join(folder, "out")
    os.makedirs(out_dir, exist_ok=True)
    output = os.path.join(out_dir, output_name)
    proc = subprocess.run([sys.executable, os.path.join(ROOT, "main.py"),
                           "--input", folder, "--output", output],
                          capture_output=True, text=True, errors="replace", timeout=120)
    payload = None
    if proc.returncode == 0 and os.path.exists(output):
        with open(output, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    return proc, payload, output


def baseline(rows, pass_line):
    """独立基线：不复用 main.py 的任何代码，用最朴素的方式重算。"""
    header = rows[0]
    index = {h: i for i, h in enumerate(header)}
    subjects = [h for h in header if h not in ("学号", "姓名", "性别")]
    stats = {}
    for subject in subjects:
        values, passed = [], 0
        for row in rows[1:]:
            cell = row[index[subject]].strip() if index[subject] < len(row) else ""
            try:
                value = float(cell)
            except ValueError:
                continue
            if value < 0 or value > 100:
                continue
            values.append(value)
            if value >= pass_line:
                passed += 1
        stats[subject] = (len(values), passed, passed / len(values) if values else None,
                          sum(values) / len(values) if values else None)
    return stats


def main():
    src_dir = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("WEB_DATA", "")
    if not src_dir or not os.path.isdir(src_dir):
        print("usage: python run_cases.py <data_web_dir>")
        return 2
    rows = read_rows(os.path.join(src_dir, "scores.csv"))
    header, body = rows[0], rows[1:]

    cases = []

    # ---------- 正常 ----------
    cases.append(("N1_public", "正常", "公共数据包原样运行",
                  make_case("N1_public", rows, {"pass_line": 59, "need_export": True}), 0,
                  {"records": 60, "issue_count": 3, "roundtrip": True, "idempotent": True}))
    cases.append(("N2_clean", "正常", "清洗掉 3 处脏行后的干净数据",
                  make_case("N2_clean", [header] + [r for i, r in enumerate(body, start=2)
                                                    if i not in (22, 40, 45)],
                            {"pass_line": 59, "need_export": True}), 0,
                  {"records": 57, "issue_count": 0, "roundtrip": True}))
    cases.append(("N3_pass75", "正常", "及格线改为 75",
                  make_case("N3_pass75", rows, {"pass_line": 75, "need_export": True}), 0,
                  {"records": 60, "pass_line": 75.0}))
    cases.append(("N4_need_export_false", "正常", "need_export=false",
                  make_case("N4_need_export_false", rows, {"pass_line": 59, "need_export": False}), 0,
                  {"records": 60, "export_file": False}))

    # ---------- 边界 ----------
    cases.append(("B1_pass0", "边界", "及格线 0：全员及格",
                  make_case("B1_pass0", rows, {"pass_line": 0, "need_export": True}), 0,
                  {"records": 60, "min_pass_rate": 1.0}))
    cases.append(("B2_pass100", "边界", "及格线 100：只有满分及格",
                  make_case("B2_pass100", rows, {"pass_line": 100, "need_export": True}), 0,
                  {"records": 60, "max_pass_rate": 0.05}))
    cases.append(("B3_empty", "边界", "只有表头、零记录",
                  make_case("B3_empty", [header], {"pass_line": 59, "need_export": True}), 0,
                  {"records": 0}))
    cases.append(("B4_all_tie", "边界", "全员同分，60 人并列第 1",
                  make_case("B4_all_tie",
                            [header] + [[r[0], r[1], r[2], "80", "80", "80"] for r in body],
                            {"pass_line": 59, "need_export": True}), 0,
                  {"records": 60, "rank1_count": 60, "tie_groups": 1}))
    cases.append(("B5_no_name", "边界", "表头缺少姓名列",
                  make_case("B5_no_name", [[h for h in header if h != "姓名"]] +
                            [[c for i, c in enumerate(r) if i != header.index("姓名")] for r in body],
                            {"pass_line": 59, "need_export": True}), 0,
                  {"records": 60, "has_missing_column": True}))
    cases.append(("B6_fullwidth", "边界", "前 5 行分数写成全角数字",
                  make_case("B6_fullwidth",
                            [header] + [[c.translate(str.maketrans("0123456789", "０１２３４５６７８９"))
                                         if i < 5 and j >= 3 else c for j, c in enumerate(r)]
                                        for i, r in enumerate(body)],
                            {"pass_line": 59, "need_export": True}), 0,
                  {"records": 60, "issue_count": 3}))

    # ---------- 异常 ----------
    cases.append(("E1_no_config", "异常", "缺少 config.json",
                  make_case("E1_no_config", rows, None, drop_config=True), 2, {"no_output": True}))
    cases.append(("E2_bad_config", "异常", "config.json 语法错误",
                  make_case("E2_bad_config", rows, None, bad_config=True), 2, {"no_output": True}))
    cases.append(("E3_no_scores", "异常", "缺少 scores.csv",
                  make_case("E3_no_scores", rows, {"pass_line": 59}, drop_scores=True), 2,
                  {"no_output": True}))
    cases.append(("E4_no_id", "异常", "表头缺少学号列",
                  make_case("E4_no_id", [[h for h in header if h != "学号"]] +
                            [[c for i, c in enumerate(r) if i != 0] for r in body],
                            {"pass_line": 59, "need_export": True}), 2, {"no_output": True}))
    cases.append(("E5_blank_id", "异常", "首行学号为空",
                  make_case("E5_blank_id", [header] + [[""] + body[0][1:]] + body[1:],
                            {"pass_line": 59, "need_export": True}), 0,
                  {"records": 60, "has_missing_id": True}))
    cases.append(("E6_out_of_range", "异常", "分数 120 与 -5",
                  make_case("E6_out_of_range", [header] + body, {"pass_line": 59, "need_export": True}), 0,
                  {"records": 60, "has_out_of_range": True, "out_of_range_count": 2}))
    cases.append(("E7_ragged", "异常", "一行少字段、一行多字段",
                  make_case("E7_ragged", [header] + body[:-2] + [body[-2][:4], body[-1] + ["多余"]],
                            {"pass_line": 59, "need_export": True}), 0,
                  {"records": 60, "has_extra_field": True}))

    # E5/E6 需要改数据：E5 已在构造时改；E6 单独改分数
    e6 = os.path.join(CASES_DIR, "E6_out_of_range", "scores.csv")
    e6_rows = read_rows(e6)
    e6_rows[2][3] = "120"
    e6_rows[3][4] = "-5"
    write_rows(e6, e6_rows)

    results = []
    for code, kind, desc, folder, expect_exit, expect in cases:
        proc, payload, output = run_case(folder)
        observed = {"exit": proc.returncode}
        passed = proc.returncode == expect_exit
        detail = []
        if payload:
            observed["records"] = payload["summary"]["records"]
            observed["issue_count"] = payload["summary"]["issue_count"]
            observed["pass_line"] = payload["config"]["pass_line"]
            observed["roundtrip"] = payload["export_check"].get("roundtrip_equal")
            observed["idempotent"] = payload["export_check"].get("reimport_idempotent")
            rates = [v["pass_rate"] for v in payload["statistics"]["subjects"].values()
                     if v["pass_rate"] is not None]
            if rates:
                observed["min_pass_rate"] = min(rates)
                observed["max_pass_rate"] = max(rates)
            if payload["ranking"]["list"]:
                observed["rank1_count"] = sum(1 for r in payload["ranking"]["list"] if r["rank"] == 1)
                observed["tie_groups"] = len(payload["ranking"]["tie_groups"])
            types = {i["type"] for i in payload["issues"]}
            observed["issue_types"] = sorted(types)
            observed["has_missing_column"] = "missing_column" in types
            observed["has_missing_id"] = "missing_id" in types
            observed["has_extra_field"] = "extra_field" in types
            observed["has_out_of_range"] = "out_of_range" in types
            observed["out_of_range_count"] = sum(1 for i in payload["issues"] if i["type"] == "out_of_range")
        export_path = os.path.join(folder, "out", "export_scores.csv")
        observed["export_file"] = os.path.exists(export_path)

        for key, value in expect.items():
            if key == "no_output":
                actual = not os.path.exists(os.path.join(folder, "out", "result.json"))
            elif key == "has_missing_column":
                actual = observed.get("has_missing_column", False)
            elif key == "has_missing_id":
                actual = observed.get("has_missing_id", False)
            elif key == "has_extra_field":
                actual = observed.get("has_extra_field", False)
            elif key == "has_out_of_range":
                actual = observed.get("has_out_of_range", False)
            elif key == "export_file":
                actual = observed.get("export_file")
            else:
                actual = observed.get(key)
            ok = actual == value
            passed = passed and ok
            detail.append("%s=%s(期望 %s)%s" % (key, actual, value, "" if ok else " ✗"))

        results.append({"case": code, "kind": kind, "desc": desc, "exit": proc.returncode,
                        "expected_exit": expect_exit, "passed": passed,
                        "detail": "；".join(detail), "stderr": (proc.stderr or "").strip()[:120]})

    # 基线对比（N1）
    base = baseline(rows, 59)
    with open(os.path.join(CASES_DIR, "N1_public", "out", "result.json"), encoding="utf-8") as handle:
        n1 = json.load(handle)
    baseline_rows = []
    for subject, (valid, passed, rate, avg) in base.items():
        got = n1["statistics"]["subjects"][subject]
        baseline_rows.append({
            "subject": subject, "baseline_valid": valid, "got_valid": got["valid"],
            "baseline_rate": round(rate, 6), "got_rate": got["pass_rate"],
            "baseline_avg": round(avg, 4), "got_avg": got["average"],
            "match": abs(rate - got["pass_rate"]) < 1e-5 and abs(avg - got["average"]) < 1e-3,
        })

    # 抗硬编码：改及格线后结果必须变
    hardcode = []
    for name in ("N1_public", "N3_pass75", "B1_pass0", "B2_pass100"):
        path = os.path.join(CASES_DIR, name, "out", "result.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        hardcode.append({"case": name, "pass_line": data["config"]["pass_line"],
                         "rates": {k: v["pass_rate"] for k, v in data["statistics"]["subjects"].items()}})

    out = {"cases": results, "baseline": baseline_rows, "hardcode": hardcode,
           "summary": {"total": len(results), "passed": sum(1 for r in results if r["passed"])}}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "case_results.json"),
              "w", encoding="utf-8") as handle:
        json.dump(out, handle, ensure_ascii=False, indent=2)

    lines = ["| 编号 | 类型 | 用例 | 预期退出码 | 实际 | 关键结果 | 结论 |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" %
                     (r["case"], r["kind"], r["desc"], r["expected_exit"], r["exit"],
                      r["detail"] or "-", "通过" if r["passed"] else "未通过"))
    lines += ["", "## 与独立基线对比（N1）", "",
              "| 科目 | 基线有效数 | 程序有效数 | 基线及格率 | 程序及格率 | 基线均分 | 程序均分 | 一致 |",
              "|---|---|---|---|---|---|---|---|"]
    for b in baseline_rows:
        lines.append("| %s | %d | %d | %.6f | %.6f | %.4f | %.4f | %s |" %
                     (b["subject"], b["baseline_valid"], b["got_valid"], b["baseline_rate"],
                      b["got_rate"], b["baseline_avg"], b["got_avg"], "是" if b["match"] else "否"))
    lines += ["", "## 抗硬编码自测：改 pass_line 后结果变化", "",
              "| 用例 | pass_line | 各科及格率 |", "|---|---|---|"]
    for h in hardcode:
        lines.append("| %s | %g | %s |" % (h["case"], h["pass_line"],
                                           "，".join("%s %.2f%%" % (k, (v or 0) * 100)
                                                    for k, v in h["rates"].items())))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "用例表.md"),
              "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print("cases: %d, passed: %d" % (len(results), out["summary"]["passed"]))
    for r in results:
        if not r["passed"]:
            print("FAIL", r["case"], r["detail"], r["stderr"])
    return 0 if out["summary"]["passed"] == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())