# 数据模型

全部在一个 app `apps/questions` 里，共 9 张表。

```
Subject ──< Question >── KnowledgePoint      （多对多）
   │            │
   │            ├──< QuestionOption          （选项，label A/B/C/D 或 T/F）
   │            ├──< PaperQuestion >── DailyPaper
   │            └──< QuestionReport
   └──< ImportBatch
AnswerRecord  （答题记录，按 paper + question 唯一）
```

## Question（核心）

| 字段 | 说明 |
|---|---|
| `subject` | 学科 FK |
| `content` | 题干；数学用伪 LaTeX（`√(x+1)`、`∫_1^2`…），由前端归一化渲染 |
| `question_type` | `single` / `judgment` / `fill` / `short_answer` |
| `options` | 关联表；`single` 必须 4 个且 label 唯一，`judgment` 固定 `T/F` 两项 |
| `answer` | JSON：`{"C": true}` / `{"T": true}` / `{"text": "..."}` |
| `explanation` | 解析；**不含**任何录入来源备注 |
| `difficulty` | `1` 简单 / `2` 中等 / `3` 困难（组卷按 6/10/4 配比取用） |
| `status` | 发布态 `draft` / `published` |
| `review_status` | 审核态 `needs_review` / `approved`；抽题要求**两者同时满足** |
| `content_hash` | 去重指纹，唯一约束 `(subject, content_hash)` |
| `knowledge_points` | 多对多；导入时按 `kp_rules.json` 自动挂接 |

> 两个状态字段是历史遗留：`status` 是发布态，`review_status` 是审核态。
> 审批动作必须同时置 `review_status='approved'` 与 `status='published'`，否则题审了也抽不到。

## DailyPaper / PaperQuestion

| 字段 | 说明 |
|---|---|
| `DailyPaper.subject` | 学科 FK，**可空**（空 = 历史综合卷）；两条部分唯一约束保证「每学科每天一份」 |
| `DailyPaper.answer_unlock_at` | 生成时间 + 30 分钟 |
| `PaperQuestion.snapshot` | 题干/选项/答案的快照 JSON，冻结历史卷 |

## QuestionReport（报错反馈）

`question`、`user`、`reason_type`（stem/option/answer/explanation/image/other）、
`detail`、`suggested_answer`、`status`（new/fixed/ignored）、`handled_at`、`handled_by`。

唯一约束 `(question, user)`：同一用户对同一题只能报一次（重复提交返回 `REPORT_EXISTS`）。

## AnswerRecord

`paper` + `question` 唯一，记录 `user_answer`、`is_correct`、`answered_at`；
解锁前不向外返回答案字段。

## ImportBatch

每次导入一条：`file_name`、`subject`、`total_rows`、`success_count`、`failed_count`、`report`（JSON 明细）、`status`，
以及 6.9.25 新增的 `uploaded_by`（谁导的）、`source_filename`（原始文件名）、`mode`（`apply` / `preview`）。

> 注册不引入新表：用 Django `User.is_active` 区分「可登录」与「待管理员启用」，
> 注册/拒绝事件写入审计日志。
