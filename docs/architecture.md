# 架构

## 形态

单机、单端口、无外部依赖：

```
浏览器 ──HTTPS(8443)──> uvicorn ──> Django (DRF)
                          │            ├── /api/*      业务接口
                          │            ├── /admin/*    Django Admin
                          │            └── 其余        WhiteNoise 托管 SPA
                          └── SQLite (data/db.sqlite3)
cron ──> manage.py generate_daily_paper  （每日 00:05）
cron ──> sqlite3 .backup                 （每日 03:30）
```

没有 Redis、Celery、消息队列；出卷与备份都是普通 cron。

## 单端口如何同时服务 API 和 SPA

- `config/prod_urls.py` 注册 `admin/`、`api/`，其余路径走 `_spa_fallback`：
  返回 `frontend_dist/index.html`，让前端路由（`/questions`、`/daily-paper`）刷新不 404；
- fallback 显式排除 `api/`、`admin/`、`static/`，避免把 API 的 404 吞成 HTML；
- `index.html` 缺失时返回 500 并写日志，不静默返回空白页；
- 静态资源由 WhiteNoise（`WHITENOISE_ROOT = frontend_dist`）托管，带 `text/javascript`、`text/css` 正确 MIME 与长缓存。

## 安全边界

| 关注点 | 做法 |
|---|---|
| 认证 | Django Session + 显式 CSRF 校验（DRF `APIView` 默认 csrf_exempt，项目在 `auth_views._enforce_csrf()` 里自己校验） |
| 答案泄漏 | 解锁前答案接口返回 `locked`，不返回 `answer`/`explanation` 字段 |
| `/admin/` | `AdminLanOnlyMiddleware`：默认仅 `192.168.1.0/24`（可配），公网请求 403 |
| 登录爆破 | `LoginAuditMiddleware` 只记录成功/失败到 `logs/auth_audit.jsonl`，**不计数、不锁 IP、不返回 429** |
| 上游 TLS | `PublicHttpsSchemeMiddleware`：给 `PUBLIC_HTTPS_HOSTS` 的请求强制 `X-Forwarded-Proto: https`，否则 DRF 的 CSRF Referer 兜底会失效 |
| 权限 | 题库写操作仅管理员；报错提交需登录；报错列表仅管理员 |

## 抽题与组卷

`paper_service.py`：

1. 候选集 = `status='published'` **且** `review_status='approved'`（两个门禁都要过）；
2. 按学科隔离：`subject` 为空是历史综合卷，不为空只取该学科；
3. 难度配比：6 简单 / 10 中等 / 4 困难，共 20 题；
4. 30 天去重：查该学科近 30 天已用过的题，优先未用过的；
5. 单科不足 20 题时**跳过该科**（不出半张卷），单科失败不影响其他科；
6. 组卷结果写入 `PaperQuestion.snapshot`（题干、选项、答案快照），保证历史卷不受题库后续修改影响。

## 前端

Vue 3 + Vite + Element Plus + Pinia。关键点：

- `MathText.vue`：三段式渲染（纯公式 → display；中英混排 → 按 CJK 边界切段；无数学标记 → 原样插值）；
- `utils/mathNormalize.js`：14 条规则把「伪 LaTeX」归一化后再交给 KaTeX；
- `utils/textClean.js`：清理解析里的录入备注、格式化时间、截断 hash；
- 所有 KaTeX 渲染失败都静默降级为纯文本，绝不抛错。

## 导入与注册（6.9.25）

**导入**：`scripts/../import_service.py` 是唯一实现，CLI 与网页 API 共用，避免两套校验规则分叉。

- 网页接口仅管理员可用；上传在内存解析（`MemoryFileUploadHandler`），不落临时文件；
- 上限 5 MB / 2000 行，UTF-8，`.jsonl`/`.json`/`.csv`，扩展名与 `Content-Type` 必须匹配；
- 文件内 `subject` 必须与请求参数一致，防止整批灌错学科；
- 正式导入必须带 `confirm=true`（先 preview 再 apply），按 `content_hash` 幂等。

**注册**：三档开关 `SMARTQUIZ_REGISTRATION_MODE` = `closed` / `invite`（默认）/ `open`。

- `invite` 用常量时间比较邀请码；邀请码缺失时整体退化为 `closed`（fail-closed）；
- `open` 模式建号后 `is_active=False`，需管理员在 Admin 启用——开放注册≠开放权限；
- 用户名不合法与已存在返回**同文案同状态码**，避免枚举；
- 注册接口独立限速（10 次/小时/IP），与登录限速互不影响；审计只记 IP/用户名/结果，不记密码。
