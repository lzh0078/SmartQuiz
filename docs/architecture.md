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

没有 Redis、Celery、消息队列；出卷与备份都是普通 cron。生产是**单进程 uvicorn**（同步视图在线程池里执行），因此接口开销按「请求次数 × 单次 CPU」放大，前端页面应尽量用聚合接口而不是串行多请求（见「前端·首页汇总」）。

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
| 答案泄漏 | 解锁前答案接口返回 `409 ANSWER_LOCKED`，不返回 `answer`/`explanation` 字段；卷面接口也只含题干与选项 |
| `/admin/` | `AdminLanOnlyMiddleware`：默认仅内网网段（可配），公网请求 403 |
| 登录爆破 | `LoginAuditMiddleware` 只记录成功/失败到 `logs/auth_audit.jsonl`，**不计数、不锁 IP、不返回 429**（抗爆破交给反向代理限速） |
| 注册限速 | `register_rate.py`：10 次/小时/IP，超限 429，只记 IP/用户名/结果，不记密码 |
| 上游 TLS | `PublicHttpsSchemeMiddleware`：给 `PUBLIC_HTTPS_HOSTS` 的请求强制 `X-Forwarded-Proto: https`，否则 DRF 的 CSRF Referer 兜底会失效 |
| 权限 | 题库写操作、导入、出卷规则、反馈处理仅管理员；普通登录用户只能读脱敏题面、答题、报错、用错题本/专项练习/统计 |
| 用户隔离 | `visible_papers_for_user`（日常卷全员共享；重练/练习卷仅归属者与管理员可见）；提交/答案/报告对他人卷一律 404 |

## 抽题与组卷（`paper_service/` 包）

1. 候选集 = `status='published'` **且** `review_status='approved'`（两个门禁都要过）；
2. 按学科隔离：`subject` 为空是历史综合卷，不为空只取该学科；每个学科每天一份（`(paper_date, subject)` 部分唯一约束）；
3. 卷型由学科决定：数学 → `math_paper_selection`（19 题 = 8 单选 + 5 填空 + 6 解答）；C 程序设计 → `c_paper_selection`（30 题 = 10 单选 + 10 填空 + 6 程序阅读 + 4 程序设计，按题干特征分区、分区不借题）；其余自动抽题 6 简单 / 10 中等 / 4 困难共 20 题；
4. 自定义规则优先：存在生效的 `DailyPaperRule` 时走 `rule_selection`（最大流抽题，严格按题型/难度配额），支持版本号乐观锁、变更审计与只读预览；历史卷不被回改；
5. 30 天去重：查该学科近 30 天已用过的题，优先未用过的（fresh），不足时复用并标记 `reused`；
6. 学科可用题数不足门槛时**跳过该科**（不出半张卷），单科失败不影响其他科；
7. 组卷结果写入 `PaperQuestion.snapshot`（题干、选项、答案快照），保证历史卷不受题库后续修改影响；`answer_unlock_at = 生成时刻 + 30 分钟` 一次性写入。

## 错题本与重练（`wrong_book_service.py`）

- 任意一次判错（含填空/解答自评「答错」）即沉淀 `WrongQuestion`（同一 `(user, question)` 唯一）；
- 连续答对 2 次自动写 `mastered_at`；再答错清零并退出已掌握；
- 重练卷 `DailyPaper.source='retest'`、`owner=当前用户`，当天同筛选未提交可复用；
- 错题本接口只读聚合，`snapshot` 冻结最近一次答错时的题面/答案/解析。

## 专项练习（`views.PracticePaperView` + `paper_service.practice.create_practice_paper`）

- 两种组卷：条件抽题（学科/知识点/题型/难度/关键词，随机取 `min(limit, 候选数)`）或自选题目（1-50 道，按传入顺序）；
- 生成 `DailyPaper.source='practice'`、`owner=当前用户`，`answer_unlock_at` = 生成时刻（答案即时可见），不占每日卷规则与 30 天去重；
- `POST /api/practice/papers/{id}/grade/` 逐题提交，立即返回对错与解析，判分写 `AnswerRecord` 并沉淀错题。

## 学习统计与首页汇总（只读聚合）

- `stats_service.build_learning_stats`：按当前用户 `AnswerRecord` / `WrongQuestion` 聚合正确率趋势（7/14/30 天，按 Asia/Shanghai 自然日归桶）、薄弱知识点、错题重练进度；
- `dashboard_service.build_dashboard_summary`：首页四卡片一次请求返回（题库/学科总数、最近 30 份可见非练习卷中已解锁卷的作答数与答对数、今日试卷信息），
  取代早期「拉全量题目列表 + 试卷列表 + 逐卷答案接口最多 30 次」的多请求聚合；
- `stats_service` / `dashboard_service` 的今日状态复用 `paper_service.generation_status_summary`
  （只算顶层 `has_paper/can_generate`，不做按学科整卷预演）。

## 状态轻量化、服务端分页与慢请求观测（6.9.62）

- `GET /api/papers/status/?brief=1`（`paper_service.get_generation_status_brief`）：顶层字段与完整模式同口径；`subjects[]` 只查当日是否已出卷（`subject_id/subject_name/has_paper/paper_id/can_generate`），只有「目标日期为今天且该学科无卷」才调用 `_subject_result` 只读预演得到准确的 `can_generate/reason`，已有卷或历史日期不再做逐学科整卷预演；
- `_paper_queryset` 只认 `source=daily`：专项练习卷（`source=practice`）与重练卷（`source=retest`）不参与出卷状态、幂等判断与按学科状态查询；
- 题库列表 `QuestionViewSet.list`：带 `page/page_size` 时复用 `_paginate_queryset` 返回分页结构，不带时保持旧裸数组；筛选全部在 SQL 层完成（`subject`/`knowledge_point`/`question_type`/`difficulty`/`search`/`review_status`）；
- `slow_request.SlowRequestLogMiddleware` 位于 `MIDDLEWARE` 最外层：耗时 ≥ 阈值的请求记 WARNING 到 `smartquiz.slow`（方法/路径/状态码/耗时/用户 ID），跳过 `/static/`、`/assets/`，记录异常不影响响应；
- 索引：迁移 0016 新增 `Question(subject, review_status, difficulty)` 与 `AnswerRecord(user, paper)` 两个复合索引。

## 模块拆分与前端按需加载（6.9.63）

- 后端两个大文件拆为包，对外导入路径与 patch 目标保持兼容：`apps/questions/views.py` → `views/` 包（`common` / `subjects` / `questions` / `papers` / `reports` / `rules` / `imports` / `wrong_book` / `practice` / `stats`，`__init__.py` 重导出 54 个名称，并保留 `from django.utils import timezone` 使既有 `patch("apps.questions.views.timezone.now")` 生效）；`apps/questions/paper_service.py` → `paper_service/` 包（`core` / `selection` / `status` / `generation` / `retest` / `practice`，`__init__.py` 重导出 34 个名称；`status` 通过 `selection._subject_result` 调用，测试 patch 目标为 `apps.questions.paper_service.selection._subject_result`）。
- 前端构建按需拆分：`MathText.vue` 仅在文本含数学标记时动态 `import('katex')` + `import('katex/dist/katex.min.css')`（单例 Promise，加载中/失败按纯文本降级）；`main.js` 逐个注册 46 个 Element Plus 组件与 17 个图标并只引入对应组件 CSS，中文 locale 由 `App.vue` 的 `<el-config-provider>` 提供；主 JS 由约 1.24 MB 降至 717 KB（gzip 238 KB），KaTeX 成为 259 KB 独立按需 chunk，路由页面各自懒加载。
- 移动端：全站断点统一 `≤768px`（`utils/breakpoint.js` + CSS `@media (max-width: 768px)`）；`styles/mobile.css` 使该断点下所有 `.el-dialog` 全屏（100vw×100dvh、body 内部滚动、header/footer 固定）；首页/每日试卷/题库/错题本首次加载展示 `ViewSkeleton`（`el-skeleton animated`）。

---

## 近似题查重（`duplication_service.py`）

- 纯 Python：文本归一化 → 指纹骨架 → 3-gram 倒排索引 → Jaccard 相似度，默认阈值 0.9；
- 只读：`manage.py find_near_duplicates` 输出完全重复 / 高度相似 / 答案不一致清单，不自动合并或删除；
- 导入校验与正式导入对新题给出近似题提示（`near_duplicate` / `near_duplicates[]`），只提示不拦截。

## 前端

Vue 3 + Vite + Element Plus + Pinia。关键点：

- `MathText.vue`：三段式渲染（纯公式 → display；中英混排 → 先由 `splitEnvBlocks` 切出 `\begin{...}...\end{...}` 环境块整段渲染（6.9.65），其余按 CJK 边界切段；无数学标记 → 原样插值）；支持 `$...$` 行内定界符；保留 `\n` 换行与行首空白（多行 C 代码题干不被折叠）；KaTeX 段重置 `white-space: normal`；
- `utils/mathNormalize.js`：规则化把「伪 LaTeX」归一化后再交给 KaTeX；`splitEnvBlocks` 切出 LaTeX 环境块供 `MathText` 整体渲染（6.9.65）；
- `utils/textClean.js`：清理解析里的录入备注、格式化时间、截断 hash；
- 所有 KaTeX 渲染失败都静默降级为纯文本，绝不抛错；
- 纯展示/格式化逻辑抽到 `src/utils/*.js`，用 Node 内置 `node:test` 直接单测（不引入 Vue 运行时）；
- 桌面端每日卷整卷平铺、整卷一次提交；移动端卡片 + 答题弹窗；
- 移动端 `≤768px` 断点统一、弹窗全屏（`styles/mobile.css`）、四个主页面骨架屏（`ViewSkeleton.vue`）；Element Plus 按需注册（46 组件 + 17 图标 + 组件 CSS）；KaTeX 懒加载为独立 chunk；
- 首页 `DashboardView` 只调一次 `GET /api/dashboard/summary/`；匿名时该接口 401，前端降级展示并单独取 `GET /api/subjects/` 显示学科数；
- 每日试卷页状态请求带 `brief=1` 轻量模式；题库管理页 `QuestionBankView` 改服务端分页与筛选（`utils/questionBank.js` 组装参数/归一化响应，关键词 300ms 防抖、请求序号防乱序、删空当前页回退上一页）。

## 导入与注册

**导入**：`import_service.py` 是唯一实现，CLI（`manage.py import_questions`）与网页 API 共用，避免两套校验规则分叉。

- 网页接口仅管理员可用；上传在内存解析（`MemoryFileUploadHandler`），不落临时文件；
- 上限 5 MB / 2000 行，UTF-8，`.jsonl`/`.json`/`.csv`，扩展名与 `Content-Type` 必须匹配；
- 文件内 `subject` 必须与请求参数一致，防止整批灌错学科；
- 正式导入必须带 `confirm=true`（先 preview 再 apply），按 `content_hash` 幂等；
- 校验/导入时附带近似题提示，批次报告留痕。

**注册**：三档开关 `SMARTQUIZ_REGISTRATION_MODE` = `closed` / `invite`（默认）/ `open`。

- `invite` 用常量时间比较邀请码；邀请码缺失时整体退化为 `closed`（fail-closed）；
- `open` 模式建号后 `is_active=False`，需管理员在 Admin 启用——开放注册≠开放权限；
- 用户名不合法与已存在返回**同文案同状态码**，避免枚举；
- 注册接口独立限速（10 次/小时/IP），与登录审计互不影响。
