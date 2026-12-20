"""6.9.53 学习统计（GET /api/stats/overview/）测试。

覆盖：
  - 匿名 401；用户隔离（他人记录不进入统计）；
  - 空数据基线：准确率 None、趋势含无作答日期、薄弱知识点为空、重练进度全 0；
  - 总览与区间汇总（累计/今日/活跃天数/连续学习天数）；
  - 趋势按北京时间自然日归桶（含跨零点 UTC 时间）；
  - 薄弱知识点：按正确率升序、未掌握错题数、已掌握不计入未掌握、无错题不出现、未分类归组；
  - 错题重练进度：掌握率、差 1 次即掌握、近 7 天新掌握、重练卷作答统计；
  - 参数校验（days / weak_limit 越界或非法 400）。
"""

from datetime import datetime, timedelta, timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    AnswerRecord,
    DailyPaper,
    Question,
    Subject,
    WrongQuestion,
    build_question_snapshot,
)

User = get_user_model()


class LearningStatsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="stats_user", password="pw12345")
        self.other = User.objects.create_user(username="stats_other", password="pw12345")
        self.subject = Subject.objects.create(name="数学")
        self.kp_a = self.subject.knowledge_points.create(name="极限与连续")
        self.kp_b = self.subject.knowledge_points.create(name="定积分及其应用")
        self.client = APIClient()

    # ---------- 构造辅助 ----------

    def _question(self, kp=None, content="题干"):
        question = Question.objects.create(
            subject=self.subject,
            content=content,
            question_type="fill",
            answer={"text": "1"},
            explanation="解析",
            status="published",
            review_status="approved",
        )
        if kp is not None:
            question.knowledge_points.add(kp)
        return question

    def _paper(self, user=None, source=DailyPaper.SOURCE_DAILY, day_offset=0, subject=True):
        paper_date = timezone.localdate() + timedelta(days=day_offset)
        if source == DailyPaper.SOURCE_DAILY:
            # 日常卷同一学科同一天唯一：同一天的作答复用同一份卷
            paper, _ = DailyPaper.objects.get_or_create(
                paper_date=paper_date,
                subject=self.subject if subject else None,
                source=DailyPaper.SOURCE_DAILY,
            )
            return paper
        return DailyPaper.objects.create(
            paper_date=paper_date,
            subject=self.subject if (subject and source == DailyPaper.SOURCE_DAILY) else None,
            source=source,
            owner=user if source != DailyPaper.SOURCE_DAILY else None,
        )

    def _record(self, user, question, paper, is_correct, when):
        """创建作答记录并把 submitted_at 改写为指定时间（auto_now_add 无法直接赋值）。"""
        record = AnswerRecord.objects.create(
            user=user,
            question=question,
            paper=paper,
            answer={"text": "x"},
            is_correct=is_correct,
        )
        AnswerRecord.objects.filter(pk=record.pk).update(submitted_at=when)
        return record

    def _beijing(self, days_ago, hour=10, minute=0):
        """构造「北京时间 N 天前 hour:minute」对应的 aware datetime。"""
        tz = timezone.get_current_timezone()
        local_today = timezone.localtime(timezone.now()).date()
        day = local_today - timedelta(days=days_ago)
        return timezone.make_aware(
            datetime(day.year, day.month, day.day, hour, minute), tz
        )

    def _wrong(self, user, question, *, mastered=False, streak=0, wrong_at=None, wrong_count=1):
        entry = WrongQuestion.objects.create(
            user=user,
            question=question,
            wrong_count=wrong_count,
            last_wrong_at=wrong_at or timezone.now(),
            correct_streak=streak,
            mastered_at=timezone.now() if mastered else None,
            snapshot=build_question_snapshot(question),
            last_wrong_answer={"text": "错"},
        )
        return entry

    def _get(self, user=None, **params):
        self.client.force_authenticate(user or self.user)
        return self.client.get("/api/stats/overview/", params)

    # ---------- 权限 ----------

    def test_anonymous_401(self):
        resp = self.client.get("/api/stats/overview/")
        self.assertEqual(resp.status_code, 401)

    # ---------- 空数据 ----------

    def test_empty_user_baseline(self):
        resp = self._get()
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["code"], "LEARNING_STATS_OK")
        overview = data["overview"]
        self.assertEqual(overview["total_answered"], 0)
        self.assertIsNone(overview["accuracy"])
        self.assertEqual(overview["streak_days"], 0)
        self.assertEqual(overview["active_days"], 0)
        # 趋势包含完整日期轴，无作答日 accuracy=None
        self.assertEqual(len(data["trend"]), 14)
        self.assertTrue(all(item["answered"] == 0 for item in data["trend"]))
        self.assertTrue(all(item["accuracy"] is None for item in data["trend"]))
        self.assertEqual(data["trend"][-1]["date"], timezone.localdate().isoformat())
        self.assertEqual(data["range"]["days"], 14)
        self.assertIsNone(data["range"]["accuracy"])
        self.assertEqual(data["weak_points"], [])
        review = data["review_progress"]
        self.assertEqual(
            (review["total"], review["unmastered"], review["mastered"]), (0, 0, 0)
        )
        self.assertIsNone(review["mastery_rate"])
        self.assertEqual(review["retest_paper_count"], 0)
        self.assertIsNone(review["retest_accuracy"])

    # ---------- 总览 / 趋势 ----------

    def test_overview_trend_and_streak(self):
        q = self._question(self.kp_a)
        # 今天 2 题（1 对 1 错），昨天 1 题（对），前天 1 题（错）→ 连续 3 天
        for idx, (days_ago, ok) in enumerate([(0, True), (0, False), (1, True), (2, False)]):
            paper = self._paper(day_offset=-days_ago)
            question = q if idx == 0 else self._question(self.kp_a, content="题干%d" % idx)
            self._record(self.user, question, paper, ok, self._beijing(days_ago, hour=9 + idx))
        data = self._get().json()
        overview = data["overview"]
        self.assertEqual(overview["total_answered"], 4)
        self.assertEqual(overview["correct_count"], 2)
        self.assertEqual(overview["accuracy"], 50.0)
        self.assertEqual(overview["today_answered"], 2)
        self.assertEqual(overview["active_days"], 3)
        self.assertEqual(overview["streak_days"], 3)
        by_date = {item["date"]: item for item in data["trend"]}
        today = timezone.localdate()
        self.assertEqual(by_date[today.isoformat()]["answered"], 2)
        self.assertEqual(by_date[today.isoformat()]["accuracy"], 50.0)
        self.assertEqual(
            by_date[(today - timedelta(days=1)).isoformat()]["accuracy"], 100.0
        )
        self.assertEqual(
            by_date[(today - timedelta(days=2)).isoformat()]["accuracy"], 0.0
        )
        self.assertEqual(
            by_date[(today - timedelta(days=3)).isoformat()]["answered"], 0
        )
        self.assertEqual(data["range"]["answered"], 4)
        self.assertEqual(data["range"]["accuracy"], 50.0)

    def test_streak_continues_from_yesterday_when_today_empty(self):
        q = self._question(self.kp_a)
        # 昨天 + 前天有作答，今天还没答 → 连续 2 天
        self._record(self.user, q, self._paper(day_offset=-1), True, self._beijing(1))
        q2 = self._question(self.kp_a, content="题干2")
        self._record(self.user, q2, self._paper(day_offset=-2), True, self._beijing(2))
        data = self._get().json()
        self.assertEqual(data["overview"]["today_answered"], 0)
        self.assertEqual(data["overview"]["streak_days"], 2)

    def test_streak_breaks_after_gap(self):
        q = self._question(self.kp_a)
        self._record(self.user, q, self._paper(day_offset=-2), True, self._beijing(2))
        data = self._get().json()
        self.assertEqual(data["overview"]["streak_days"], 0)

    def test_trend_uses_beijing_calendar_day(self):
        q = self._question(self.kp_a)
        paper = self._paper(day_offset=-1)
        # UTC 16:30 前一天 = 北京时间次日 00:30
        local_today = timezone.localtime(timezone.now()).date()
        utc_day = local_today - timedelta(days=1)
        when = datetime(
            utc_day.year, utc_day.month, utc_day.day, 16, 30, tzinfo=dt_timezone.utc
        )
        self._record(self.user, q, paper, True, when)
        data = self._get().json()
        by_date = {item["date"]: item for item in data["trend"]}
        # 归入北京时间「今天」而不是 UTC 的昨天
        self.assertEqual(by_date[local_today.isoformat()]["answered"], 1)
        self.assertEqual(by_date[(local_today - timedelta(days=1)).isoformat()]["answered"], 0)

    def test_days_param_controls_trend_window(self):
        q = self._question(self.kp_a)
        self._record(self.user, q, self._paper(day_offset=-9), True, self._beijing(9))
        data = self._get(days=7).json()
        self.assertEqual(len(data["trend"]), 7)
        self.assertEqual(data["range"]["answered"], 0)
        data30 = self._get(days=30).json()
        self.assertEqual(len(data30["trend"]), 30)
        self.assertEqual(data30["range"]["answered"], 1)

    # ---------- 薄弱知识点 ----------

    def test_weak_points_ranked_by_accuracy(self):
        qa1 = self._question(self.kp_a, content="A1")
        qa2 = self._question(self.kp_a, content="A2")
        qa3 = self._question(self.kp_a, content="A3")
        qb1 = self._question(self.kp_b, content="B1")
        qb2 = self._question(self.kp_b, content="B2")
        # kp_a: 1/3 正确 (33.3%)；kp_b: 1/2 正确 (50%)
        self._record(self.user, qa1, self._paper(day_offset=-1), True, self._beijing(1, 9))
        self._record(self.user, qa2, self._paper(day_offset=-1), False, self._beijing(1, 10))
        self._record(self.user, qa3, self._paper(day_offset=-2), False, self._beijing(2, 9))
        self._record(self.user, qb1, self._paper(day_offset=-1), True, self._beijing(1, 11))
        self._record(self.user, qb2, self._paper(day_offset=-2), False, self._beijing(2, 10))
        # kp_a 有 1 道未掌握错题；kp_b 错题已掌握（不计未掌握）
        wrong_a = self._wrong(self.user, qa2, wrong_at=self._beijing(1, 10))
        self._wrong(self.user, qb2, mastered=True, streak=2, wrong_at=self._beijing(2, 10))
        data = self._get().json()
        weak = data["weak_points"]
        self.assertEqual([w["knowledge_point_id"] for w in weak], [self.kp_a.pk, self.kp_b.pk])
        first, second = weak
        self.assertEqual(first["knowledge_point_name"], "极限与连续")
        self.assertEqual(first["subject_name"], "数学")
        self.assertEqual((first["answered"], first["correct"], first["wrong"]), (3, 1, 2))
        self.assertEqual(first["accuracy"], 33.3)
        self.assertEqual((first["unmastered"], first["mastered"]), (1, 0))
        self.assertIsNotNone(first["last_wrong_at"])
        # 时间序列化为 ISO 字符串，按时间戳比对（避免 +00:00 / Z 表示差异）
        parsed = datetime.fromisoformat(first["last_wrong_at"].replace("Z", "+00:00"))
        self.assertEqual(parsed.timestamp(), wrong_a.last_wrong_at.timestamp())
        self.assertEqual((second["answered"], second["correct"], second["wrong"]), (2, 1, 1))
        self.assertEqual(second["accuracy"], 50.0)
        self.assertEqual((second["unmastered"], second["mastered"]), (0, 1))

    def test_weak_points_exclude_perfect_and_respect_limit(self):
        qa = self._question(self.kp_a)
        qb = self._question(self.kp_b)
        self._record(self.user, qa, self._paper(day_offset=-1), True, self._beijing(1, 9))
        self._record(self.user, qb, self._paper(day_offset=-1), False, self._beijing(1, 10))
        data = self._get().json()
        weak = data["weak_points"]
        self.assertEqual([w["knowledge_point_id"] for w in weak], [self.kp_b.pk])
        # weak_limit 校验
        data2 = self._get(weak_limit=1).json()
        self.assertEqual(len(data2["weak_points"]), 1)

    def test_unclassified_question_grouped_as_null(self):
        q = self._question(None, content="无知识点")
        self._record(self.user, q, self._paper(day_offset=-1), False, self._beijing(1, 9))
        weak = self._get().json()["weak_points"]
        self.assertEqual(len(weak), 1)
        self.assertIsNone(weak[0]["knowledge_point_id"])
        self.assertEqual(weak[0]["knowledge_point_name"], "未分类知识点")
        self.assertEqual(weak[0]["wrong"], 1)

    def test_user_isolation(self):
        q = self._question(self.kp_a)
        self._record(self.other, q, self._paper(day_offset=-1), False, self._beijing(1, 9))
        self._wrong(self.other, q, wrong_at=self._beijing(1, 9))
        data = self._get(self.user).json()
        self.assertEqual(data["overview"]["total_answered"], 0)
        self.assertEqual(data["weak_points"], [])
        self.assertEqual(data["review_progress"]["total"], 0)

    # ---------- 错题重练进度 ----------

    def test_review_progress_mastery_and_retest(self):
        questions = [self._question(self.kp_a, content="题%d" % i) for i in range(4)]
        now = timezone.now()
        # 1 道已掌握（2 天前掌握）、1 道差 1 次答对（streak=1）、2 道未掌握
        self._wrong(self.user, questions[0], mastered=True, streak=2, wrong_at=now - timedelta(days=2))
        self._wrong(self.user, questions[1], streak=1, wrong_at=now - timedelta(days=1))
        self._wrong(self.user, questions[2], streak=0, wrong_at=now)
        self._wrong(self.user, questions[3], streak=0, wrong_at=now, wrong_count=3)
        # 重练卷：1 份，2 次作答（1 对 1 错）
        retest = self._paper(user=self.user, source=DailyPaper.SOURCE_RETEST, subject=False)
        self._record(self.user, questions[0], retest, True, now)
        self._record(self.user, questions[1], retest, False, now)
        review = self._get().json()["review_progress"]
        self.assertEqual(review["total"], 4)
        self.assertEqual(review["mastered"], 1)
        self.assertEqual(review["unmastered"], 3)
        self.assertEqual(review["mastery_rate"], 25.0)
        self.assertEqual(review["almost_mastered"], 1)
        self.assertEqual(review["recent_mastered"], 1)
        self.assertEqual(review["mastered_streak"], 2)
        self.assertEqual(review["retest_paper_count"], 1)
        self.assertEqual(review["retest_answered"], 2)
        self.assertEqual(review["retest_correct"], 1)
        self.assertEqual(review["retest_accuracy"], 50.0)

    def test_practice_records_count_in_overview_but_not_retest(self):
        q = self._question(self.kp_a)
        practice = DailyPaper.objects.create(
            paper_date=timezone.localdate(),
            subject=self.subject,
            source=DailyPaper.SOURCE_PRACTICE,
            owner=self.user,
        )
        self._record(self.user, q, practice, True, self._beijing(0, 9))
        data = self._get().json()
        self.assertEqual(data["overview"]["total_answered"], 1)
        self.assertEqual(data["review_progress"]["retest_answered"], 0)
        self.assertEqual(data["review_progress"]["retest_paper_count"], 0)

    # ---------- 参数校验 ----------

    def test_invalid_params_400(self):
        for params in (
            {"days": "abc"},
            {"days": "0"},
            {"days": "31"},
            {"weak_limit": "abc"},
            {"weak_limit": "0"},
            {"weak_limit": "21"},
        ):
            resp = self._get(**params)
            self.assertEqual(resp.status_code, 400, params)
