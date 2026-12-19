# -*- coding: utf-8 -*-
"""全局常量：字段名、角色、科目识别阈值与分数范围。"""

ID_FIELD, NAME_FIELD, GENDER_FIELD = "学号", "姓名", "性别"
ROLE_ADMIN, ROLE_STUDENT = "admin", "student"

SUBJECT_ACCEPT_RATIO = 0.2   # 非空值中可解析为分数的比例达到该值就视为科目列（容忍大量缺考/脏值）
SCORE_MIN, SCORE_MAX = 0.0, 100.0
