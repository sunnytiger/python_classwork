# -*- coding: utf-8 -*-
"""数据模型与权限：Record / Actor / ScoreStore。"""

from dataclasses import dataclass, field

from .constants import ROLE_ADMIN, ROLE_STUDENT
from .errors import PermissionDenied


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
