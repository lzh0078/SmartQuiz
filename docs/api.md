# API

所有接口在 `/api/` 下，Session 认证，写操作需带 `X-CSRFToken`。

## 认证

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/auth/csrf/` | 匿名 | 下发 `csrftoken` cookie |
| `POST` | `/api/auth/login/` | 匿名 | `{username, password}`；成功 200，失败 400 |
| `POST` | `/api/auth/logout/` | 登录 | 清 session |
| `GET` | `/api/auth/me/` | 登录 | 当前用户与权限 |

## 题库

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET/POST` | `/api/questions/` | 登录 / 管理员 | 列表支持 `subject`、`question_type`、`difficulty`、`review_status`、`search`、分页 |
| `GET/PATCH/DELETE` | `/api/questions/{id}/` | 登录 / 管理员 | 详情 / 编辑 / 删除 |
| `POST` | `/api/questions/{id}/report/` | 登录 | 提交报错 `{reason_type, detail, suggested_answer}` |
| `GET` | `/api/question-reports/` | 管理员 | 报错列表，支持 `status`、`reason_type`、`subject` |
| `PATCH` | `/api/question-reports/{id}/` | 管理员 | 置 `fixed` / `ignored`，自动写 `handled_at` / `handled_by` |

## 试卷与答题

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/papers/status/` | 登录 | 顶层保留旧字段（`has_paper`、`can_generate`、`by_difficulty`…），新增 `subjects` 数组 |
| `POST` | `/api/papers/generate/` | 管理员 | 手动出卷 |
| `GET` | `/api/papers/today/` | 登录 | 当天各科列表 `papers: [...]`；**旧前端兼容**：顶层仍返回单卷字段 |
| `GET` | `/api/papers/today/?subject={id}` | 登录 | 单科单卷，**严格旧结构** |
| `GET` | `/api/papers/` | 登录 | 历史卷列表 |
| `GET` | `/api/papers/{id}/` | 登录 | 卷面（题干 + 选项，**不含答案**） |
| `GET` | `/api/papers/{id}/answers/` | 登录 | 解锁前返回 `locked`；解锁后返回答案与解析 |
| `POST` | `/api/papers/{id}/submit/` | 登录 | 提交作答 |

## 元数据

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/subjects/` | 学科列表 |
| `GET/POST/PATCH/DELETE` | `/api/subjects/{id}/` | 学科管理（管理员） |
| `GET` | `/api/knowledge-points/` | 知识点列表（按学科过滤） |

## 约定

- 错误统一 `{"detail": "...", "code": "..."}`；
- 未登录写操作 → 401；非管理员访问管理接口 → 403；
- 报错重复提交返回 200 + `{"code": "REPORT_EXISTS", "id": ...}`；
- 所有时间字段为 ISO 8601（Django `USE_TZ=True`）。
