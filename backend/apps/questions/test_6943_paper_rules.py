"""6.9.43 学科每日自定义出卷规则测试（隔离测试库，不碰正式库）。

覆盖：
  - 规则 CRUD/权限/校验（合计不一致、负数、未知题型/难度、学科不存在、重复冲突）；
  - 版本号递增、版本冲突、审计记录（修改前后快照/操作人/说明）；
  - 只读预览（可用题量、缺口、组合冲突、只读不落库）；
  - 按规则抽题（题型 + 难度二维约束、仅 published+approved、fresh-only 30 天去重）；
  - 题库不足明确提示且不落半份试卷、幂等；
  - 规则修改后历史试卷/答题记录不受影响、不同学科互不影响、停用/生效时间窗。
"""

import random
from datetime import date, datetime, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.questions.models import (
    AnswerRecord,
    DailyPaper,
    DailyPaperRule,
    DailyPaperRuleLog,
    PaperQuestion,
    Question,
    Subject,
)
from apps.questions.paper_service import (
    PaperGenerationError,
    generate_all_subjects,
    get_or_create_daily_paper,
)
from apps.questions.rule_selection import select_questions_by_rule
from apps.questions.rule_service import active_rule_for

User = get_user_model()
PREFIX = "__TEST_6943_"
TARGET = date(2026, 9, 1)


class RuleSelectionUnitTests(TestCase):
    """纯算法边界：组合冲突与二维可行性。"""

    def test_combo_conflict_without_individual_shortage(self):
        candidates = [
            {"id": 1, "question_type": "single", "difficulty": 1},
            {"id": 2, "question_type": "multiple", "difficulty": 1},
            {"id": 3, "question_type": "short_answer", "difficulty": 3},
            {"id": 4, "question_type": "short_answer", "difficulty": 3},
            {"id": 5, "question_type": "short_answer", "difficulty": 3},
        ]
        result = select_questions_by_rule(
            candidates,
            set(),
            {"single": 1, "multiple": 1, "short_answer": 1},
            {"1": 1, "2": 0, "3": 2},
            rng=random.Random(1),
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["max_assignable"], 2)
        self.assertEqual(result["total_missing"], 1)
        self.assertEqual(result["by_type"]["single"]["missing"], 0)
        self.assertEqual(result["by_type"]["multiple"]["missing"], 0)
        self.assertEqual(result["by_difficulty"]["1"]["missing"], 0)
        self.assertEqual(result["by_difficulty"]["3"]["missing"], 0)
        self.assertIn("组合无法同时满足", result["message"])


class PaperRuleTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name=f"{PREFIX}数学")
        self.admin = User.objects.create_user(
            username=f"{PREFIX}admin", password="test-pass-6943", is_staff=True
        )
        self.admin2 = User.objects.create_user(
            username=f"{PREFIX}admin2", password="test-pass-6943", is_staff=True
        )
        self.user = User.objects.create_user(
            username=f"{PREFIX}user", password="test-pass-6943"
        )
        self.rng = lambda: random.Random(6943)
        self._counter = 0

    def client_for(self, user=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user=user)
        return client

    def new_subject(self, suffix):
        return Subject.objects.create(name=f"{PREFIX}学科{suffix}")

    def make_question(self, subject, qtype, difficulty, status="published", review="approved"):
        self._counter += 1
        return Question.objects.create(
            subject=subject,
            content=f"{PREFIX}{subject.pk}-{self._counter}",
            question_type=qtype,
            answer={"A": True},
            explanation=f"{PREFIX}解析",
            difficulty=difficulty,
            status=status,
            review_status=review,
        )

    def seed_cells(self, subject, cells, status="published", review="approved"):
        made = {}
        for (qtype, difficulty), count in cells.items():
            for _ in range(count):
                q = self.make_question(subject, qtype, difficulty, status, review)
                made.setdefault((qtype, str(difficulty)), []).append(q)
        return made

    def seed_full_pool(self, subject):
        """可行池：单5(1:2,2:2,3:1)、多2(2:2)、填3(1:2,2:1)、简4(2:2,3:2)。"""
        return self.seed_cells(
            subject,
            {
                ("single", 1): 2,
                ("single", 2): 2,
                ("single", 3): 1,
                ("multiple", 2): 2,
                ("fill", 1): 2,
                ("fill", 2): 1,
                ("short_answer", 2): 2,
                ("short_answer", 3): 2,
            },
        )

    def payload(self, subject, **overrides):
        data = {
            "subject": subject.pk,
            "name": "测试规则",
            "total_questions": 6,
            "type_counts": {
                "single": 2,
                "multiple": 1,
                "judgment": 0,
                "fill": 1,
                "short_answer": 2,
            },
            "difficulty_counts": {"1": 2, "2": 2, "3": 2},
            "is_enabled": True,
            "note": "",
            "change_note": "",
        }
        data.update(overrides)
        return data

    def create_rule_via_api(self, subject=None, **overrides):
        subject = subject or self.subject
        resp = self.client_for(self.admin).post(
            "/api/paper-rules/", self.payload(subject, **overrides), format="json"
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        return DailyPaperRule.objects.get(pk=resp.data["id"])

    # 1. 管理员创建规则 + 审计记录
    def test_01_create_rule_and_audit_log(self):
        resp = self.client_for(self.admin).post(
            "/api/paper-rules/",
            self.payload(
                self.subject,
                name="数学默认规则",
                note="每周一调整",
                change_note="首次配置",
            ),
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        data = resp.data
        self.assertEqual(data["subject_id"], self.subject.pk)
        self.assertEqual(data["subject_name"], self.subject.name)
        self.assertEqual(data["total_questions"], 6)
        self.assertEqual(
            data["type_counts"],
            {
                "single": 2,
                "multiple": 1,
                "judgment": 0,
                "fill": 1,
                "short_answer": 2,
            },
        )
        self.assertEqual(data["difficulty_counts"], {"1": 2, "2": 2, "3": 2})
        self.assertEqual(data["version"], 1)
        self.assertTrue(data["is_enabled"])
        self.assertEqual(data["created_by_name"], self.admin.username)
        self.assertEqual(data["updated_by_name"], self.admin.username)

        rule = DailyPaperRule.objects.get(pk=data["id"])
        self.assertEqual(rule.version, 1)
        log = DailyPaperRuleLog.objects.get(rule=rule)
        self.assertEqual(log.action, "create")
        self.assertEqual(log.version, 1)
        self.assertEqual(log.operator_id, self.admin.pk)
        self.assertEqual(log.before, {})
        self.assertEqual(log.after["total_questions"], 6)
        self.assertEqual(log.after["type_counts"]["single"], 2)
        self.assertEqual(log.note, "首次配置")
        self.assertEqual(log.subject_name, self.subject.name)

    # 2. 同一学科重复创建规则被阻止（唯一约束 + 冲突响应）
    def test_02_duplicate_rule_conflict(self):
        rule = self.create_rule_via_api()
        resp = self.client_for(self.admin2).post(
            "/api/paper-rules/", self.payload(self.subject), format="json"
        )
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "RULE_EXISTS")
        self.assertIn("subject", resp.data["errors"])
        self.assertEqual(DailyPaperRule.objects.filter(subject=self.subject).count(), 1)
        self.assertEqual(DailyPaperRuleLog.objects.filter(rule=rule).count(), 1)

    # 3. 权限：普通用户/匿名不可访问任何规则管理接口
    def test_03_permissions(self):
        rule = self.create_rule_via_api()
        normal = self.client_for(self.user)
        anon = self.client_for()
        detail = f"/api/paper-rules/{rule.pk}/"
        history = f"/api/paper-rules/{rule.pk}/history/"
        preview_payload = self.payload(self.subject)
        self.assertEqual(normal.get("/api/paper-rules/").status_code, 403)
        self.assertEqual(
            normal.post("/api/paper-rules/", preview_payload, format="json").status_code,
            403,
        )
        self.assertEqual(normal.get(detail).status_code, 403)
        self.assertEqual(
            normal.patch(detail, {"total_questions": 6}, format="json").status_code, 403
        )
        self.assertEqual(normal.get(history).status_code, 403)
        self.assertEqual(
            normal.post(
                "/api/paper-rules/preview/", preview_payload, format="json"
            ).status_code,
            403,
        )
        self.assertEqual(anon.get("/api/paper-rules/").status_code, 401)
        self.assertIn(anon.post(detail, {}, format="json").status_code, (401, 405))
        self.assertEqual(
            anon.post("/api/paper-rules/preview/", preview_payload, format="json").status_code,
            401,
        )
        # 普通用户不能创建另一个学科的规则
        other = self.new_subject("越权")
        resp = normal.post(
            "/api/paper-rules/", self.payload(other), format="json"
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(DailyPaperRule.objects.filter(subject=other).exists())

    # 4. 学科校验：不存在/缺失/非数字
    def test_04_invalid_subject(self):
        admin = self.client_for(self.admin)
        for bad_subject, fragment in (
            (9999999, "不存在"),
            (None, "必填"),
            ("abc", "数字"),
        ):
            payload = self.payload(self.subject)
            payload["subject"] = bad_subject
            resp = admin.post("/api/paper-rules/", payload, format="json")
            self.assertEqual(resp.status_code, 400, (bad_subject, resp.data))
            self.assertIn("subject", resp.data)
            self.assertIn(fragment, str(resp.data["subject"]))
        self.assertFalse(DailyPaperRule.objects.exists())

    # 5. 题型合计/难度合计与总题数不一致
    def test_05_sum_mismatch_type_and_difficulty(self):
        admin = self.client_for(self.admin)
        bad_types = self.payload(
            self.subject,
            type_counts={
                "single": 2,
                "multiple": 1,
                "judgment": 0,
                "fill": 1,
                "short_answer": 1,  # 合计 5 ≠ 6
            },
        )
        resp = admin.post("/api/paper-rules/", bad_types, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("type_counts", resp.data)
        message = str(resp.data["type_counts"])
        self.assertIn("5", message)
        self.assertIn("6", message)
        self.assertIn("不一致", message)

        bad_diff = self.payload(self.subject, difficulty_counts={"1": 2, "2": 2, "3": 1})
        resp2 = admin.post("/api/paper-rules/", bad_diff, format="json")
        self.assertEqual(resp2.status_code, 400, resp2.data)
        self.assertIn("difficulty_counts", resp2.data)
        self.assertIn("5", str(resp2.data["difficulty_counts"]))
        self.assertIn("不一致", str(resp2.data["difficulty_counts"]))
        self.assertFalse(DailyPaperRule.objects.exists())
        self.assertFalse(DailyPaperRuleLog.objects.exists())

    # 6. 数量值非法/未知题型/未知难度 全部 400 且指出字段
    def test_06_invalid_values(self):
        admin = self.client_for(self.admin)
        base = self.payload(self.subject)
        cases = [
            ("total_questions", 0, "total_questions", "正整数"),
            ("total_questions", -3, "total_questions", "正整数"),
            ("total_questions", True, "total_questions", "正整数"),
            ("total_questions", "6", "total_questions", "正整数"),
            ("total_questions", 501, "total_questions", "不能超过"),
        ]
        for field, value, err_key, fragment in cases:
            payload = dict(base)
            payload[field] = value
            resp = admin.post("/api/paper-rules/", payload, format="json")
            self.assertEqual(resp.status_code, 400, (field, value, resp.data))
            self.assertIn(err_key, resp.data)
            self.assertIn(fragment, str(resp.data[err_key]))

        type_cases = [
            ({"single": -1, "multiple": 1, "judgment": 0, "fill": 1, "short_answer": 5}, "负数"),
            ({"single": 2, "multiple": 1, "judgment": 0, "fill": 1, "short_answer": 2, "essay": 0}, "未知题型"),
            ({"single": "2", "multiple": 1, "judgment": 0, "fill": 1, "short_answer": 2}, "非负整数"),
            ({"single": True, "multiple": 1, "judgment": 0, "fill": 1, "short_answer": 3}, "非负整数"),
            ({"single": 2.5, "multiple": 1, "judgment": 0, "fill": 1, "short_answer": 1.5}, "非负整数"),
        ]
        for counts, fragment in type_cases:
            resp = admin.post(
                "/api/paper-rules/",
                self.payload(self.subject, type_counts=counts),
                format="json",
            )
            self.assertEqual(resp.status_code, 400, (counts, resp.data))
            self.assertIn("type_counts", resp.data)
            self.assertIn(fragment, str(resp.data["type_counts"]))

        diff_cases = [
            ({"1": -2, "2": 4, "3": 4}, "负数"),
            ({"1": 2, "2": 2, "3": 2, "4": 0}, "未知难度"),
            ({"1": "2", "2": 2, "3": 2}, "非负整数"),
            ({"1": True, "2": 3, "3": 2}, "非负整数"),
        ]
        for counts, fragment in diff_cases:
            resp = admin.post(
                "/api/paper-rules/",
                self.payload(self.subject, difficulty_counts=counts),
                format="json",
            )
            self.assertEqual(resp.status_code, 400, (counts, resp.data))
            self.assertIn("difficulty_counts", resp.data)
            self.assertIn(fragment, str(resp.data["difficulty_counts"]))

        empty = self.payload(self.subject)
        empty.pop("type_counts")
        resp = admin.post("/api/paper-rules/", empty, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("type_counts", resp.data)
        self.assertFalse(DailyPaperRule.objects.exists())

    # 7. 生效/失效时间校验
    def test_07_effective_time_validation(self):
        admin = self.client_for(self.admin)
        bad = self.payload(
            self.subject,
            effective_from="2026-09-02T00:00:00+08:00",
            effective_until="2026-09-01T00:00:00+08:00",
        )
        resp = admin.post("/api/paper-rules/", bad, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("effective_until", resp.data)
        self.assertIn("晚于", str(resp.data["effective_until"]))

        bad_format = self.payload(self.subject, effective_from="not-a-time")
        resp2 = admin.post("/api/paper-rules/", bad_format, format="json")
        self.assertEqual(resp2.status_code, 400)
        self.assertIn("effective_from", resp2.data)

        good = self.payload(
            self.subject,
            effective_from="2026-09-01T00:00:00+08:00",
            effective_until="2026-09-30T23:59:59+08:00",
        )
        resp3 = admin.post("/api/paper-rules/", good, format="json")
        self.assertEqual(resp3.status_code, 201, resp3.data)
        self.assertTrue(resp3.data["effective_from"].startswith("2026-09-01"))
        self.assertTrue(resp3.data["effective_until"].startswith("2026-09-30"))

    # 8. 修改规则：版本 +1、修改前后快照、修改人/说明正确
    def test_08_update_rule_version_and_audit(self):
        rule = self.create_rule_via_api(change_note="初始版本")
        admin2 = self.client_for(self.admin2)
        resp = admin2.patch(
            f"/api/paper-rules/{rule.pk}/",
            {
                "version": 1,
                "total_questions": 8,
                "type_counts": {
                    "single": 3,
                    "multiple": 1,
                    "judgment": 0,
                    "fill": 1,
                    "short_answer": 3,
                },
                "difficulty_counts": {"1": 2, "2": 4, "3": 2},
                "change_note": "提高题量与中等难度占比",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["updated"])
        self.assertEqual(resp.data["version"], 2)
        self.assertEqual(resp.data["total_questions"], 8)
        self.assertEqual(resp.data["created_by_name"], self.admin.username)
        self.assertEqual(resp.data["updated_by_name"], self.admin2.username)

        rule.refresh_from_db()
        self.assertEqual(rule.version, 2)
        self.assertEqual(rule.updated_by_id, self.admin2.pk)
        logs = list(rule.logs.order_by("created_at", "id"))
        self.assertEqual(len(logs), 2)
        update_log = logs[1]
        self.assertEqual(update_log.action, "update")
        self.assertEqual(update_log.version, 2)
        self.assertEqual(update_log.operator_id, self.admin2.pk)
        self.assertEqual(update_log.before["total_questions"], 6)
        self.assertEqual(update_log.after["total_questions"], 8)
        self.assertEqual(update_log.after["difficulty_counts"], {"1": 2, "2": 4, "3": 2})
        self.assertEqual(update_log.note, "提高题量与中等难度占比")

    # 9. 部分更新（停用/启停）与幂等保存
    def test_09_partial_toggle_and_noop(self):
        rule = self.create_rule_via_api()
        url = f"/api/paper-rules/{rule.pk}/"
        admin = self.client_for(self.admin)
        resp = admin.patch(url, {"is_enabled": False, "version": 1}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["is_enabled"])
        self.assertEqual(resp.data["version"], 2)
        self.assertEqual(rule.logs.count(), 2)
        latest = rule.logs.order_by("-id").first()
        self.assertTrue(latest.before["is_enabled"])
        self.assertFalse(latest.after["is_enabled"])
        self.assertEqual(latest.after["total_questions"], 6)

        noop = admin.patch(url, {"is_enabled": False, "version": 2}, format="json")
        self.assertEqual(noop.status_code, 200, noop.data)
        self.assertFalse(noop.data["updated"])
        self.assertEqual(noop.data["version"], 2)
        self.assertEqual(rule.logs.count(), 2)

        rename = admin.patch(url, {"name": "改名规则", "version": 2}, format="json")
        self.assertEqual(rename.status_code, 200, rename.data)
        self.assertEqual(rename.data["version"], 3)
        self.assertEqual(rename.data["name"], "改名规则")
        self.assertEqual(rule.logs.count(), 3)

    # 10. 版本冲突 409
    def test_10_version_conflict(self):
        rule = self.create_rule_via_api()
        url = f"/api/paper-rules/{rule.pk}/"
        admin = self.client_for(self.admin)
        ok = admin.patch(url, {"version": 1, "note": "v2"}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual(ok.data["version"], 2)
        stale = admin.patch(url, {"version": 1, "note": "过期覆盖"}, format="json")
        self.assertEqual(stale.status_code, 409, stale.data)
        self.assertEqual(stale.data["code"], "RULE_VERSION_CONFLICT")
        self.assertIn("版本冲突", stale.data["detail"])
        rule.refresh_from_db()
        self.assertEqual(rule.version, 2)
        self.assertEqual(rule.note, "v2")
        self.assertEqual(rule.logs.count(), 2)

    # 11. 只读预览：可用题量准确、结构与分布正确、不写任何业务表
    def test_11_preview_availability_and_readonly(self):
        self.seed_full_pool(self.subject)
        admin = self.client_for(self.admin)
        resp = admin.post(
            "/api/paper-rules/preview/",
            self.payload(self.subject, date=TARGET.isoformat()),
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertTrue(data["can_generate"])
        self.assertEqual(data["total_questions"], 6)
        self.assertEqual(data["available_total"], 14)
        self.assertEqual(data["dedup_excluded"], 0)
        self.assertEqual(data["missing_total"], 0)
        self.assertIn("抽取 6 题", data["message"])
        self.assertFalse(data["has_paper"])
        self.assertEqual(data["by_type"]["single"]["target"], 2)
        self.assertEqual(data["by_type"]["single"]["available"], 5)
        self.assertEqual(data["by_type"]["single"]["missing"], 0)
        self.assertEqual(data["by_type"]["multiple"]["available"], 2)
        self.assertEqual(data["by_type"]["judgment"]["target"], 0)
        self.assertEqual(data["by_type"]["short_answer"]["available"], 4)
        self.assertEqual(data["by_difficulty"]["1"]["available"], 4)
        self.assertEqual(data["by_difficulty"]["1"]["target"], 2)
        self.assertEqual(data["by_difficulty"]["2"]["available"], 7)
        self.assertEqual(data["by_difficulty"]["3"]["available"], 3)
        self.assertEqual(data["cells"]["single"]["1"]["available"], 2)
        self.assertEqual(data["cells"]["single"]["2"]["available"], 2)
        # 只读：不创建规则/试卷/题目/答题记录
        self.assertFalse(DailyPaperRule.objects.exists())
        self.assertFalse(DailyPaper.objects.exists())
        self.assertFalse(PaperQuestion.objects.exists())
        self.assertFalse(AnswerRecord.objects.exists())
        self.assertEqual(Question.objects.filter(subject=self.subject).count(), 14)

    # 12. 预览题型不足：明确指出缺少题型与数量
    def test_12_preview_reports_type_shortage(self):
        self.seed_cells(
            self.subject,
            {
                ("single", 1): 1,
                ("multiple", 2): 2,
                ("fill", 1): 2,
                ("fill", 2): 1,
                ("short_answer", 2): 2,
                ("short_answer", 3): 2,
            },
        )
        resp = self.client_for(self.admin).post(
            "/api/paper-rules/preview/",
            self.payload(self.subject, date=TARGET.isoformat()),
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertFalse(data["can_generate"])
        self.assertEqual(data["by_type"]["single"]["missing"], 1)
        self.assertEqual(data["by_type"]["single"]["available"], 1)
        self.assertEqual(data["by_difficulty"]["3"]["missing"], 0)
        self.assertIn("单选题缺 1 题", data["message"])
        self.assertGreaterEqual(data["missing_total"], 1)

    # 13. 预览难度不足：明确指出版缺失难度数量
    def test_13_preview_reports_difficulty_shortage(self):
        self.seed_cells(
            self.subject,
            {
                ("single", 1): 2,
                ("single", 2): 2,
                ("multiple", 2): 2,
                ("fill", 1): 2,
                ("fill", 2): 1,
                ("short_answer", 2): 2,
                ("short_answer", 3): 1,
            },
        )
        resp = self.client_for(self.admin).post(
            "/api/paper-rules/preview/",
            self.payload(self.subject, date=TARGET.isoformat()),
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertFalse(data["can_generate"])
        for qtype in ("single", "multiple", "judgment", "fill", "short_answer"):
            self.assertEqual(data["by_type"][qtype]["missing"], 0, qtype)
        self.assertEqual(data["by_difficulty"]["3"]["available"], 1)
        self.assertEqual(data["by_difficulty"]["3"]["missing"], 1)
        self.assertIn("困难难度缺 1 题", data["message"])

    # 14. 预览：独立看都不缺但二维组合冲突时必须报组合不足
    def test_14_preview_combination_conflict(self):
        self.seed_cells(
            self.subject,
            {
                ("single", 1): 1,
                ("multiple", 1): 1,
                ("short_answer", 3): 3,
            },
        )
        payload = {
            "subject": self.subject.pk,
            "name": "组合规则",
            "total_questions": 3,
            "type_counts": {
                "single": 1,
                "multiple": 1,
                "judgment": 0,
                "fill": 0,
                "short_answer": 1,
            },
            "difficulty_counts": {"1": 1, "2": 0, "3": 2},
            "date": TARGET.isoformat(),
        }
        resp = self.client_for(self.admin).post(
            "/api/paper-rules/preview/", payload, format="json"
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertFalse(data["can_generate"])
        self.assertEqual(data["by_type"]["single"]["missing"], 0)
        self.assertEqual(data["by_type"]["short_answer"]["missing"], 0)
        self.assertEqual(data["by_difficulty"]["1"]["missing"], 0)
        self.assertEqual(data["by_difficulty"]["3"]["missing"], 0)
        self.assertEqual(data["max_assignable"], 2)
        self.assertEqual(data["missing_total"], 1)
        self.assertIn("组合无法同时满足", data["message"])

    # 15. 近 30 天去重：fresh-only，不复用旧题，明确提示排除数量且不落卷
    def test_15_dedup_excluded_and_no_reuse(self):
        made = self.seed_full_pool(self.subject)
        used = [made[("single", "3")][0], *made[("short_answer", "3")]]
        yesterday = DailyPaper.objects.create(
            paper_date=TARGET - timedelta(days=1),
            subject=self.subject,
            question_count=len(used),
        )
        for index, question in enumerate(used):
            PaperQuestion.objects.create(
                paper=yesterday,
                question=question,
                order=index,
                difficulty=question.difficulty,
                snapshot={},
            )
        preview = self.client_for(self.admin).post(
            "/api/paper-rules/preview/",
            self.payload(self.subject, date=TARGET.isoformat()),
            format="json",
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        data = preview.data
        self.assertFalse(data["can_generate"])
        self.assertEqual(data["dedup_excluded"], 3)
        self.assertEqual(data["by_difficulty"]["3"]["available"], 0)
        self.assertEqual(data["by_difficulty"]["3"]["missing"], 2)
        self.assertEqual(data["by_difficulty"]["3"]["used_excluded"], 3)
        self.assertIn("困难难度缺 2 题", data["message"])
        self.assertIn("近 30 天已使用题目已排除 3 道", data["message"])

        self.create_rule_via_api()
        with self.assertRaises(PaperGenerationError) as ctx:
            get_or_create_daily_paper(target_date=TARGET, subject=self.subject, rng=self.rng())
        self.assertIn("困难难度缺 2 题", ctx.exception.message)
        self.assertEqual(ctx.exception.report["profile"], "custom_rule")
        self.assertEqual(DailyPaper.objects.filter(subject=self.subject).count(), 1)
        self.assertEqual(PaperQuestion.objects.count(), 3)

    # 16. 按规则生成：题型/难度分布精确命中，报告含规则快照
    def test_16_generation_matches_rule_distribution(self):
        made = self.seed_full_pool(self.subject)
        rule = self.create_rule_via_api()
        paper, created = get_or_create_daily_paper(
            target_date=TARGET, subject=self.subject, rng=self.rng()
        )
        self.assertTrue(created)
        self.assertEqual(paper.question_count, 6)
        items = list(paper.items.select_related("question").order_by("order"))
        self.assertEqual(len(items), 6)
        self.assertEqual([item.order for item in items], list(range(6)))
        type_counts = {}
        diff_counts = {1: 0, 2: 0, 3: 0}
        for item in items:
            q = item.question
            type_counts[q.question_type] = type_counts.get(q.question_type, 0) + 1
            diff_counts[q.difficulty] += 1
            self.assertEqual(q.subject_id, self.subject.pk)
            self.assertEqual(q.status, "published")
            self.assertEqual(q.review_status, "approved")
            self.assertEqual(item.difficulty, q.difficulty)
            self.assertEqual(item.snapshot["question_id"], q.pk)
        self.assertEqual(
            type_counts,
            {"single": 2, "multiple": 1, "fill": 1, "short_answer": 2},
        )
        self.assertEqual(diff_counts, {1: 2, 2: 2, 3: 2})

        report = paper.selection_report
        self.assertEqual(report["profile"], "custom_rule")
        self.assertEqual(report["rule_id"], rule.pk)
        self.assertEqual(report["rule_version"], 1)
        self.assertEqual(report["rule_snapshot"]["total_questions"], 6)
        self.assertEqual(report["rule_snapshot"]["type_counts"]["single"], 2)
        self.assertEqual(report["total_required"], 6)
        self.assertEqual(report["total_selected"], 6)
        self.assertEqual(report["total_missing"], 0)
        self.assertEqual(report["total_reused"], 0)
        self.assertEqual(report["dedup_excluded"], 0)
        for qtype in ("single", "multiple", "judgment", "fill", "short_answer"):
            self.assertEqual(
                report["by_type"][qtype]["selected"],
                report["rule_snapshot"]["type_counts"][qtype],
                qtype,
            )
        for diff_key in ("1", "2", "3"):
            self.assertEqual(report["by_difficulty"][diff_key]["selected"], 2)
        self.assertEqual(
            paper.answer_unlock_at,
            paper.generated_at + timedelta(minutes=30),
        )
        # 同一规则再次生成：幂等
        again, created_again = get_or_create_daily_paper(
            target_date=TARGET, subject=self.subject, rng=self.rng()
        )
        self.assertFalse(created_again)
        self.assertEqual(again.pk, paper.pk)
        self.assertEqual(DailyPaper.objects.filter(subject=self.subject).count(), 1)

    def test_16b_item_snapshot_contains_full_answer_for_grading(self):
        self.seed_full_pool(self.subject)
        self.create_rule_via_api()
        paper, _ = get_or_create_daily_paper(
            target_date=TARGET, subject=self.subject, rng=self.rng()
        )
        first = paper.items.select_related("question").first()
        self.assertEqual(first.snapshot["answer"], first.question.answer)
        self.assertIn("explanation", first.snapshot)
        self.assertIn("options", first.snapshot)

    # 17. 生成不足：409 + 具体缺口 + 不落半份卷
    def test_17_generate_insufficient_no_partial_paper(self):
        self.seed_cells(
            self.subject,
            {
                ("single", 1): 1,
                ("multiple", 2): 2,
                ("fill", 1): 2,
                ("fill", 2): 1,
                ("short_answer", 2): 2,
                ("short_answer", 3): 2,
            },
        )
        self.create_rule_via_api()
        admin = self.client_for(self.admin)
        resp = admin.post(
            "/api/papers/generate/",
            {"date": TARGET.isoformat(), "subject": self.subject.pk},
        )
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "INSUFFICIENT_QUESTIONS")
        self.assertIn("单选题缺 1 题", resp.data["detail"])
        self.assertEqual(resp.data["report"]["rule_version"], 1)
        self.assertEqual(resp.data["report"]["by_type"]["single"]["missing"], 1)
        self.assertFalse(DailyPaper.objects.filter(subject=self.subject).exists())
        self.assertFalse(PaperQuestion.objects.exists())

    # 18. 候选集只允许 published + approved，不降级审核要求
    def test_18_candidates_require_published_and_approved(self):
        self.seed_cells(
            self.subject,
            {
                ("single", 1): 1,
                ("multiple", 2): 2,
                ("fill", 1): 2,
                ("fill", 2): 1,
                ("short_answer", 2): 2,
                ("short_answer", 3): 2,
            },
        )
        bad_review = self.make_question(
            self.subject, "single", 1, status="published", review="needs_review"
        )
        bad_status = self.make_question(
            self.subject, "single", 1, status="draft", review="approved"
        )
        bad_rejected = self.make_question(
            self.subject, "single", 1, status="published", review="rejected"
        )
        self.create_rule_via_api()
        preview = self.client_for(self.admin).post(
            "/api/paper-rules/preview/",
            self.payload(self.subject, date=TARGET.isoformat()),
            format="json",
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertFalse(preview.data["can_generate"])
        self.assertEqual(preview.data["by_type"]["single"]["available"], 1)
        self.assertEqual(preview.data["by_type"]["single"]["missing"], 1)
        # 候选集只统计 published + approved：基础池 10 题，3 道不合格题全部被排除
        self.assertEqual(preview.data["available_total"], 10)
        with self.assertRaises(PaperGenerationError):
            get_or_create_daily_paper(target_date=TARGET, subject=self.subject, rng=self.rng())
        self.assertFalse(DailyPaper.objects.exists())

        # 审核通过后才可进入候选；不合格题目仍不会被抽中
        bad_review.review_status = "approved"
        bad_review.save()
        paper, created = get_or_create_daily_paper(
            target_date=TARGET, subject=self.subject, rng=self.rng()
        )
        self.assertTrue(created)
        selected_ids = set(paper.items.values_list("question_id", flat=True))
        self.assertNotIn(bad_status.pk, selected_ids)
        self.assertNotIn(bad_rejected.pk, selected_ids)
        for qid in selected_ids:
            q = Question.objects.get(pk=qid)
            self.assertEqual(q.status, "published")
            self.assertEqual(q.review_status, "approved")

    # 19. 历史试卷保护：规则修改后旧卷内容/快照/解锁时间/答题记录不变，新规则只影响后续
    def test_19_history_paper_protected_after_rule_change(self):
        self.seed_full_pool(self.subject)
        rule = self.create_rule_via_api()
        day1 = TARGET
        paper1, created = get_or_create_daily_paper(
            target_date=day1, subject=self.subject, rng=self.rng()
        )
        self.assertTrue(created)
        original_items = [
            (item.pk, item.order, item.question_id, item.difficulty, dict(item.snapshot))
            for item in paper1.items.order_by("order")
        ]
        original_count = paper1.question_count
        original_unlock = paper1.answer_unlock_at
        original_report = dict(paper1.selection_report)
        first_question = paper1.items.order_by("order").first().question
        answer = AnswerRecord.objects.create(
            paper=paper1,
            question=first_question,
            user=self.user,
            answer={"A": True},
            is_correct=True,
        )

        # 为次日补充足够未使用题目，保证新规则可行
        self.seed_cells(
            self.subject,
            {
                ("single", 1): 3,
                ("single", 2): 3,
                ("single", 3): 2,
                ("multiple", 1): 2,
                ("multiple", 2): 3,
                ("multiple", 3): 2,
                ("fill", 1): 2,
                ("fill", 2): 2,
                ("fill", 3): 2,
                ("short_answer", 1): 2,
                ("short_answer", 2): 2,
                ("short_answer", 3): 2,
            },
        )
        # 更新规则：总题数 4，题型 single2/multiple1/fill1，难度 1/2/1
        resp = self.client_for(self.admin).patch(
            f"/api/paper-rules/{rule.pk}/",
            {
                "version": 1,
                "total_questions": 4,
                "type_counts": {
                    "single": 2,
                    "multiple": 1,
                    "judgment": 0,
                    "fill": 1,
                    "short_answer": 0,
                },
                "difficulty_counts": {"1": 1, "2": 2, "3": 1},
                "change_note": "次日改用新版规则",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["version"], 2)

        # 旧卷完全不变
        paper1.refresh_from_db()
        self.assertEqual(paper1.question_count, original_count)
        self.assertEqual(paper1.answer_unlock_at, original_unlock)
        self.assertEqual(paper1.selection_report, original_report)
        self.assertEqual(paper1.selection_report["rule_version"], 1)
        self.assertEqual(paper1.selection_report["rule_snapshot"]["total_questions"], 6)
        now_items = [
            (item.pk, item.order, item.question_id, item.difficulty, dict(item.snapshot))
            for item in paper1.items.order_by("order")
        ]
        self.assertEqual(now_items, original_items)
        answer.refresh_from_db()
        self.assertTrue(answer.is_correct)
        self.assertEqual(answer.answer, {"A": True})

        # 次日生成使用新规则，且不影响旧卷
        paper2, created2 = get_or_create_daily_paper(
            target_date=day1 + timedelta(days=1),
            subject=self.subject,
            rng=self.rng(),
        )
        self.assertTrue(created2)
        self.assertEqual(paper2.question_count, 4)
        self.assertEqual(paper2.selection_report["rule_version"], 2)
        self.assertEqual(paper2.selection_report["rule_snapshot"]["total_questions"], 4)
        types = {"single": 0, "multiple": 0, "fill": 0}
        diffs = {1: 0, 2: 0, 3: 0}
        for item in paper2.items.select_related("question"):
            types[item.question.question_type] += 1
            diffs[item.question.difficulty] += 1
        self.assertEqual(types, {"single": 2, "multiple": 1, "fill": 1})
        self.assertEqual(diffs, {1: 1, 2: 2, 3: 1})
        paper1.refresh_from_db()
        self.assertEqual(paper1.question_count, original_count)

    # 20. 不同学科规则互不影响；停用规则后回退默认（门槛 20）
    def test_20_subject_isolation_and_disabled_fallback(self):
        self.seed_full_pool(self.subject)
        rule = self.create_rule_via_api()
        other = self.new_subject("C语言")
        self.seed_cells(
            other,
            {("single", 1): 6, ("single", 2): 10, ("single", 3): 4},
        )
        results = generate_all_subjects(TARGET, rng=self.rng())
        by_subject = {item["subject_id"]: item for item in results}
        self.assertEqual(by_subject[self.subject.pk]["status"], "created")
        self.assertEqual(by_subject[self.subject.pk]["question_count"], 6)
        self.assertEqual(by_subject[other.pk]["status"], "created")
        self.assertEqual(by_subject[other.pk]["question_count"], 20)
        paper_a = DailyPaper.objects.get(subject=self.subject, paper_date=TARGET)
        paper_b = DailyPaper.objects.get(subject=other, paper_date=TARGET)
        self.assertEqual(paper_a.selection_report["profile"], "custom_rule")
        self.assertNotIn("profile", paper_b.selection_report)
        self.assertEqual(paper_b.question_count, 20)

        # 停用 A 学科规则 → 次日 A 走默认 20 题门槛（题库仅 14，不足跳过）；B 学科照常
        disable = self.client_for(self.admin).patch(
            f"/api/paper-rules/{rule.pk}/",
            {"is_enabled": False, "version": 1},
            format="json",
        )
        self.assertEqual(disable.status_code, 200, disable.data)
        self.assertIsNone(active_rule_for(self.subject, TARGET + timedelta(days=1)))
        next_results = generate_all_subjects(TARGET + timedelta(days=1), rng=self.rng())
        next_by = {item["subject_id"]: item for item in next_results}
        self.assertEqual(next_by[self.subject.pk]["status"], "skipped")
        self.assertIn("20", next_by[self.subject.pk]["reason"])
        self.assertEqual(next_by[other.pk]["status"], "created")
        self.assertEqual(next_by[other.pk]["question_count"], 20)

    # 21. 生效时间窗：未到生效日走默认规则；到生效日才启用自定义规则
    def test_21_effective_window(self):
        self.seed_full_pool(self.subject)
        tz = timezone.get_current_timezone()
        start = timezone.make_aware(datetime(2026, 9, 2, 0, 0), tz)
        self.create_rule_via_api(effective_from=start.isoformat())
        self.assertIsNone(active_rule_for(self.subject, TARGET))
        with self.assertRaises(PaperGenerationError) as ctx:
            get_or_create_daily_paper(target_date=TARGET, subject=self.subject, rng=self.rng())
        self.assertIn("20 题", ctx.exception.message)
        self.assertFalse(DailyPaper.objects.filter(paper_date=TARGET).exists())

        paper, created = get_or_create_daily_paper(
            target_date=TARGET + timedelta(days=1),
            subject=self.subject,
            rng=self.rng(),
        )
        self.assertTrue(created)
        self.assertEqual(paper.question_count, 6)
        self.assertEqual(paper.selection_report["rule_version"], 1)

    # 22. 生成状态接口反映规则口径（by_type/rule/missing_total）
    def test_22_status_endpoint_includes_rule(self):
        self.seed_full_pool(self.subject)
        rule = self.create_rule_via_api()
        resp = APIClient().get(f"/api/papers/status/?date={TARGET.isoformat()}")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("subjects", resp.data)
        entry = next(
            item for item in resp.data["subjects"] if item["subject_id"] == self.subject.pk
        )
        self.assertTrue(entry["can_generate"])
        self.assertEqual(entry["rule"]["id"], rule.pk)
        self.assertEqual(entry["rule"]["version"], 1)
        self.assertEqual(entry["rule"]["total_questions"], 6)
        self.assertEqual(entry["by_type"]["single"]["target"], 2)
        self.assertEqual(entry["missing_total"], 0)
        self.assertEqual(entry["reason"], "")

        # 制造困难题不足后，状态接口明确标不可生成并给出原因
        for q in Question.objects.filter(subject=self.subject, difficulty=3):
            q.status = "disabled"
            q.save(update_fields=["status", "updated_at"])
        resp2 = APIClient().get(f"/api/papers/status/?date={TARGET.isoformat()}")
        entry2 = next(
            item for item in resp2.data["subjects"] if item["subject_id"] == self.subject.pk
        )
        self.assertFalse(entry2["can_generate"])
        self.assertIn("困难难度缺", entry2["reason"])
        self.assertEqual(entry2["missing_total"], 2)
        self.assertFalse(DailyPaper.objects.exists())

    # 23. 重复生成幂等（API）
    def test_23_generate_api_idempotent(self):
        self.seed_full_pool(self.subject)
        self.create_rule_via_api()
        admin = self.client_for(self.admin)
        first = admin.post(
            "/api/papers/generate/",
            {"date": TARGET.isoformat(), "subject": self.subject.pk},
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertTrue(first.data["created"])
        self.assertEqual(first.data["paper"]["question_count"], 6)
        second = admin.post(
            "/api/papers/generate/",
            {"date": TARGET.isoformat(), "subject": self.subject.pk},
        )
        self.assertEqual(second.status_code, 200, second.data)
        self.assertFalse(second.data["created"])
        self.assertEqual(second.data["paper"]["id"], first.data["paper"]["id"])
        self.assertEqual(DailyPaper.objects.filter(subject=self.subject).count(), 1)

    # 24. 规则列表/历史/404 与预览错误输入
    def test_24_list_history_404_and_preview_errors(self):
        rule_a = self.create_rule_via_api()
        subject_b = self.new_subject("英语")
        rule_b = self.create_rule_via_api(subject_b, total_questions=4, type_counts={"single": 2, "multiple": 1, "judgment": 0, "fill": 1, "short_answer": 0}, difficulty_counts={"1": 2, "2": 2, "3": 0})
        admin = self.client_for(self.admin)
        listing = admin.get("/api/paper-rules/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data), 2)
        filtered = admin.get(f"/api/paper-rules/?subject={subject_b.pk}")
        self.assertEqual(len(filtered.data), 1)
        self.assertEqual(filtered.data[0]["id"], rule_b.pk)
        admin.patch(
            f"/api/paper-rules/{rule_a.pk}/",
            {"version": 1, "note": "更新1"},
            format="json",
        )
        history = admin.get(f"/api/paper-rules/{rule_a.pk}/history/")
        self.assertEqual(history.status_code, 200)
        self.assertEqual([item["version"] for item in history.data], [2, 1])
        self.assertEqual(history.data[0]["action"], "update")
        self.assertEqual(history.data[0]["operator_name"], self.admin.username)
        self.assertEqual(history.data[0]["before"]["version"], 1)
        self.assertEqual(history.data[0]["after"]["version"], 2)
        self.assertEqual(history.data[1]["action"], "create")

        for url in (
            "/api/paper-rules/9999999/",
            "/api/paper-rules/9999999/history/",
        ):
            self.assertEqual(admin.get(url).status_code, 404)
        self.assertEqual(
            admin.patch(
                "/api/paper-rules/9999999/", {"note": "x"}, format="json"
            ).status_code,
            404,
        )
        bad_preview = admin.post(
            "/api/paper-rules/preview/",
            self.payload(
                self.subject,
                type_counts={
                    "single": 2,
                    "multiple": 1,
                    "judgment": 0,
                    "fill": 1,
                    "short_answer": 1,
                },
            ),
            format="json",
        )
        self.assertEqual(bad_preview.status_code, 400)
        self.assertIn("type_counts", bad_preview.data)
        bad_date = admin.post(
            "/api/paper-rules/preview/",
            self.payload(self.subject, date="2026/09/01"),
            format="json",
        )
        self.assertEqual(bad_date.status_code, 400)
        self.assertIn("date", bad_date.data)
        bad_subject_payload = self.payload(self.subject)
        bad_subject_payload["subject"] = 999999
        bad_subject = admin.post(
            "/api/paper-rules/preview/", bad_subject_payload, format="json"
        )
        self.assertEqual(bad_subject.status_code, 400)
        self.assertIn("subject", bad_subject.data)

    # 25. 有规则的学科禁止删除（资源占用保护）
    def test_25_subject_with_rule_cannot_be_deleted(self):
        subject = self.new_subject("待删学科")
        self.create_rule_via_api(subject)
        resp = self.client_for(self.admin).delete(f"/api/subjects/{subject.pk}/")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "RESOURCE_IN_USE")
        self.assertIn("出卷规则", resp.data["detail"])
        self.assertTrue(Subject.objects.filter(pk=subject.pk).exists())
