"""删除保护服务层。

集中定义学科/知识点删除前的关联检查，供 DRF ViewSet 与 Django Admin 共用，
避免只在一处校验导致另一处绕过。本模块不依赖 DRF 或 Admin，保持纯业务逻辑。
"""

from .models import DailyPaperRule, ImportBatch, KnowledgePoint, Question


class ResourceInUseError(Exception):
    """资源仍有关联，不允许删除。"""

    def __init__(self, detail):
        self.detail = detail
        super().__init__(detail)


def check_subject_deletable(subject):
    """学科删除保护：存在知识点、题目或导入批次时拒绝。

    有任一关联即抛出异常，异常信息列出全部冲突项，方便定位。
    """
    conflicts = []
    if KnowledgePoint.objects.filter(subject=subject).exists():
        conflicts.append("知识点")
    if Question.objects.filter(subject=subject).exists():
        conflicts.append("题目")
    if ImportBatch.objects.filter(subject=subject).exists():
        conflicts.append("导入批次")
    if DailyPaperRule.objects.filter(subject=subject).exists():
        conflicts.append("出卷规则")
    if conflicts:
        raise ResourceInUseError(
            "该学科仍有关联的%s，无法删除" % "、".join(conflicts)
        )
    return True


def check_knowledge_point_deletable(point):
    """知识点删除保护：存在子级知识点或关联题目时拒绝。"""
    conflicts = []
    if KnowledgePoint.objects.filter(parent=point).exists():
        conflicts.append("子级知识点")
    if point.questions.exists():
        conflicts.append("关联题目")
    if conflicts:
        raise ResourceInUseError(
            "该知识点仍有%s，无法删除" % "、".join(conflicts)
        )
    return True
