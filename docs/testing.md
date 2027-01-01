# 测试

## 后端

```bash
cd backend
.venv/bin/python manage.py test apps.questions
```

474 项（约 5–6 分钟，完整跑在临时测试库上），按测试文件覆盖：

- 认证与 CSRF（登录、登出、错误口令、Referer 兜底、上游 TLS 场景）
- 权限边界（匿名读试卷、普通用户改题、管理员接口 403/401）
- 用户隔离（普通用户只能看到自己的重练卷/练习卷、作答、错题、反馈）
- 抽题与组卷（难度配比、30 天去重、学科隔离、数学 19 题、C 30 题、历史卷快照）
- 自定义出卷规则（按学科配置、版本冲突、生效期、审计日志、只读预览）
- 答题与解锁（解锁前不返回答案、重复提交、判分、填空/解答自评）
- 提交后反馈报告（解锁前只给完成情况、未解锁不泄露答案）
- 错题本与重练（自动沉淀、连续答对 2 次掌握、重练卷生成与可见性）
- 专项练习（按学科/知识点/题型/难度/关键词/手动选题组卷、结果计入错题本）
- 学习统计（趋势、薄弱知识点、重练进度）
- 首页汇总（`/api/dashboard/summary/`：单请求聚合四卡片、窗口边界与解锁过滤、匿名 401）
- 状态接口轻量模式（`/api/papers/status/?brief=1`：顶层与完整模式同口径、已有卷/非今日不预演、今日无卷学科补预演、练习卷/重练卷不串入）
- 题库服务端分页与筛选（分页结构、旧裸数组兼容、各筛选参数、非法参数 400、非管理员脱敏）
- 慢请求日志中间件（超阈值 WARNING 含方法/路径/状态码/耗时/用户 ID、低于阈值不写、静态资源跳过）与迁移 0016 复合索引存在性
- 模块拆分契约（`views/` 与 `paper_service/` 包结构、重导出名称、路由反向、关键 patch 目标）
- 导入（幂等去重、分批事务、质量闸门；网页导入的大小/行数/学科一致/权限）
- 近似题查重（指纹骨架、阈值边界、完全重复/高度相似/答案不一致、只读不拦截）
- 报错反馈（重复提交、状态机流转、管理员回复/内部备注/处理历史）
- 注册（三档开关、邀请码、防枚举、限速、CSRF、新用户无管理权限）
- 安全加固（`/admin/` 内网限制、登录审计、注册限速 429）
- 查询聚合与复用（首页我的作答、错题本汇总各单次条件聚合 SQL；报错/反馈分页参数复用 `common` 工具）（6.9.67）

约定：

- 测试库用 Django 默认的内存/临时 SQLite，**不碰生产库**；
- 需要临时文件时用 `_work/_test_tmp/`（Windows 下系统 TEMP 有时不可写）；
- 涉及时间的测试用 `override_settings` + 显式时间，不依赖 `freeze_time`。

## 前端

全部用 Node 内置 `node:test`，零额外依赖。只有 `tests/*.test.mjs` 是测试（`lim_real_samples.mjs` 是样本诊断脚本，`limSamples.mjs` 是样本加载器，`fixtures/lim_samples.json` 是公开仓库回退样本）：

```bash
cd frontend
node --test tests/*.test.mjs     # 165 项
# 或逐个：
node tests/mathNormalize.test.mjs      # 27 项：伪 LaTeX 归一化与环境块切分
node tests/feedbackRule.test.mjs       # 18 项：反馈状态机/文案
node tests/blankLine.test.mjs          # 13 项：题干空行/换行展示
node tests/importRegistration.test.mjs # 12 项：导入与注册的纯函数
node tests/wrongBook.test.mjs          # 12 项：错题本状态与文案
node tests/stats.test.mjs              # 11 项：学习统计格式化
node tests/paperReport.test.mjs        #  8 项：提交后反馈报告
node tests/practice.test.mjs           #  8 项：专项练习表单/校验
node tests/textClean.test.mjs          #  7 项：解析清洗、时间格式、hash 截断
node tests/accessibility.test.mjs      #  7 项：无障碍与交互语义/自动聚焦/窄屏顶栏
node tests/dailyPaperDesktop.test.mjs  #  6 项：桌面整卷平铺
node tests/dashboard.test.mjs          #  7 项：首页四卡片与四态文案/主副文案拆分
node tests/questionBank.test.mjs       #  5 项：题库分页参数/响应归一/删空回退
node tests/frontendPerf.test.mjs       #  5 项：KaTeX 懒加载/Element Plus 按需/断点统一/弹窗全屏/骨架屏
node tests/nearDuplicate.test.mjs      #  5 项：近似题提示展示
node tests/apiError.test.mjs           #  5 项：错误提示提取与超时/网络区分
node tests/questionCopy.test.mjs       #  4 项：题目一键复制文本
node tests/mathTextLayout.test.mjs     #  4 项：公式排版/行高与环境块切分
node tests/optionLineHeight.test.mjs   #  1 项：选项行高（防公式重叠）
```

`blankLine.test.mjs` 的 lim 样本优先读本地 `_work/review/lim_samples.json`（生产导出，不入库）；公开仓库 / CI 没有 `_work` 时自动回退到 `tests/fixtures/lim_samples.json` 合成样本（同字段/题号结构），两条路径均为 165 项。

覆盖的重点：

- `√(…)`、`⁴√(…)`、`∫_a^b`、`lim_(…)`、裸 `lim`、`x2 → x_{2}`、Unicode 上标
- 合法 LaTeX 不被二次破坏（`\sqrt{1+x}` 原样保留）
- 归一化失败降级为纯文本、不抛错
- 解析清洗只删来源备注，不误删正文
- 导入文件名/大小/行数的前端前置判断；注册表单的邀请码必填、确认密码一致
- 首页汇总的 loading / error / 匿名 / 正常四态，解锁倒计时只在未解锁时走表
- 题库列表查询参数映射（keyword→search、空值不传）、分页响应归一（含旧裸数组降级）、删空当前页回退页码

> 注意：`node --test` 在某些沙箱里会因 spawn 限制失败（`EPERM`），
> 直接 `node tests/xxx.test.mjs` 即可。

## 页面级验证

`scripts/verify/*.cjs` 用 Playwright（`channel: 'msedge'`）打开真实页面，检查
KaTeX 是否渲染、有无 `katex-error`、选项是否被裁切、移动端卡片/弹窗布局等。需要先起 dev server：

```bash
cd frontend && npm run dev      # 127.0.0.1:5173
node scripts/verify/math-view-integration.cjs
```

## 线上只读登录态实访（6.9.66）

除本地 dev server 验证外，6.9.66 起还对正式站做了一次**真实登录态、只读**的页面实访
（Playwright 驱动 Edge，桌面 1366×900）：用普通测试账号登录后依次检查首页四卡片、
每日试卷（今日数学卷 KaTeX 节点与 0 错误、历史卷页面加载）、统计 / 错题本 / 我的反馈，
并核对登录态下关键 API（题目详情脱敏、试卷列表/状态、作答、报告等）全部 200、
正式站下发的 `MathText` chunk 含环境块切分正则；全程不提交作答与反馈，
仅产生 `last_login` 与会话记录两条写入。14 项断言全部通过。

## 无障碍与正式站移动视口实访（6.9.67）

- 前端单测新增 `accessibility.test.mjs`（7 项：文档语言/标题/主题色、首页可聚焦卡片、趋势图键盘与 aria、移动导航、skip-link、`prefers-reduced-motion`、登录/注册自动聚焦与窄屏顶栏）与 `apiError.test.mjs`（5 项），`dashboard.test.mjs` 增至 7 项，前端合计 165 项；后端新增查询聚合与分页参数复用测试，全量 474 项。
- 正式站只读实访扩展到**桌面 1366×900 + 移动 390×844**：匿名首页 HTML/CSS（`prefers-reduced-motion`、`.skip-link`）、移动登录页与注册页卡片宽度与自动聚焦、登录后首页四卡等高/图标/主副文案、skip-link 键盘跳转、今日数学卷 KaTeX、历史卷、统计空态、错题本、我的反馈、移动端卡片单列与底部导航 aria、窄屏顶栏（副标题/角色标签隐藏、用户名截断、退出按钮完整可见）与更多抽屉，共 18 项断言全部通过；实访不提交作答/反馈，仅产生登录会话写入。

## 首页艺术化改版验收（6.9.68）

- 仅改 `frontend/src/views/DashboardView.vue` 与 `frontend/tests/accessibility.test.mjs` 既有测试块断言（不新增测试项），无新依赖、无后端/迁移改动；前端单测 **165 项**全通过，`npm run build` 产出 dist 119 个文件。
- 本地独立布局验收（`_work/6.9.68/verify_home.cjs`，5/5）：1366×900 四卡同一行等高 148px、欢迎卡正文单行；1280 四列；1024 2×2；390×844 单列 366×128、无横向溢出、星轨装饰隐藏、副文案两行均衡、欢迎卡滚动到底不被底栏遮挡。
- 正式站只读实访（桌面 1366×900 + 移动 390×844）18 项断言全部通过：新增 Hero 标题/动态日期眉题/暖金 CTA 与刷新按钮/渐变背景/衬线字体/SVG `aria-hidden`/欢迎文案单行等视觉与无障碍检查，卡片等高与既有交互保持；仅产生登录会话写入，不提交作答/反馈。