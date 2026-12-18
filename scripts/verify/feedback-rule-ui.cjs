// 6.9.42 / 6.9.43 前端界面验证（Playwright + API mock；不连接真实后端/数据库）
// 覆盖：反馈管理、出卷规则、我的反馈 在 4 个视口下的溢出/遮挡/核心交互。
const assert = require('assert')
const fs = require('fs')
const { chromium } = require('C:/Users/29804/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright')

const BASE = 'http://127.0.0.1:5173'
const SHOTS = 'D:/project_AI/SmartQuiz/_work/6.9.42_43/shots'
fs.mkdirSync(SHOTS, { recursive: true })

const NOW = '2026-12-18T10:00:00Z'
const VIEWPORTS = [
  { tag: '375x667', width: 375, height: 667 },
  { tag: '390x844', width: 390, height: 844 },
  { tag: '393x852', width: 393, height: 852 },
  { tag: '1440x900', width: 1440, height: 900 },
]

function reportRow(id, overrides = {}) {
  return {
    id,
    question: 100 + id,
    question_content: `第 ${id} 题：设函数 f(x)=x²+2x，求 f'(x) 在 x=1 处的值。`,
    subject_id: 1,
    subject_name: '数学',
    user: 2,
    username: 'reader',
    reason_type: 'answer',
    reason_type_label: '题目答案错误',
    detail: '答案与解析不一致，请核实。',
    suggested_answer: 'A',
    status: 'new',
    workflow_status: 'pending',
    status_label: '待处理',
    admin_reply: '',
    internal_note: '旧内部备注不应出现在用户端',
    created_at: NOW,
    updated_at: NOW,
    handled_at: null,
    handled_by: null,
    handled_by_name: null,
    ...overrides,
  }
}

function adminLog(id, overrides = {}) {
  return {
    id,
    action: 'status',
    action_label: '状态变更',
    from_status: 'pending',
    from_status_label: '待处理',
    to_status: 'processing',
    to_status_label: '处理中',
    opinion: '',
    internal_note: '',
    operator_name: 'admin',
    created_at: NOW,
    ...overrides,
  }
}

function makeState() {
  const report1 = reportRow(1, { status: 'new', workflow_status: 'pending' })
  const report2 = reportRow(2, {
    status: 'processing',
    workflow_status: 'processing',
    status_label: '处理中',
    admin_reply: '管理员已核实，题目答案正在修正中。',
  })
  const report3 = reportRow(3, {
    status: 'fixed',
    workflow_status: 'resolved',
    status_label: '已解决',
    admin_reply: '答案已修正，感谢反馈。',
    handled_by_name: 'admin',
    handled_at: NOW,
  })
  const rule = {
    id: 1,
    subject_id: 1,
    subject_name: '数学',
    name: '数学规则',
    total_questions: 6,
    type_counts: { single: 3, multiple: 1, judgment: 1, fill: 1, short_answer: 0 },
    difficulty_counts: { '1': 2, '2': 3, '3': 1 },
    is_enabled: true,
    effective_from: null,
    effective_until: null,
    note: '',
    version: 2,
    created_by_name: 'admin',
    updated_by_name: 'admin',
    created_at: NOW,
    updated_at: NOW,
  }
  const beforeRule = {
    ...rule,
    total_questions: 5,
    type_counts: { single: 3, multiple: 0, judgment: 1, fill: 1, short_answer: 0 },
    difficulty_counts: { '1': 2, '2': 2, '3': 1 },
    version: 1,
  }
  const preview = {
    subject_id: 1,
    subject_name: '数学',
    paper_date: '2026-12-18',
    configured: true,
    total_questions: 6,
    total_required: 6,
    available_total: 30,
    dedup_excluded: 4,
    by_type: {
      single: { label: '单选题', target: 3, fresh_candidates: 10, used_excluded: 2, available: 8, selected: 3, missing: 0 },
      multiple: { label: '多选题', target: 1, fresh_candidates: 5, used_excluded: 1, available: 4, selected: 1, missing: 0 },
      judgment: { label: '判断题', target: 1, fresh_candidates: 5, used_excluded: 1, available: 4, selected: 1, missing: 0 },
      fill: { label: '填空题', target: 1, fresh_candidates: 5, used_excluded: 0, available: 5, selected: 1, missing: 0 },
      short_answer: { label: '简答题', target: 0, fresh_candidates: 5, used_excluded: 0, available: 5, selected: 0, missing: 0 },
    },
    by_difficulty: {
      '1': { label: '简单', target: 2, fresh_candidates: 10, history_candidates: 1, used_excluded: 1, available: 10, selected: 2, missing: 0, reused: 0 },
      '2': { label: '中等', target: 3, fresh_candidates: 12, history_candidates: 2, used_excluded: 2, available: 12, selected: 3, missing: 0, reused: 0 },
      '3': { label: '困难', target: 1, fresh_candidates: 8, history_candidates: 1, used_excluded: 1, available: 8, selected: 1, missing: 0, reused: 0 },
    },
    cells: {},
    can_generate: true,
    missing_total: 0,
    max_assignable: 6,
    message: '已按规则抽取 6 题',
    has_paper: false,
    paper_id: null,
    rule: {
      name: '数学规则',
      total_questions: 6,
      type_counts: { single: 3, multiple: 1, judgment: 1, fill: 1, short_answer: 0 },
      difficulty_counts: { '1': 2, '2': 3, '3': 1 },
      is_enabled: true,
      effective_from: null,
      effective_until: null,
      note: '',
    },
  }
  return {
    reports: [report1, report2, report3],
    reportDetails: {
      1: {
        ...report1,
        question_snapshot: {
          question_id: 101,
          content: report1.question_content,
          question_type: 'single',
          question_type_label: '单选题',
          difficulty: 2,
          answer: { B: true },
          explanation: 'f\'(x)=2x+2，在 x=1 处为 4。',
          status: 'published',
          review_status: 'approved',
          subject_id: 1,
          subject_name: '数学',
          options: [
            { label: 'A', content: '2' },
            { label: 'B', content: '4' },
          ],
          knowledge_points: [{ id: 1, name: '导数与微分' }],
        },
        logs: [adminLog(1, { to_status: '', to_status_label: '', opinion: '', internal_note: '初始登记' })],
      },
    },
    myRow1: reportRow(1),
    myRow2: reportRow(2, {
      status: 'processing',
      workflow_status: 'processing',
      status_label: '处理中',
      admin_reply: '管理员已核实，题目答案正在修正中。',
    }),
    myDetail: {
      ...reportRow(1),
      admin_reply: '管理员已核实，题目答案正在修正中。',
      logs: [
        {
          id: 11,
          action: 'status',
          action_label: '状态变更',
          from_status: 'pending',
          from_status_label: '待处理',
          to_status: 'processing',
          to_status_label: '处理中',
          opinion: '',
          created_at: NOW,
        },
        {
          id: 12,
          action: 'reply',
          action_label: '处理意见',
          from_status: 'processing',
          from_status_label: '处理中',
          to_status: 'processing',
          to_status_label: '处理中',
          opinion: '管理员已核实，题目答案正在修正中。',
          created_at: NOW,
        },
      ],
      question_snapshot: {
        question_id: 101,
        content: reportRow(1).question_content,
        question_type: 'single',
        question_type_label: '单选题',
        difficulty: 2,
        subject_id: 1,
        subject_name: '数学',
        options: [
          { label: 'A', content: '2' },
          { label: 'B', content: '4' },
        ],
        knowledge_points: [{ id: 1, name: '导数与微分' }],
      },
    },
    rules: { 1: rule },
    beforeRule,
    ruleLogs: [
      {
        id: 1,
        rule_id: 1,
        subject_name: '数学',
        version: 2,
        action: 'update',
        action_label: '修改规则',
        operator_name: 'admin',
        before: beforeRule,
        after: rule,
        note: '调整题量与题型分布',
        created_at: NOW,
      },
    ],
    preview,
    requests: [],
  }
}

async function setupPage(browser, viewport, isAdmin, state) {
  const ctx = await browser.newContext({ viewport, ignoreHTTPSErrors: true })
  const page = await ctx.newPage()
  const errors = []
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(msg.text())
  })
  page.on('pageerror', (err) => errors.push('PAGEERROR: ' + err.message))

  // 模拟失败场景（如需要由 state.failNext 控制）
  // eslint-disable-next-line no-unused-vars
  const failFlags = state.failFlags || {}

  await page.route(/^http:\/\/127\.0\.0\.1:5173\/api\//, async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const pathname = url.pathname
    const method = req.method()
    let body = null
    try {
      body = req.postData() ? JSON.parse(req.postData()) : null
    } catch {
      body = req.postData()
    }
    state.requests.push({ method, pathname, query: Object.fromEntries(url.searchParams), body })

    const json = (data, status = 200) =>
      route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) })

    if (pathname === '/api/auth/csrf/') return json({ detail: 'ok' })
    if (pathname === '/api/auth/me/') {
      return json({
        user: {
          id: isAdmin ? 1 : 2,
          username: isAdmin ? 'admin' : 'reader',
          is_staff: isAdmin,
          is_superuser: false,
          is_active: true,
          display_name: isAdmin ? '管理员' : '读者',
        },
      })
    }
    if (pathname === '/api/subjects/') {
      return json([
        { id: 1, name: '数学', description: '', is_active: true },
        { id: 2, name: '英语', description: '', is_active: true },
      ])
    }

    // ---- 反馈管理 ----
    if (pathname === '/api/question-reports/summary/') {
      return json({ total: 12, pending: 5, processing: 3, resolved: 3, rejected: 1 })
    }
    if (pathname === '/api/question-reports/' && method === 'GET') {
      const pageNo = Number(url.searchParams.get('page') || 1)
      const pageSize = Number(url.searchParams.get('page_size') || 10)
      let rows = state.reports.slice()
      const status = url.searchParams.get('status')
      if (status) {
        const map = { pending: 'pending', processing: 'processing', resolved: 'resolved', rejected: 'rejected' }
        rows = rows.filter((r) => r.workflow_status === map[status])
      }
      const start = (pageNo - 1) * pageSize
      return json({
        count: rows.length,
        page: pageNo,
        page_size: pageSize,
        total_pages: Math.ceil(rows.length / pageSize),
        results: rows.slice(start, start + pageSize),
      })
    }
    const reportMatch = pathname.match(/^\/api\/question-reports\/(\d+)\/$/)
    if (reportMatch) {
      const id = Number(reportMatch[1])
      if (method === 'GET') {
        return json(state.reportDetails[id] || { ...reportRow(id), logs: [] })
      }
      if (method === 'PATCH') {
        const detail = state.reportDetails[id] || { ...reportRow(id), logs: [] }
        const workflowMap = { pending: ['new', '待处理'], processing: ['processing', '处理中'], resolved: ['fixed', '已解决'], rejected: ['ignored', '已驳回'] }
        const [stored, label] = workflowMap[body.status] || [detail.status, detail.status_label]
        const prevWorkflow = detail.workflow_status
        const prevLabel = detail.status_label
        detail.status = stored
        detail.status_label = label
        detail.workflow_status = body.status
        detail.admin_reply = body.admin_reply
        detail.internal_note = body.internal_note
        detail.handled_by_name = 'admin'
        detail.handled_at = NOW
        const nextLogId = (detail.logs.reduce((m, l) => Math.max(m, l.id), 0) || 0) + 1
        if (prevWorkflow !== body.status) {
          detail.logs = detail.logs.concat({
            id: nextLogId,
            action: 'status',
            action_label: '状态变更',
            from_status: prevWorkflow,
            from_status_label: prevLabel,
            to_status: body.status,
            to_status_label: label,
            opinion: body.admin_reply,
            internal_note: body.internal_note,
            operator_name: 'admin',
            created_at: NOW,
          })
        } else if (body.admin_reply || body.internal_note) {
          detail.logs = detail.logs.concat({
            id: nextLogId,
            action: 'reply',
            action_label: '处理意见',
            from_status: body.status,
            from_status_label: label,
            to_status: body.status,
            to_status_label: label,
            opinion: body.admin_reply,
            internal_note: body.internal_note,
            operator_name: 'admin',
            created_at: NOW,
          })
        }
        const idx = state.reports.findIndex((r) => r.id === id)
        if (idx >= 0) state.reports[idx] = { ...state.reports[idx], ...detail }
        state.reportDetails[id] = detail
        return json(detail)
      }
    }

    // ---- 我的反馈 ----
    if (pathname === '/api/my/question-reports/' && method === 'GET') {
      const rows = [state.myRow2, state.myRow1]
      return json({ count: rows.length, page: 1, page_size: 10, total_pages: 1, results: rows })
    }
    const myMatch = pathname.match(/^\/api\/my\/question-reports\/(\d+)\/$/)
    if (myMatch) {
      return json(state.myDetail)
    }

    // ---- 出卷规则 ----
    if (pathname === '/api/paper-rules/preview/' && method === 'POST') {
      return json(state.preview)
    }
    if (pathname === '/api/paper-rules/' && method === 'GET') {
      const subject = url.searchParams.get('subject')
      const list = Object.values(state.rules).filter((r) => !subject || String(r.subject_id) === String(subject))
      return json(list)
    }
    if (pathname === '/api/paper-rules/' && method === 'POST') {
      const nextId = Math.max(0, ...Object.keys(state.rules).map(Number)) + 1
      const created = {
        id: nextId,
        subject_id: Number(body.subject),
        subject_name: '英语',
        name: body.name,
        total_questions: body.total_questions,
        type_counts: body.type_counts,
        difficulty_counts: body.difficulty_counts,
        is_enabled: body.is_enabled,
        effective_from: body.effective_from,
        effective_until: body.effective_until,
        note: body.note,
        version: 1,
        created_by_name: 'admin',
        updated_by_name: 'admin',
        created_at: NOW,
        updated_at: NOW,
      }
      state.rules[nextId] = created
      return json(created, 201)
    }
    const ruleMatch = pathname.match(/^\/api\/paper-rules\/(\d+)\/$/)
    if (ruleMatch) {
      const id = Number(ruleMatch[1])
      const rule = state.rules[id]
      if (!rule) return json({ code: 'RULE_NOT_FOUND', detail: '出卷规则不存在' }, 404)
      if (method === 'GET') return json(rule)
      if (method === 'PATCH') {
        if (body.version !== undefined && Number(body.version) !== rule.version) {
          return json({ code: 'RULE_VERSION_CONFLICT', detail: `规则已被其他管理员修改（当前版本 v${rule.version}），请刷新后重试` }, 409)
        }
        Object.assign(rule, {
          name: body.name,
          total_questions: body.total_questions,
          type_counts: body.type_counts,
          difficulty_counts: body.difficulty_counts,
          is_enabled: body.is_enabled,
          effective_from: body.effective_from,
          effective_until: body.effective_until,
          note: body.note,
          version: rule.version + 1,
          updated_by_name: 'admin',
          updated_at: NOW,
        })
        return json({ ...rule, updated: true })
      }
    }
    const historyMatch = pathname.match(/^\/api\/paper-rules\/(\d+)\/history\/$/)
    if (historyMatch) {
      return json(state.ruleLogs)
    }

    return json({})
  })
  return { ctx, page, errors }
}

async function noOverflow(page, label) {
  const data = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    cw: document.documentElement.clientWidth,
  }))
  assert.ok(data.sw <= data.cw + 1, `${label} 横向溢出 scrollWidth=${data.sw} clientWidth=${data.cw}`)
  return `${data.sw}/${data.cw}`
}

async function drawerNoOverflow(page, label) {
  await page.waitForSelector('.el-drawer.open', { state: 'visible' })
  await page.waitForTimeout(350)
  const data = await page.evaluate(() => {
    const drawer = document.querySelector('.el-drawer.open')
    const body = drawer ? drawer.querySelector('.el-drawer__body') : null
    const rect = drawer.getBoundingClientRect()
    return {
      dw: rect.width,
      vw: window.innerWidth,
      bodySw: body ? body.scrollWidth : 0,
      bodyCw: body ? body.clientWidth : 0,
    }
  })
  assert.ok(data.dw <= data.vw + 1, `${label} 抽屉超宽 ${data.dw}/${data.vw}`)
  assert.ok(data.bodySw <= data.bodyCw + 1, `${label} 抽屉内容横向溢出 ${data.bodySw}/${data.bodyCw}`)
  return `${Math.round(data.dw)}/${data.vw} body ${data.bodySw}/${data.bodyCw}`
}

async function assertClickable(page, locator, label) {
  await locator.scrollIntoViewIfNeeded()
  await page.waitForTimeout(150)
  const box = await locator.boundingBox()
  assert.ok(box && box.width > 0 && box.height > 0, `${label} 不可见`)
  assert.ok(
    box.x >= -1 && box.x + box.width <= (await page.evaluate(() => window.innerWidth)) + 1,
    `${label} 超出视口水平范围 x=${box.x} w=${box.width}`,
  )
  const hit = await locator.evaluate((node) => {
    const rect = node.getBoundingClientRect()
    const cx = Math.min(window.innerWidth - 1, Math.max(0, rect.left + rect.width / 2))
    const cy = Math.min(window.innerHeight - 1, Math.max(0, rect.top + rect.height / 2))
    const el = document.elementFromPoint(cx, cy)
    if (!el) return 'NONE'
    return node === el || node.contains(el) || el.contains(node) ? 'OK' : el.className?.toString?.() || el.tagName
  })
  assert.equal(hit, 'OK', `${label} 被遮挡：命中 ${hit}`)
}

async function runViewport(browser, vp) {
  const results = []
  const step = async (name, fn) => {
    try {
      const detail = await fn()
      results.push({ name, pass: true, detail })
      console.log(`PASS [${vp.tag}] ${name} - ${detail || ''}`)
    } catch (e) {
      results.push({ name, pass: false, detail: e.message })
      console.log(`FAIL [${vp.tag}] ${name} - ${e.message}`)
    }
  }
  const viewport = { width: vp.width, height: vp.height }
  const isMobile = vp.width < 768

  // ===== 1) 管理员：反馈管理 =====
  const adminState = makeState()
  const admin = await setupPage(browser, viewport, true, adminState)
  await admin.page.goto(`${BASE}/feedback-management`, { waitUntil: 'networkidle' })
  await admin.page.waitForSelector('.feedback-admin-page .page-title', { timeout: 30000 })

  await step('反馈管理：无横向溢出', async () => {
    return await noOverflow(admin.page, '反馈管理')
  })
  await step('反馈管理：统计卡片 5 项且数值正确', async () => {
    const cards = admin.page.locator('.stat-card')
    assert.equal(await cards.count(), 5)
    const texts = await cards.allTextContents()
    assert.ok(texts[0].includes('全部反馈') && texts[0].includes('12'))
    assert.ok(texts[1].includes('待处理') && texts[1].includes('5'))
    return texts.map((t) => t.replace(/\s+/g, ' ').trim()).join(' | ')
  })
  await step('反馈管理：列表渲染（移动端卡片/桌面表格）', async () => {
    if (isMobile) {
      assert.equal(await admin.page.locator('.mobile-card').count(), 3)
      return 'mobile cards=3'
    }
    await admin.page.waitForSelector('.reports-table, .el-table__body-wrapper tbody tr')
    const rows = await admin.page.locator('.el-table__body tbody tr').count()
    assert.equal(rows, 3)
    return `desktop table rows=${rows}`
  })
  await step('反馈管理：打开详情抽屉并显示快照/内部备注/历史', async () => {
    const trigger = isMobile
      ? admin.page.locator('.mobile-card button').first()
      : admin.page.locator('.el-table__body tbody tr button').first()
    await trigger.click()
    const info = await drawerNoOverflow(admin.page, '反馈详情抽屉')
    const text = await admin.page.locator('.el-drawer.open').innerText()
    assert.ok(text.includes('题目快照（提交时）'))
    assert.ok(text.includes('题目快照答案'))
    assert.ok(text.includes('内部备注（仅管理员可见'))
    assert.ok(text.includes('处理历史'))
    assert.ok(text.includes('公开处理意见（用户可见）'))
    return info
  })
  await step('反馈管理：保存处理（校验请求与历史刷新）', async () => {
    const drawer = admin.page.locator('.el-drawer.open')
    const textareas = drawer.locator('textarea')
    await textareas.nth(0).fill('已核实并修正答案')
    await textareas.nth(1).fill('内部备注：核对题库原题后修正')
    const saveBtn = drawer.getByRole('button', { name: '保存处理' })
    await assertClickable(admin.page, saveBtn, '保存处理按钮')
    await saveBtn.click()
    await admin.page.waitForSelector('.el-message--success', { timeout: 5000 })
    await admin.page.waitForTimeout(500)
    const patch = adminState.requests.find((r) => r.method === 'PATCH' && r.pathname === '/api/question-reports/1/')
    assert.ok(patch, '未发出 PATCH /api/question-reports/1/')
    assert.equal(patch.body.admin_reply, '已核实并修正答案')
    assert.equal(patch.body.internal_note, '内部备注：核对题库原题后修正')
    assert.equal(patch.body.status, 'pending')
    const text = await drawer.innerText()
    assert.ok(text.includes('已核实并修正答案'))
    assert.ok(text.includes('核对题库原题后修正'))
    return 'PATCH ok, drawer updated'
  })
  await step('反馈管理：关闭抽屉后无遮挡', async () => {
    await admin.page.keyboard.press('Escape')
    await admin.page.waitForTimeout(450)
    const refresh = admin.page.getByRole('button', { name: '刷新' })
    await assertClickable(admin.page, refresh, '刷新按钮')
    const d = await noOverflow(admin.page, '反馈管理关闭抽屉')
    await admin.page.screenshot({ path: `${SHOTS}/${vp.tag}-feedback-admin.png`, fullPage: true })
    return d
  })
  await admin.ctx.close()

  // ===== 2) 管理员：出卷规则 =====
  const ruleState = makeState()
  const rulePage = await setupPage(browser, viewport, true, ruleState)
  await rulePage.page.goto(`${BASE}/paper-rules`, { waitUntil: 'networkidle' })
  await rulePage.page.waitForSelector('.paper-rule-page .page-title', { timeout: 30000 })
  await rulePage.page.waitForTimeout(400)

  await step('出卷规则：无横向溢出', async () => {
    return await noOverflow(rulePage.page, '出卷规则')
  })
  await step('出卷规则：加载当前规则与合计提示', async () => {
    const nameInput = rulePage.page.locator('.form-item').filter({ hasText: '规则名称' }).locator('input')
    assert.equal(await nameInput.inputValue(), '数学规则')
    const body = await rulePage.page.locator('.paper-rule-page').innerText()
    assert.ok(body.includes('题型合计 6 / 总题数 6'))
    assert.ok(body.includes('难度合计 6 / 总题数 6'))
    assert.ok(body.includes('已启用 · v2'))
    return 'name=数学规则, totals ok'
  })
  await step('出卷规则：只读预览展示可用量与缺口', async () => {
    const previewBtn = rulePage.page.getByRole('button', { name: '只读预览' })
    await assertClickable(rulePage.page, previewBtn, '只读预览按钮')
    await previewBtn.click()
    await rulePage.page.waitForSelector('.preview-panel', { timeout: 5000 })
    const text = await rulePage.page.locator('.preview-panel').innerText()
    assert.ok(text.includes('可满足，可按规则出卷'))
    assert.ok(text.includes('已按规则抽取 6 题'))
    assert.ok(text.includes('近 30 天可用题量'))
    assert.ok(text.includes('单选题'))
    assert.ok(text.includes('困难'))
    const post = ruleState.requests.find((r) => r.method === 'POST' && r.pathname === '/api/paper-rules/preview/')
    assert.ok(post, '未调用预览接口')
    assert.equal(post.body.total_questions, 6)
    assert.equal('version' in post.body, false)
    return await noOverflow(rulePage.page, '出卷规则预览后')
  })
  await step('出卷规则：保存修改带版本号并刷新版本', async () => {
    const saveBtn = rulePage.page.getByRole('button', { name: '保存修改' })
    await assertClickable(rulePage.page, saveBtn, '保存修改按钮')
    await saveBtn.click()
    await rulePage.page.waitForSelector('.el-message--success', { timeout: 5000 })
    await rulePage.page.waitForTimeout(400)
    const patch = ruleState.requests.find((r) => r.method === 'PATCH' && r.pathname === '/api/paper-rules/1/')
    assert.ok(patch, '未发出 PATCH 规则')
    assert.equal(patch.body.version, 2)
    assert.equal(patch.body.total_questions, 6)
    const body = await rulePage.page.locator('.paper-rule-page').innerText()
    assert.ok(body.includes('v3'))
    return 'PATCH version=2 -> v3'
  })
  await step('出卷规则：历史抽屉展示修改说明与差异', async () => {
    const historyBtn = rulePage.page.getByRole('button', { name: '修改历史' })
    await assertClickable(rulePage.page, historyBtn, '修改历史按钮')
    await historyBtn.click()
    const info = await drawerNoOverflow(rulePage.page, '规则历史抽屉')
    const text = await rulePage.page.locator('.el-drawer.open').innerText()
    assert.ok(text.includes('调整题量与题型分布'))
    assert.ok(text.includes('每日总题数：5 → 6'))
    assert.ok(text.includes('多选题：0 → 1'))
    await rulePage.page.keyboard.press('Escape')
    await rulePage.page.waitForTimeout(400)
    await rulePage.page.screenshot({ path: `${SHOTS}/${vp.tag}-paper-rules.png`, fullPage: true })
    return info
  })
  await rulePage.ctx.close()

  // ===== 3) 普通用户：我的反馈 =====
  const userState = makeState()
  const user = await setupPage(browser, viewport, false, userState)
  await user.page.goto(`${BASE}/my-feedback`, { waitUntil: 'networkidle' })
  await user.page.waitForSelector('.my-feedback-page .page-title', { timeout: 30000 })
  await user.page.waitForTimeout(300)

  await step('我的反馈：无横向溢出且不泄露内部备注', async () => {
    const overflow = await noOverflow(user.page, '我的反馈')
    const html = await user.page.locator('body').innerText()
    assert.ok(!html.includes('旧内部备注不应出现在用户端'), '用户端出现内部备注')
    assert.ok(!html.includes('反馈管理'), '普通用户菜单出现反馈管理')
    assert.ok(!html.includes('出卷规则'), '普通用户菜单出现出卷规则')
    assert.ok(html.includes('管理员已核实'))
    return overflow
  })
  await step('我的反馈：列表数量与菜单权限过滤', async () => {
    const count = await user.page.locator('.feedback-item').count()
    assert.equal(count, 2)
    if (isMobile) {
      assert.equal(await user.page.locator('.mobile-tab').count(), 4, '底部 tab 应为 3 项 + 更多')
    } else {
      const sideText = await user.page.locator('.app-sidebar').innerText()
      assert.ok(sideText.includes('我的反馈'))
    }
    return `items=${count}, menu ok`
  })
  if (isMobile) {
    await step('我的反馈：窄屏通过「更多」可达', async () => {
      const homeTab = user.page.locator('.mobile-tab').filter({ hasText: '首页' })
      await homeTab.click()
      await user.page.waitForTimeout(500)
      const moreBtn = user.page.locator('.mobile-tab').filter({ hasText: '更多' })
      await assertClickable(user.page, moreBtn, '更多按钮')
      await moreBtn.click()
      await user.page.waitForSelector('.mobile-more-drawer .drawer-menu-item', { timeout: 5000 })
      const item = user.page.locator('.mobile-more-drawer .drawer-menu-item').filter({ hasText: '我的反馈' })
      assert.equal(await item.count(), 1)
      await item.click()
      await user.page.waitForTimeout(700)
      assert.ok(user.page.url().endsWith('/my-feedback'), '未跳转到我的反馈')
      await user.page.waitForSelector('.feedback-item')
      const moreActive = await user.page.locator('.mobile-tab').filter({ hasText: '更多' }).evaluate((el) => el.classList.contains('active'))
      assert.ok(moreActive, '在我反馈页时「更多」应高亮')
      return 'drawer navigate ok'
    })
  }
  await step('我的反馈：打开详情仅显示脱敏信息与公开进度', async () => {
    const btn = user.page.locator('.feedback-item').filter({ hasText: '第 2 题' }).getByRole('button', { name: '查看详情' })
    await assertClickable(user.page, btn, '查看详情按钮')
    await btn.click()
    const info = await drawerNoOverflow(user.page, '我的反馈详情抽屉')
    await user.page.waitForTimeout(400)
    const text = await user.page.locator('.el-drawer.open').innerText()
    assert.ok(text.includes('题目信息'))
    assert.ok(text.includes('管理员已核实，题目答案正在修正中'))
    assert.ok(text.includes('处理进度'))
    assert.ok(text.includes('状态变更'))
    assert.ok(!text.includes('内部备注'), '用户详情出现内部备注字样')
    assert.ok(!text.includes('旧内部备注不应出现在用户端'), '用户详情泄露内部备注')
    assert.ok(!text.includes('题目快照解析'), '用户详情不应出现解析')
    await user.page.keyboard.press('Escape')
    await user.page.waitForTimeout(400)
    await user.page.screenshot({ path: `${SHOTS}/${vp.tag}-my-feedback.png`, fullPage: true })
    return info
  })
  await user.ctx.close()

  // ===== 4) 菜单可达性（管理员） =====
  const menuState = makeState()
  const menuPage = await setupPage(browser, viewport, true, menuState)
  await menuPage.page.goto(`${BASE}/`, { waitUntil: 'networkidle' })
  await menuPage.page.waitForTimeout(400)
  await step('管理员菜单：反馈管理与出卷规则可达', async () => {
    if (isMobile) {
      await menuPage.page.locator('.mobile-tab').filter({ hasText: '更多' }).click()
      await menuPage.page.waitForSelector('.mobile-more-drawer .drawer-menu-item')
      const items = await menuPage.page.locator('.mobile-more-drawer .drawer-menu-item').allTextContents()
      const joined = items.join('|')
      assert.ok(joined.includes('反馈管理'))
      assert.ok(joined.includes('出卷规则'))
      await menuPage.page.locator('.mobile-more-drawer .drawer-menu-item').filter({ hasText: '出卷规则' }).click()
      await menuPage.page.waitForTimeout(700)
      assert.ok(menuPage.page.url().endsWith('/paper-rules'))
      return 'mobile drawer -> /paper-rules'
    }
    const sideText = await menuPage.page.locator('.app-sidebar').innerText()
    assert.ok(sideText.includes('反馈管理'))
    assert.ok(sideText.includes('出卷规则'))
    await menuPage.page.locator('.app-sidebar .el-menu-item').filter({ hasText: '反馈管理' }).click()
    await menuPage.page.waitForTimeout(700)
    assert.ok(menuPage.page.url().endsWith('/feedback-management'))
    return 'sidebar -> /feedback-management'
  })
  await menuPage.ctx.close()

  return results
}

async function main() {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  const all = []
  try {
    for (const vp of VIEWPORTS) {
      const results = await runViewport(browser, vp)
      all.push(...results.map((r) => ({ ...r, viewport: vp.tag })))
    }
  } finally {
    await browser.close()
  }
  const passed = all.filter((r) => r.pass).length
  const failed = all.filter((r) => !r.pass)
  fs.writeFileSync(
    'D:/project_AI/SmartQuiz/_work/6.9.42_43/ui_verify_result.json',
    JSON.stringify({ total: all.length, passed, failed: failed.length, results: all }, null, 2),
  )
  console.log(`SUMMARY total=${all.length} passed=${passed} failed=${failed.length}`)
  if (failed.length) process.exit(1)
}

main().catch((e) => {
  console.error(e)
  process.exit(1)
})
