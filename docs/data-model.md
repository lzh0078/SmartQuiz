# 数据模型

全部在一个 app `apps/questions` 里，共 13 张业务表（另有 Django 自带的 `auth_user` / `django_session` 等）。迁移 `0001` ~ `0016`。

```
Subject ──< KnowledgePoint
   │
   ├──< Question >── KnowledgePoint            （多对多）
   │       │
   │       ├──< QuestionOption                  （选项，label A/B/C/D 或 T/F）
   │       ├──< PaperQuestion >── DailyPaper    （卷面快照：order / difficulty / snapshot）
   │       ├──< AnswerRecord >── DailyPaper / User
   │       ├──< WrongQuestion >── User          （user + question 唯一）
   │       └──< QuestionReport >── User         （question + user 唯一）
   │                  └──< QuestionReportLog    （处理历史）
   ├──< ImportBatch                             （导入批次）
   └──< DailyPaperRule >──< DailyPaperRuleLog   （每学科至多一条规则，变更审计）
```

## Question（核心）

| 字段 | 说明 |
|---|---|
| `subject` | 学科 FK |
| `content` | 题干；数学用伪 LaTeX（`√(x+1)`、`∫_1^2`…），由前端归一化渲染；C 代码题保留换行与缩进 |
| `question_type` | `single` / `multiple` / `judgment` / `fill` / `short_answer` |
| `options` | 关联表；`single` 必须 4 个且 label 唯一，`judgment` 固定 `T/F` 两项 |
| `answer` | JSON：`{"C": true}` / `{"T": true}` / `{"text": "..."}` |
| `explanation` | 解析；**不含**任何录入来源备注 |
| `difficulty` | `1` 简单 / `2` 中等 / `3` 困难（默认抽题按 6/10/4 配比取用） |
| `status` | 发布态 `draft` / `pending` / `published` / `disabled` |
| `review_status` | 审核态 `needs_review` / `approved` / `rejected`；抽题要求**两者同时满足** |
| `content_hash` | 去重指纹（由题干 + 题型 + 答案 + 选项规范化后计算，`save()` 自动重算），唯一约束 `(subject, content_hash)` |
| `knowledge_points` | 多对多；导入时按 `kp_rules.json` 自动挂接 |

> 两个状态字段是历史遗留：`status` 是发布态，`review_status` 是审核态。
> 审批动作（`POST /api/questions/{id}/review/`）置 `approved` 时必须同时置 `status='published'`，否则题审了也抽不到。

## DailyPaper / PaperQuestion

| 字段 | 说明 |
|---|---|
| `DailyPaper.paper_date` + `subject` | 日常卷每学科每天一份：部分唯一约束 `(paper_date, subject) WHERE subject IS NOT NULL AND source='daily'`；`subject` 为空 = 历史综合卷（`(paper_date) WHERE subject IS NULL AND source='daily'`） |
| `DailyPaper.source` | `daily` 日常卷 / `retest` 重练卷 / `practice` 练习卷 |
| `DailyPaper.owner` | 重练卷 / 练习卷归属用户（日常卷为 NULL） |
| `DailyPaper.answer_unlock_at` | 日常卷/重练卷 = 生成时间 + 30 分钟；练习卷 = 生成时刻（即时可见） |
| `DailyPaper.question_count` / `selection_report` | 题数 / 抽题报告 JSON（复用、缺口、规则快照等） |
| `PaperQuestion` | `paper` + `question` + `order` + `difficulty`（快照）+ `snapshot`（题干/选项/答案/解析/知识点快照 JSON），冻结历史卷不受题库后续修改影响 |
| `PaperQuestion.snapshot` | 同一份快照同时供「解锁前脱敏题面」与「解锁后答案接口」使用 |

## AnswerRecord

`paper` + `question` + `user` 唯一（重复提交 `update_or_create` 覆盖）；字段：`answer`（JSON，用户答案）、`is_correct`、`submitted_at`、`updated_at`。
解锁前不向外返回答案/对错字段；考试练习卷（`practice`）逐题提交会写入本表以便恢复进度。

## WrongQuestion（错题池）

`user` + `question` 唯一。字段：`wrong_count`（累计答错次数）、`last_wrong_at`、`correct_streak`（连续答对次数，达到 `MASTERED_STREAK = 2` 时写 `mastered_at`）、`mastered_at`、`snapshot`（最近一次答错时的题面/选项/答案/解析/知识点快照）、`last_wrong_answer`。再答错则 `correct_streak` 归零、`mastered_at` 清空。

## QuestionReport / QuestionReportLog（报错反馈）

`QuestionReport`：`question`、`user`、`reason_type`（`stem / option / answer / explanation / image / other / suggestion`）、`detail`、`suggested_answer`、`status`（`pending / processing / resolved / rejected`，兼容旧值 `new / fixed / ignored`）、`admin_reply`、`internal_note`、`question_snapshot`、`handled_at`、`handled_by`。唯一约束 `(question, user)`：同一用户对同一题只能报一次（重复提交返回 `REPORT_EXISTS`）。

`QuestionReportLog`：`report`、`operator`、`action`、`from_status`、`to_status`、`opinion`、`internal_note`、`created_at`——每次管理员变更都留一条处理历史，普通用户接口不返回内部备注。

## DailyPaperRule / DailyPaperRuleLog（自定义出卷规则）

`DailyPaperRule`：`subject`（OneToOne，每学科至多一条）、`name`、`total_questions`、`type_counts`（JSON 各题型数量）、`difficulty_counts`（JSON 难度数量）、`is_enabled`、`effective_from`、`effective_until`、`note`、`version`（乐观锁，PATCH 必须带当前版本）、`created_by`、`updated_by`。有生效规则的学科出卷与状态预览都走规则（最大流严格配额），优先于默认算法/数学/C 卷型。

`DailyPaperRuleLog`：`rule`、`subject_name`、`version`、`action`、`operator`、`before`（JSON）、`after`（JSON）、`note`、`created_at`。

## ImportBatch

每次导入一条：`file_name`、`subject`、`total_rows`、`success_count`、`failed_count`、`duplicate_count`、`report`（JSON 逐行明细，含近似题提示）、`status`、`imported_at`、`uploaded_by`、`source_filename`、`mode`（`apply` / `preview`）。

> 注册不引入新表：用 Django `User.is_active` 区分「可登录」与「待管理员启用」，注册/拒绝事件写入审计日志。
> 首页汇总（`/api/dashboard/summary/`）与学习统计（`/api/stats/overview/`）都是只读聚合，不建表、不写库。
>
> 6.9.62（迁移 0016）只加索引、不新增表：`Question(subject, review_status, difficulty)` → `q_subject_review_diff_idx`（题库管理页服务端筛选）；`AnswerRecord(user, paper)` → `answerrecord_user_paper_idx`（按用户 + 试卷聚合作答）。
