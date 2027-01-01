# SmartQuiz · 智能刷题系统

一个自托管的「每日刷题」系统：每个学科每天自动生成一份试卷（C 程序设计 30 题：10 单选 + 10 填空 + 6 程序阅读 + 4 程序设计；数学 19 题：8 单选 + 5 填空 + 6 解答；其余学科默认 20 题：6 简单 / 10 中等 / 4 困难，也可按学科配置自定义出卷规则），答题后 30 分钟解锁答案与解析。

为家庭 / 小团队自用而写——单机部署、单端口 HTTPS、SQLite 存储，不需要 Redis、Celery 或任何外部服务。

```
Django 5.2 + DRF   ·   Vue 3 + Vite + Element Plus   ·   SQLite   ·   KaTeX
```

## 功能

**答题侧**
- 每日试卷按学科独立生成（每科一份，互不干扰）：C 程序设计 10/10/6/4 共 30 题、数学 8/5/6 共 19 题、其余默认 6/10/4 共 20 题
- 答题后 **30 分钟解锁**答案解析，答案接口在解锁前不返回任何答案字段
- 填空题与解答题答题时无需填写答案，由作答人选择「我答对了 / 我答错了」自评对错
- 电脑端整卷平铺显示（只显示题干与作答区），每份试卷只需点一次「提交试卷」，提交后仍可修改再提交
- 提交后弹出**反馈报告**：完成情况、对错与正确率、需要补习的知识点、逐题明细（未解锁时只给完成情况）
- 题目**一键复制**（题干 + 选项）：每日卷桌面/移动端、答题弹窗、专项练习、错题本
- **错题本 + 重练卷**：答错自动沉淀，连续答对 2 次自动记为「已掌握」；可按知识点查看并一键生成重练卷
- **专项练习**：按学科 / 知识点 / 题型 / 难度 / 关键词随机组卷，或手动勾选题目组卷；逐题提交即时看对错与解析，结果计入错题本
- **学习统计**：正确率趋势（7/14/30 天）、薄弱知识点、错题重练进度
- 键盘可操作与读屏友好：跳到主要内容、首页「今日试卷」卡片与学习统计趋势圆点可 Tab 聚焦/回车进入、底部导航与更多抽屉带 `aria-current`/`aria-expanded`/`aria-haspopup`（6.9.67）
- 首页艺术化改版「墨蓝星轨 · 书灯一点」（6.9.68）：深墨蓝星轨 Hero（衬线标题「把题海，读成星图」、动态日期眉题、暖金主 CTA、细网格/暖光/内联 SVG 星轨纯装饰）+ 纸感四卡（色调图标、顶部色条、01–04 序号水印）+ 暖金「今日书桌」；桌面容器查询 4 列、中等宽度 2×2、移动单列；纯 CSS + 内联 SVG，无外部图片/字体或新依赖
- 数学公式 KaTeX 渲染，兼容题库里大量「伪 LaTeX」写法（`√(x+1)`、`∫_1^2`、`lim_(x→0)`、`x2` 等），并支持 `$...$` 行内公式；`\begin{...}...\end{...}` 环境块整段渲染（6.9.65）
- 每题可「报错」，可在「我的反馈」查看处理进度

**管理侧**
- 题库：增删改查、**服务端分页**（`page`/`page_size`；不带分页参数仍返回旧裸数组）与按关键词/学科/知识点/题型/难度/审核状态的服务端筛选、知识点挂接
- **网页导入**：管理员上传 `.jsonl` / `.json` / `.csv`，先「校验预览」再「确认导入」；5 MB / 2000 行上限、学科必须与文件一致、按 `content_hash` 幂等、逐行失败原因可见、导入时给出**近似题提示**（只提示不拦截）；上传全程内存解析，不落临时文件
- 审核流：`needs_review` → `approved`，只有审核通过**且**已发布的题才进入抽题池
- **出卷规则**：管理员可按学科配置每日题量、题型与难度配比（含生效期、版本冲突检测、变更审计与只读预览）；有生效规则时优先于默认算法
- **反馈管理**：题目报错的状态机（待处理 / 处理中 / 已解决 / 已忽略）、管理员回复、内部备注、处理历史
- 学科、知识点管理；导入批次可追溯
- 登录审计日志（只记录不锁 IP）、`/admin/` 可限制为仅局域网访问

**账号**
- 注册三档开关：`closed` / **`invite`（默认，需邀请码）** / `open`（可自助注册，但需管理员启用）
- 开放注册不等于开放权限：新用户只能看题、答题、报错、用错题本/专项练习/学习统计，不能改题、不能导入、进不了 `/admin/`
- 用户隔离：普通用户只能看到自己的重练卷/练习卷、作答记录、错题与反馈

**导入流水线**（`scripts/extract/`）
- PDF 页 → 渲染 PNG → OCR → 结构化 JSONL → 幂等导入
- 质量闸门：答案必须在选项内、选项 label 唯一、题干无乱码、内容指纹去重
- 只读近重复扫描：`manage.py find_near_duplicates`（指纹骨架 + 3-gram 倒排索引，输出完全重复 / 高度相似 / 答案不一致清单）

## 快速开始

```bash
# 1) 后端
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000

# 2) 前端（另开终端）
cd frontend
npm install
npm run dev            # http://127.0.0.1:5173 ，/api 已代理到 8000
```

首次使用需要在 Django Admin（`/admin/`）里建学科、导入题目，并给账号授权。

## 生产部署

单端口、无反向代理的最小形态：

```bash
# 构建前端
cd frontend && npm run build          # 产物在 frontend/dist
cp -r dist ../frontend_dist           # WhiteNoise 从这里托管 SPA

# 后端（原生 TLS，uvicorn 直接监听 8443）
export SMARTQUIZ_PROD_SECRET_KEY=...   # 其余变量见 .env.example
cd backend
../.venv/bin/uvicorn config.prod_asgi:application \
  --host 0.0.0.0 --port 8443 \
  --ssl-keyfile /path/server.key --ssl-certfile /path/server.crt
```

- 静态资源与 SPA 路由由 WhiteNoise 托管（`WHITENOISE_ROOT = frontend_dist`）
- `config/prod_urls.py` 里 SPA fallback 保证前端路由刷新不 404
- 每日出卷与备份建议用 cron：

```cron
5 0 * * *   cd /srv/smartquiz/backend && ../.venv/bin/python manage.py generate_daily_paper
30 3 * * *  sqlite3 /srv/smartquiz/data/db.sqlite3 ".backup '/srv/smartquiz/data/backups/db-$(date +\%Y\%m\%d).sqlite3'"
```

> 也可以把 TLS 交给 nginx / Caddy，再反代到 8443。此时设置 `SMARTQUIZ_PUBLIC_HTTPS_HOSTS`，应用会把这些 Host 的请求强制按 HTTPS 处理（否则 DRF 的 CSRF Referer 兜底会失效）。

## 配置

所有部署相关的值都走环境变量，仓库里不硬编码任何主机名或路径。完整清单见 [`.env.example`](.env.example)。

| 变量 | 说明 |
|---|---|
| `SMARTQUIZ_PROD_SECRET_KEY` | **必填**，缺失直接 KeyError（不兜底默认值） |
| `SMARTQUIZ_ALLOWED_HOSTS` | 逗号分隔，默认 `127.0.0.1,localhost` |
| `SMARTQUIZ_CSRF_TRUSTED_ORIGINS` | 必须带 scheme |
| `SMARTQUIZ_PUBLIC_HTTPS_HOSTS` | 经上游 TLS 终结的 Host，请求强制 HTTPS |
| `SMARTQUIZ_ADMIN_LAN_ONLY` / `SMARTQUIZ_ADMIN_LAN_NETWORKS` | 限制 `/admin/` 仅内网 |
| `SMARTQUIZ_DB_PATH` | SQLite 路径，默认 `<repo>/data/db.sqlite3` |
| `SMARTQUIZ_REGISTRATION_MODE` | `closed` / `invite`（默认）/ `open` |
| `SMARTQUIZ_INVITE_CODE` | 邀请码；留空时 `invite` 自动退化为 `closed` |

## 项目结构

```
backend/
  config/               settings / settings_prod / urls / prod_urls / asgi
  apps/questions/       唯一业务 app
    models.py           Subject / KnowledgePoint / Question / QuestionOption
                        ImportBatch / DailyPaper / PaperQuestion / AnswerRecord
                        QuestionReport / QuestionReportLog
                        DailyPaperRule / DailyPaperRuleLog / WrongQuestion
    views/              题库、试卷、答题、报错、错题本、专项练习、统计、规则 API（包；common/subjects/questions/papers/reports/rules/imports/wrong_book/practice/stats + __init__ 重导出）
    auth_views.py       登录 / 退出 / 注册 / CSRF / 当前用户
    paper_service/      每日卷生成（包；core/selection/status/generation/retest/practice + __init__ 重导出；按学科、幂等、规则优先、30 天去重）
    paper_selection.py  默认抽题（难度配比、fresh/reused）
    math_paper_selection.py / c_paper_selection.py   数学 19 题 / C 30 题标准卷分区抽题
    rule_selection.py / rule_service.py              自定义出卷规则（最大流抽题、版本、审计）
    answer_service.py   判分（客观题自动判、填空/解答自评）
    wrong_book_service.py  错题沉淀 / 掌握度 / 重练
    stats_service.py    学习统计聚合（趋势 / 薄弱知识点 / 重练进度）
    dashboard_service.py  首页汇总（单请求聚合四卡片）
    slow_request.py     慢请求日志中间件（>500ms 写 WARNING 到 smartquiz.slow）
    feedback_service.py 报错反馈状态机与处理历史
    paper_report_service.py  提交后反馈报告
    import_service.py   CLI 与网页导入共用的校验/写库核心
    duplication_service.py  近似题查重（指纹骨架 + 3-gram 倒排索引，只读）
    serializers.py      含「解锁前不返回答案」的答案序列化
    admin_lan_guard.py  /admin/ 仅内网
    login_rate.py / register_rate.py   登录只审计 / 注册限速
    proxy_scheme.py     上游 TLS 终结时强制识别 HTTPS
    kp_rules.json       知识点自动挂接规则
  apps/questions/migrations/     0001 ~ 0016
frontend/
  src/views/            Dashboard / DailyPaper / QuestionBank / WrongBook /
                        Practice / Stats / Feedback / PaperRules / ...
  src/components/       MathText（KaTeX 懒加载）、ReportDialog、PaperReportDialog、ViewSkeleton（骨架屏）
  src/utils/            mathNormalize（伪 LaTeX 归一化）、textClean、dashboard、breakpoint（统一断点 768）等纯函数
  src/styles/           全局样式（mobile.css：≤768px 弹窗全屏）
  tests/                纯函数单测（node:test）
scripts/
  extract/              PDF → PNG → OCR → JSONL → 导入
  verify/               Playwright 页面验收脚本
  ops/                  运维脚本（备份、出卷、告警）
docs/                   公开文档（API / 架构 / 数据模型 / 导入流水线 / 测试）
.github/workflows/       GitHub Actions CI：后端检查/迁移漂移/474 项单测 + 前端 165 项单测/构建
```

## 题目导入

四段式流水线，每段都可独立重跑（幂等）：

```bash
python scripts/extract/a_render.py --pdf book.pdf --pages 1-50 --out _work/pages
python scripts/extract/b_ocr.py    --pages _work/pages --out _work/ocr --dpi 200
python scripts/extract/c_structure.py --pdf book.pdf --subject 数学 \
    --pages _work/ocr --answers-file answers.json --out out.jsonl
python backend/manage.py import_questions --file out.jsonl --dry-run
```

关键设计：
- `a_render` 只负责渲染，`b_ocr` 只认页图 → 换 OCR 引擎不用动结构层
- `c_structure` 带质量闸门，宁缺毋滥（答案不在选项里、label 重复、题干过短一律拒绝）
- `d_import` / `import_questions` 用 `content_hash` 做幂等去重，支持 `--dry-run` 与分批事务
- 导入时可给出近似题提示（指纹骨架相似度，默认阈值 0.9），只提示不拦截

详见 [`docs/question-pipeline.md`](docs/question-pipeline.md)。

## 测试

```bash
cd backend && .venv/bin/python manage.py test apps.questions   # 474 项
cd frontend && node --test tests/*.test.mjs                    # 165 项
```

后端测试覆盖认证/权限/抽题/答题/导入/反馈/错题本/专项练习/学习统计/近似查重/出卷规则/首页汇总；
前端单测用 Node 内置 `node:test`，不引入额外依赖。详见 [`docs/testing.md`](docs/testing.md)。

CI：GitHub Actions 在每次 push / PR / 手动触发时执行上面两组检查——后端 Python 3.13（`check`、`makemigrations --check --dry-run`、`manage.py test apps.questions --noinput`，474 项）与前端 Node 22（`npm ci`、`node --test tests/*.test.mjs` 165 项、`npm run build`），配置见 `.github/workflows/ci.yml`。

## 数学公式渲染

题库里的公式是「人写出来的伪 LaTeX」，不是标准 LaTeX。`MathText` 组件在渲染前做归一化：

| 输入 | 输出 |
|---|---|
| `√(1+x²)` | `\sqrt{1+x^{2}}` |
| `⁴√(x+5)` | `\sqrt[4]{x+5}` |
| `∫_0^3 dx/√(2x+1)` | `\int_{0}^{3}` … |
| `lim_(x→0)` / `lim f(x)` | `\lim_{x\to 0}` / `\lim{} f(x)` |
| `F(x2)-F(x1)` | `F(x_{2})-F(x_{1})` |
| `$x^2+1$` | 行内公式（单 `$` 成对，不跨行） |

归一化是纯字符串处理，失败时静默降级为纯文本，绝不抛错、绝不白屏。

## 已知限制

- SQLite 单文件：适合家庭 / 小团队，不适合高并发写入
- 注册 / 登录限速按 `REMOTE_ADDR`：若部署在反向代理后面，所有公网用户可能共享同一份额度
- 默认卷型固定：数学 19 题（8 单选 + 5 填空 + 6 解答）、C 程序设计 30 题（10 单选 + 10 填空 + 6 程序阅读 + 4 程序设计）、其余 6/10/4 共 20 题；如需其它配比请用管理员「出卷规则」按学科自定义
- OCR 抽取的题目需要人工审核：代码题可能出现大括号丢失、`!=` 变 `=` 等识别错误，界面提供「报错」入口用于收集
- 近似题查重是字符级指纹相似度，不是语义向量查重；只提示不自动合并/删除题目

## License

[MIT](LICENSE)
