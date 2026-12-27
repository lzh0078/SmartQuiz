# API

所有接口在 `/api/` 下，Session 认证，写操作需带 `X-CSRFToken`。
除认证 / 注册 / 学科与知识点读接口外均需登录；未登录返回 `401`，权限不足返回 `403`。

## 认证

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/auth/csrf/` | 匿名 | 下发 `csrftoken` cookie |
| `POST` | `/api/auth/login/` | 匿名 | `{username, password}`；成功 200，失败 400；登录成功/失败只写审计日志，不锁 IP（抗爆破由反向代理限速承担） |
| `POST` | `/api/auth/logout/` | 登录 | 清 session |
| `GET` | `/api/auth/me/` | 匿名/登录 | 当前用户与权限（未登录 `{user: null}`） |
| `GET` | `/api/auth/registration-info/` | 匿名 | `{mode, need_invite, need_approval}`，前端据此决定是否显示注册入口 |
| `POST` | `/api/auth/register/` | 匿名 | `{username, password, invite_code?}`；`invite` 模式校验邀请码，`open` 模式建号后 `is_active=False` 待管理员启用；独立限速 10 次/小时/IP（超限 429） |

## 题库

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/questions/` | 登录 | 不带 `page/page_size` 返回**裸数组**（兼容旧契约）；带任一返回分页结构 `{count, page, page_size, total_pages, results}`（`page_size` 默认 20、最大 100）；服务端筛选：`subject`、`knowledge_point`、`question_type`、`difficulty`（1-3）、`search`（题干包含）、`review_status`（非法值忽略）；非法分页/数字/题型/难度参数返回 400；管理员得完整字段，普通用户得脱敏字段（无答案/解析/审核态） |
| `POST` | `/api/questions/` | 管理员 | 新增题目（题干 / 选项 / 答案 / 知识点）；同 `content_hash` 冲突返回 400 |
| `GET/PATCH/DELETE` | `/api/questions/{id}/` | 登录 / 管理员 / 管理员 | 详情 / 编辑 / 删除 |
| `POST` | `/api/questions/{id}/review/` | 管理员 | 审核：`{review_status}` 三态 `needs_review/approved/rejected`；置 `approved` 同时置 `status=published` |
| `POST` | `/api/questions/{id}/report/` | 登录 | 提交报错 `{reason_type, detail, suggested_answer?}`；`reason_type` = `stem/option/answer/explanation/image/other/suggestion`；同一题同一用户重复提交返回 200 + `{"code":"REPORT_EXISTS","id":...}` |

## 反馈（用户）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/my/question-reports/` | 登录 | 仅本人提交的反馈，分页 `{count, page, page_size, total_pages, results}`（`page_size` 默认 10，最大 100）；支持 `status`、`reason_type`、`subject`、`date_from`、`date_to`；**不含内部备注** |
| `GET` | `/api/my/question-reports/{id}/` | 登录 | 本人单条反馈详情；他人反馈返回 404（不泄露存在性） |

## 反馈管理（管理员）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/question-reports/` | 管理员 | 不带 `page/page_size` 返回裸数组；带任一分页参数返回 `{count, page, page_size, total_pages, results, summary}`；过滤：`status`、`reason_type`、`subject`、`question_id`、`user`、`date_from`、`date_to` |
| `GET` | `/api/question-reports/summary/` | 管理员 | 按状态计数（支持除状态外的相同过滤） |
| `GET` | `/api/question-reports/{id}/` | 管理员 | 详情：题目快照 + 全部处理历史 + 内部备注 |
| `PATCH` | `/api/question-reports/{id}/` | 管理员 | `{status?, admin_reply?, internal_note?}`；状态工作流 `pending/processing/resolved/rejected`（兼容旧值 `new/fixed/ignored`）；每次变更写处理历史 |

## 试卷与答题

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/papers/status/` | 登录 | 生成状态与题库可用量；`?date=YYYY-MM-DD`；顶层 `has_paper/paper_id/by_difficulty/total_available/can_generate/message/paper_date` + `subjects[]` 按学科明细；`&brief=1` 轻量模式（每日试卷页使用）：顶层不变，`subjects[]` 仅 `subject_id/subject_name/has_paper/paper_id/can_generate`（已有卷或非今日不做逐学科预演；仅今日无卷学科补跑预演并带 `reason`）；只统计 `source=daily` 日常卷 |
| `POST` | `/api/papers/generate/` | 管理员 | 手动出卷（幂等）；已生成返回 200 `created=false`，新生成 201；题库不足 409 |
| `GET` | `/api/papers/today/` | 登录 | 当天全部学科卷：保留旧单卷字段 + `papers[]`；`?subject={id}` 返回该学科单卷且字段与旧结构完全一致 |
| `GET` | `/api/papers/` | 登录 | 历史卷列表（按 `paper_date` 倒序、同日按 `id` 倒序）；排除练习卷；普通用户不含他人重练卷 |
| `GET` | `/api/papers/{id}/` | 登录 | 卷面（题干 + 选项，**不含答案**）；他人重练/练习卷 404 |
| `GET` | `/api/papers/{id}/answers/` | 登录 | 解锁前 `409 {"code":"ANSWER_LOCKED","remaining_seconds":...}`（无任何答案字段）；解锁后返回每题标准答案、解析、本人作答与 `is_correct` |
| `POST` | `/api/papers/{id}/submit/` | 登录 | 提交作答 `{"answers":[{"question_id":1,"answer":{...}}, ...]}`；选择/判断提交选项集合，填空/解答提交 `{"self_correct": true/false}`（兼容旧 `{"text": "..."}`）；响应不含对错，`saved/rejected` 逐条反馈；提交不受解锁限制 |
| `GET` | `/api/papers/{id}/report/` | 登录 | 提交后反馈报告：完成情况、对错/正确率、需要补习的知识点、逐题明细；未解锁时只返回完成情况（`result/tutoring` 为 `null`） |

## 错题本

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/wrong-book/summary/` | 登录 | 按知识点聚合当前用户错题：`total/unmastered_total/mastered_total/groups[]` |
| `GET` | `/api/wrong-book/items/` | 登录 | 分页错题详情 `{count, page, page_size, results}`（`page_size` 默认 20，最大 100）；`knowledge_point_id` 过滤；默认只返回未掌握，`include_mastered=1` 包含已掌握 |
| `POST` | `/api/wrong-book/retest/` | 登录 | 从错题池生成重练卷 `{knowledge_point_id?, limit?}`（`limit` 1-50，默认 10）；当天同筛选已有未提交重练卷则复用（`created=false`）；返回 `paper`（同日常卷结构 + `source`） |

## 专项练习

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/practice/questions/` | 登录 | 可选题列表（仅 `published` + `approved`，脱敏字段），分页 `{count,page,page_size,total_pages,results}`；过滤 `subject`、`knowledge_point`、`question_type`、`difficulty`、`search` |
| `GET` | `/api/practice/papers/` | 登录 | 本人练习记录 `{count, results[]}`（`limit` 1-50，默认 20；含 `mode/question_count/answered_count/correct_count`） |
| `POST` | `/api/practice/papers/` | 登录 | 组卷：条件抽题 `{subject?, knowledge_point_ids?, question_types?, difficulty?, limit?, search?}` 或自选题目 `{question_ids?}`（1-50 道，按传入顺序）；生成 `source=practice` 卷，答案即时可见（`answer_unlock_at` = 生成时刻）；返回 201 `{code:"PRACTICE_CREATED", paper}` |
| `POST` | `/api/practice/papers/{id}/grade/` | 登录 | 逐题提交 `{question_id, answer}`；立即返回对错与解析；判分写入 `AnswerRecord` 并沉淀错题，可随时恢复进度 |

## 学习统计

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/stats/overview/` | 登录 | 当前用户只读聚合：`overview`（累计作答/正确率/今日作答/活跃天数/连续学习天数）、`range`（区间汇总）、`trend[]`（逐日作答数与正确率，7/14/30 天，`days` 默认 14）、`weak_points[]`（薄弱知识点，`weak_limit` 默认 5，最大 20）、`review_progress`（错题掌握与重练进度） |

## 首页汇总

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/dashboard/summary/` | 登录 | 一次返回首页四卡片：`counts{questions,subjects}`、`mine{papers_considered,readable,answered,correct}`、`today{has_paper,can_generate,subject_count,paper_id,question_count,answer_unlock_at}`；`code=DASHBOARD_SUMMARY_OK` |

`mine` 口径：最近 30 份可见且非练习卷中已解锁卷的当前用户作答数与答对数；`today` 口径：今日可见卷的学科数、默认卷（Subject.id 最小的学科卷）题数与解锁时间。

## 出卷规则（管理员）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/paper-rules/` | 管理员 | 规则列表（`?subject={id}` 过滤） |
| `POST` | `/api/paper-rules/` | 管理员 | 新建规则；同学科已存在返回 409 `RULE_EXISTS` |
| `GET/PATCH` | `/api/paper-rules/{id}/` | 管理员 | 详情 / 修改；修改需带 `version`（乐观锁，冲突 409 `RULE_VERSION_CONFLICT`）；变更写审计日志 |
| `GET` | `/api/paper-rules/{id}/history/` | 管理员 | 规则变更历史 |
| `POST` | `/api/paper-rules/preview/` | 管理员 | 只读预览：校验草稿配置并计算可用题量与缺口，不写任何业务表 |

## 导入（管理员）

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/imports/preview/` | 上传文件 + `subject`，**只校验不写库**，返回 `total/ok/duplicate/invalid/errors[]` 与近似题提示 `near_duplicate` / `near_duplicates[]` |
| `POST` | `/api/imports/` | 正式导入，必须带 `confirm=true`；返回 `success/duplicate/failed/batch_id` |
| `GET` | `/api/imports/` | 批次列表 |
| `GET` | `/api/imports/{id}/` | 批次详情 + 逐行失败原因（`report`） |

限制：≤5 MB、≤2000 行、UTF-8、`.jsonl`/`.json`/`.csv`，且文件内 `subject` 必须与请求参数一致。
上传在内存中解析，不写临时文件。

## 元数据

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/subjects/` | 学科列表（读开放） |
| `POST/PATCH/DELETE` | `/api/subjects/{id}/` | 学科管理（管理员） |
| `GET` | `/api/knowledge-points/` | 知识点列表（`?subject=` 过滤，读开放） |
| `POST/PATCH/DELETE` | `/api/knowledge-points/{id}/` | 知识点管理（管理员） |

## 约定

- 错误统一 `{"detail": "...", "code": "..."}`；
- 未登录写操作 → 401；非管理员访问管理接口 → 403；
- 报错重复提交返回 200 + `{"code": "REPORT_EXISTS", "id": ...}`；
- 所有时间字段为 ISO 8601（Django `USE_TZ=True`，数据库 UTC，接口按带时区时间输出）；
- 分页接口统一 `{count, page, page_size, total_pages, results}`；`/api/questions/` 带 `page/page_size` 返回分页结构、不带时返回裸数组（兼容旧契约）；`/api/papers/` 仍返回裸数组（无服务端分页）。
- 慢请求日志：响应耗时 ≥ `SLOW_REQUEST_LOG_MS`（默认 500ms，环境变量 `SMARTQUIZ_SLOW_REQUEST_MS` 可调）记 WARNING 到 `smartquiz.slow`，跳过 `/static/`、`/assets/`，不改变响应。
