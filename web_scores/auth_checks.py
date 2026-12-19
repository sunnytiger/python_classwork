# -*- coding: utf-8 -*-
"""权限断言与 CRUD 自检：把权限规则与增删改查能力写成可复算的检查项。"""

from .constants import ROLE_ADMIN, ROLE_STUDENT
from .errors import PermissionDenied
from .records import Actor, Record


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
        other_uid = next((r.uid for r in store.records if r.sid != student_sid), "NO_OTHER")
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
