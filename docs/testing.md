# 测试

## 后端

```bash
cd backend
.venv/bin/python manage.py test apps.questions
```

222 项，覆盖：

- 认证与 CSRF（登录、登出、错误口令、Referer 兜底、上游 TLS 场景）
- 权限边界（匿名读试卷、普通用户改题、管理员接口 403/401）
- 抽题与组卷（难度配比、30 天去重、学科隔离、题量不足跳过、历史卷快照）
- 答题与解锁（解锁前不返回答案、重复提交、判分）
- 导入（幂等去重、分批事务、质量闸门；网页导入的大小/行数/学科一致/权限）
- 报错反馈（重复提交、状态流转、`handled_at`）
- 注册（三档开关、邀请码、防枚举、限速、CSRF、新用户无管理权限）
- 安全加固（`/admin/` 内网限制、登录审计、登录限速已移除后的行为）

约定：

- 测试库用 Django 默认的内存/临时 SQLite，**不碰生产库**；
- 需要临时文件时用 `_work/_test_tmp/`（Windows 下系统 TEMP 有时不可写）；
- 涉及时间的测试用 `override_settings` + 显式时间，不依赖 `freeze_time`。

## 前端

```bash
cd frontend
node tests/mathNormalize.test.mjs      # 20 项：伪 LaTeX 归一化
node tests/textClean.test.mjs          #  7 项：解析清洗、时间格式、hash 截断
node tests/importRegistration.test.mjs # 12 项：导入与注册的纯函数
node tests/optionLineHeight.test.mjs   #  1 项：选项行高（防公式重叠）
```

合计 40 项，用 Node 内置 `node:test`，零额外依赖。

覆盖的重点：

- `√(…)`、`⁴√(…)`、`∫_a^b`、`lim_(…)`、裸 `lim`、`x2 → x_{2}`、Unicode 上标
- 合法 LaTeX 不被二次破坏（`\sqrt{1+x}` 原样保留）
- 归一化失败降级为纯文本、不抛错
- 解析清洗只删来源备注，不误删正文
- 导入文件名/大小/行数的前端前置判断；注册表单的邀请码必填、确认密码一致

> 注意：`node --test` 在某些沙箱里会因 spawn 限制失败（`EPERM`），
> 直接 `node tests/xxx.test.mjs` 即可。

## 页面级验证

`scripts/verify/*.cjs` 用 Playwright（`channel: 'msedge'`）打开真实页面，检查
KaTeX 是否渲染、有无 `katex-error`、选项是否被裁切。需要先起 dev server：

```bash
cd frontend && npm run dev      # 127.0.0.1:5173
node scripts/verify/math-view-integration.cjs
```
