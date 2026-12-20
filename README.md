# SmartQuiz · 智能刷题系统

一个自托管的「每日刷题」系统：每个学科每天自动生成一份试卷（C 程序设计 20 题；数学对齐山西专升本真题结构，19 题 = 8 单选 + 5 填空 + 6 解答），答题后 30 分钟解锁答案与解析。

为家庭 / 小团队自用而写——单机部署、单端口 HTTPS、SQLite 存储，不需要 Redis、Celery 或任何外部服务。

```
Django 5.2 + DRF   ·   Vue 3 + Vite + Element Plus   ·   SQLite   ·   KaTeX
```

## 功能

**答题侧**
- 每日试卷按学科独立生成（每科一份，互不干扰），难度配比 6 简单 / 10 中等 / 4 困难
- 答题后 **30 分钟解锁**答案解析，答案接口在解锁前不返回任何答案字段
- 填空题与解答题答题时无需填写答案，由作答人选择「我答对了 / 我答错了」自评对错
- 电脑端整卷平铺显示（只显示题干与作答区），每份试卷只需点一次「提交试卷」，提交后仍可修改再提交
- 数学公式 KaTeX 渲染，兼容题库里大量「伪 LaTeX」写法（`√(x+1)`、`∫_1^2`、`lim_(x→0)`、`x2` 等）
- 每题可「报错」，反馈进入后台待处理列表

**管理侧**
- 题库：增删改查、按学科/题型/难度/审核状态筛选、知识点挂接
- **网页导入**：管理员上传 `.jsonl` / `.json` / `.csv`，先「校验预览」再「确认导入」；5 MB / 2000 行上限、学科必须与文件一致、按 `content_hash` 幂等、逐行失败原因可见（上传全程内存解析，不落临时文件）
- 审核流：`needs_review` → `approved`，只有审核通过**且**已发布的题才进入抽题池
- 学科、知识点管理；导入批次可追溯
- 登录审计日志（只记录不锁 IP）、`/admin/` 可限制为仅局域网访问

**账号**
- 注册三档开关：`closed` / **`invite`（默认，需邀请码）** / `open`（可自助注册，但需管理员启用）
- 开放注册不等于开放权限：新用户只能看题、答题、报错，不能改题、不能导入、进不了 `/admin/`

**导入流水线**（`scripts/extract/`）
- PDF 页 → 渲染 PNG → OCR → 结构化 JSONL → 幂等导入
- 质量闸门：答案必须在选项内、选项 label 唯一、题干无乱码、内容指纹去重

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
    models.py           Question / Option / Subject / KnowledgePoint
                        DailyPaper / PaperQuestion / AnswerRecord
                        ImportBatch / QuestionReport
    views.py            题库、试卷、答题、报错 API
    paper_service.py    抽题与组卷（难度配比、30 天去重、学科隔离）
    serializers.py      含「解锁前不返回答案」的答案序列化
    admin_lan_guard.py  /admin/ 仅内网
    login_rate.py       登录审计（只记录，不锁 IP）
    proxy_scheme.py     上游 TLS 终结时强制识别 HTTPS
    kp_rules.json       知识点自动挂接规则
  apps/questions/migrations/     0001 ~ 0012
  apps/questions/import_service.py  CLI 与网页导入共用的校验/写库核心
frontend/
  src/views/            QuestionBank / DailyPaper / Dashboard / ...
  src/components/       MathText（KaTeX）、ReportDialog
  src/utils/            mathNormalize（伪 LaTeX 归一化）、textClean
  tests/                纯函数单测（node:test）
scripts/
  extract/              PDF → PNG → OCR → JSONL → 导入
  verify/               Playwright 页面验证
docs/                   设计文档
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

详见 [`docs/question-pipeline.md`](docs/question-pipeline.md)。

## 测试

```bash
cd backend && .venv/bin/python manage.py test apps.questions      # 222 项
cd frontend
node tests/mathNormalize.test.mjs        # 20 项：伪 LaTeX 归一化
node tests/textClean.test.mjs            #  7 项：解析清洗、时间、hash
node tests/importRegistration.test.mjs   # 12 项：导入与注册的纯函数
node tests/optionLineHeight.test.mjs     #  1 项：选项行高（防公式重叠）
```

前端单测用 Node 内置 `node:test`，不引入额外依赖。

## 数学公式渲染

题库里的公式是「人写出来的伪 LaTeX」，不是标准 LaTeX。`MathText` 组件在渲染前做归一化：

| 输入 | 输出 |
|---|---|
| `√(1+x²)` | `\sqrt{1+x^{2}}` |
| `⁴√(x+5)` | `\sqrt[4]{x+5}` |
| `∫_0^3 dx/√(2x+1)` | `\int_{0}^{3}` … |
| `lim_(x→0)` / `lim f(x)` | `\lim_{x\to 0}` / `\lim{} f(x)` |
| `F(x2)-F(x1)` | `F(x_{2})-F(x_{1})` |

归一化是纯字符串处理，失败时静默降级为纯文本，绝不抛错、绝不白屏。

## 已知限制

- SQLite 单文件：适合家庭 / 小团队，不适合高并发写入
- 注册限速按 `REMOTE_ADDR`：若部署在反向代理后面，所有公网用户可能共享同一份额度
- C 程序设计每份 20 题、数学每份 19 题（8 单选 + 5 填空 + 6 解答），固定难度/考点配比，暂不支持自定义模板
- OCR 抽取的题目需要人工审核：代码题可能出现大括号丢失、`!=` 变 `=` 等识别错误，界面提供「报错」入口用于收集
- 未实现错题本与学习统计

## License

[MIT](LICENSE)
