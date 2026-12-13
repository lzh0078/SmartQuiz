"""学科/知识点 CRUD 与删除保护自动化测试。

全部使用 Django 独立测试数据库（运行结束后自动销毁），
不对正式 db.sqlite3 执行任何写操作。
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.questions.models import (
    ImportBatch,
    KnowledgePoint,
    Question,
    Subject,
)


class SubjectAndKnowledgePointCRUDTests(TestCase):
    """B01～B20 + 匿名写/404/IntegrityError 兜底/删除失败数据不变。"""

    @classmethod
    def setUpTestData(cls):
        # 6.9.3-B：学科/知识点写操作收紧为管理员专用（IsAdminUser）。
        # 本测试类验证 CRUD 功能本身（校验、唯一性、删除保护），
        # 权限边界由 test_693b_auth.ManagementPermissionTests 专门覆盖，
        # 因此夹具改为 staff 用户，保持原有测试意图。
        cls.user = get_user_model().objects.create_user(
            username="crud_tester", password="test-pass", is_staff=True
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    # ---------- 学科 ----------
    def test_B01_subject_list(self):
        """B01 学科列表：匿名 GET 返回 200。"""
        anonymous = APIClient()
        response = anonymous.get("/api/subjects/")
        self.assertEqual(response.status_code, 200)

    def test_B02_subject_create(self):
        """B02 学科新增：201，字段完整。"""
        response = self.client.post(
            "/api/subjects/",
            {"name": "计算机科学", "description": "CS"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["name"], "计算机科学")
        self.assertEqual(response.data["description"], "CS")
        self.assertTrue(Subject.objects.filter(name="计算机科学").exists())

    def test_B03_subject_detail(self):
        """B03 学科详情：200；不存在返回 404。"""
        subject = Subject.objects.create(name="数学")
        response = self.client.get(f"/api/subjects/{subject.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["name"], "数学")
        missing = self.client.get("/api/subjects/99999/")
        self.assertEqual(missing.status_code, 404)

    def test_B04_subject_update(self):
        """B04 学科修改：PATCH 200 且字段更新。"""
        subject = Subject.objects.create(name="历史", description="旧")
        response = self.client.patch(
            f"/api/subjects/{subject.pk}/",
            {"description": "新"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        subject.refresh_from_db()
        self.assertEqual(subject.description, "新")

    def test_B05_subject_delete(self):
        """B05 无关联学科删除：204，记录消失。"""
        subject = Subject.objects.create(name="临时学科")
        response = self.client.delete(f"/api/subjects/{subject.pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Subject.objects.filter(pk=subject.pk).exists())

    def test_B06_subject_delete_blocked_and_data_intact(self):
        """B06 有关联学科删除保护：409 且学科与关联记录均不变。"""
        subject = Subject.objects.create(name="有关联学科")
        point = KnowledgePoint.objects.create(subject=subject, name="知识点A")
        response = self.client.delete(f"/api/subjects/{subject.pk}/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "RESOURCE_IN_USE")
        self.assertTrue(Subject.objects.filter(pk=subject.pk).exists())
        self.assertTrue(KnowledgePoint.objects.filter(pk=point.pk).exists())

    def test_subject_delete_blocked_by_question_and_import_batch(self):
        """学科被题目/导入批次关联时同样 409。"""
        by_question = Subject.objects.create(name="有题目")
        Question.objects.create(subject=by_question, content="题干", question_type="single")
        response = self.client.delete(f"/api/subjects/{by_question.pk}/")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Subject.objects.filter(pk=by_question.pk).exists())

        by_batch = Subject.objects.create(name="有批次")
        ImportBatch.objects.create(file_name="batch.xlsx", subject=by_batch)
        response = self.client.delete(f"/api/subjects/{by_batch.pk}/")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Subject.objects.filter(pk=by_batch.pk).exists())

    # ---------- 知识点 ----------
    def test_B07_knowledge_point_list_and_filter(self):
        """B07 知识点列表与 ?subject= 过滤：均 200。"""
        s1 = Subject.objects.create(name="S1")
        s2 = Subject.objects.create(name="S2")
        KnowledgePoint.objects.create(subject=s1, name="KP1")
        KnowledgePoint.objects.create(subject=s2, name="KP2")
        response = self.client.get("/api/knowledge-points/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)
        filtered = self.client.get(f"/api/knowledge-points/?subject={s1.pk}")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(len(filtered.data), 1)
        self.assertEqual(filtered.data[0]["name"], "KP1")

    def test_B08_knowledge_point_create(self):
        """B08 知识点新增：201，name_normalized 由模型维护且只读。"""
        subject = Subject.objects.create(name="数学")
        response = self.client.post(
            "/api/knowledge-points/",
            {"subject": subject.pk, "name": "线性代数"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["name_normalized"], "线性代数")
        point = KnowledgePoint.objects.get(pk=response.data["id"])
        self.assertEqual(point.name_normalized, "线性代数")

    def test_B09_knowledge_point_detail(self):
        """B09 知识点详情：200；不存在 404。"""
        subject = Subject.objects.create(name="数学")
        point = KnowledgePoint.objects.create(subject=subject, name="几何")
        response = self.client.get(f"/api/knowledge-points/{point.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["name"], "几何")
        missing = self.client.get("/api/knowledge-points/99999/")
        self.assertEqual(missing.status_code, 404)

    def test_B10_knowledge_point_update(self):
        """B10 知识点修改：名称可改，规范化同步。"""
        subject = Subject.objects.create(name="数学")
        root = KnowledgePoint.objects.create(subject=subject, name="根")
        child = KnowledgePoint.objects.create(subject=subject, name="旧名", parent=root)
        response = self.client.patch(
            f"/api/knowledge-points/{child.pk}/",
            {"name": "新名"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        child.refresh_from_db()
        self.assertEqual(child.name_normalized, "新名")

    def test_B11_knowledge_point_delete(self):
        """B11 无关联知识点删除：204。"""
        subject = Subject.objects.create(name="数学")
        point = KnowledgePoint.objects.create(subject=subject, name="孤立点")
        response = self.client.delete(f"/api/knowledge-points/{point.pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(KnowledgePoint.objects.filter(pk=point.pk).exists())

    def test_B12_same_subject_duplicate_name(self):
        """B12 同学科重复名称：400。"""
        subject = Subject.objects.create(name="数学")
        KnowledgePoint.objects.create(subject=subject, name="代数")
        response = self.client.post(
            "/api/knowledge-points/",
            {"subject": subject.pk, "name": "代数"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_B13_same_name_different_subject(self):
        """B13 不同学科同名：允许 201。"""
        s1 = Subject.objects.create(name="S1")
        s2 = Subject.objects.create(name="S2")
        KnowledgePoint.objects.create(subject=s1, name="同名")
        response = self.client.post(
            "/api/knowledge-points/",
            {"subject": s2.pk, "name": "同名"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)

    def test_B14_same_name_different_parent(self):
        """B14 同学科不同父级同名：400（同学科全局唯一，不区分父级）。"""
        subject = Subject.objects.create(name="数学")
        p1 = KnowledgePoint.objects.create(subject=subject, name="P1")
        p2 = KnowledgePoint.objects.create(subject=subject, name="P2")
        KnowledgePoint.objects.create(subject=subject, name="共同名", parent=p1)
        response = self.client.post(
            "/api/knowledge-points/",
            {"subject": subject.pk, "name": "共同名", "parent": p2.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_B15_full_width_half_width_duplicate(self):
        """B15 全角/半角重复：400。"""
        subject = Subject.objects.create(name="语言")
        KnowledgePoint.objects.create(subject=subject, name="Ｐｙｔｈｏｎ")
        response = self.client.post(
            "/api/knowledge-points/",
            {"subject": subject.pk, "name": "python"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_B16_blank_name(self):
        """B16 空白名称：400。"""
        subject = Subject.objects.create(name="数学")
        response = self.client.post(
            "/api/knowledge-points/",
            {"subject": subject.pk, "name": "   "},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_B17_parent_cross_subject(self):
        """B17 父级跨学科：400。"""
        s1 = Subject.objects.create(name="S1")
        s2 = Subject.objects.create(name="S2")
        parent = KnowledgePoint.objects.create(subject=s1, name="父")
        response = self.client.post(
            "/api/knowledge-points/",
            {"subject": s2.pk, "name": "子", "parent": parent.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_B18_parent_self_reference(self):
        """B18 自引用父级：400。"""
        subject = Subject.objects.create(name="数学")
        point = KnowledgePoint.objects.create(subject=subject, name="自身")
        response = self.client.patch(
            f"/api/knowledge-points/{point.pk}/",
            {"parent": point.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_B19_parent_cycle(self):
        """B19 父子循环（把后代设为父级）：400。"""
        subject = Subject.objects.create(name="数学")
        root = KnowledgePoint.objects.create(subject=subject, name="根")
        child = KnowledgePoint.objects.create(subject=subject, name="子", parent=root)
        response = self.client.patch(
            f"/api/knowledge-points/{root.pk}/",
            {"parent": child.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_B20_knowledge_point_delete_blocked_and_data_intact(self):
        """B20 知识点被题目关联时删除保护：409 且记录不变。"""
        subject = Subject.objects.create(name="数学")
        point = KnowledgePoint.objects.create(subject=subject, name="有关联")
        question = Question.objects.create(subject=subject, content="题", question_type="single")
        question.knowledge_points.add(point)
        response = self.client.delete(f"/api/knowledge-points/{point.pk}/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "RESOURCE_IN_USE")
        self.assertTrue(KnowledgePoint.objects.filter(pk=point.pk).exists())
        self.assertTrue(question.knowledge_points.filter(pk=point.pk).exists())

    def test_knowledge_point_delete_blocked_by_child(self):
        """知识点被子级关联时删除保护：409。"""
        subject = Subject.objects.create(name="数学")
        parent = KnowledgePoint.objects.create(subject=subject, name="父")
        KnowledgePoint.objects.create(subject=subject, name="子", parent=parent)
        response = self.client.delete(f"/api/knowledge-points/{parent.pk}/")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(KnowledgePoint.objects.filter(pk=parent.pk).exists())

    # ---------- 权限与异常兜底 ----------
    def test_anonymous_write_rejected(self):
        """匿名 POST/PUT/PATCH/DELETE 均返回 403。"""
        anonymous = APIClient()
        subject = Subject.objects.create(name="数学")
        point = KnowledgePoint.objects.create(subject=subject, name="KP")
        self.assertEqual(
            anonymous.post("/api/subjects/", {"name": "X"}, format="json").status_code,
            403,
        )
        self.assertEqual(
            anonymous.put(
                f"/api/subjects/{subject.pk}/",
                {"name": "Y", "description": ""},
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(
            anonymous.patch(
                f"/api/knowledge-points/{point.pk}/", {"name": "Z"}, format="json"
            ).status_code,
            403,
        )
        self.assertEqual(
            anonymous.delete(f"/api/knowledge-points/{point.pk}/").status_code,
            403,
        )

    def test_integrity_error_guard(self):
        """模拟并发绕过应用层校验：数据库唯一约束冲突转 400，不泄漏 500。"""
        subject = Subject.objects.create(name="数学")
        KnowledgePoint.objects.create(subject=subject, name="并发点")
        # 绕过 Serializer 的应用层校验，强制走到数据库唯一约束
        with patch("apps.questions.serializers.validate_knowledge_point_name"):
            response = self.client.post(
                "/api/knowledge-points/",
                {"subject": subject.pk, "name": "并发点"},
                format="json",
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(KnowledgePoint.objects.filter(subject=subject).count(), 1)
