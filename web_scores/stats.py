# -*- coding: utf-8 -*-
"""统计与排名：各科及格率/均分/覆盖率、总分排名与并列组。"""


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
