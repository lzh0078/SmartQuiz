// 6.9.11-D 真实页面接入验证：题库列表/详情、每日试卷列表/弹窗、答案与解析
const assert = require('assert')
const fs = require('fs')
const { chromium } = require('C:/Users/29804/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright')
const OUT = 'D:/project_AI/SmartQuiz/_work/6.9.11'
const BASE = 'http://127.0.0.1:5173'
const results = []
const CASES = 'f(x)=\\begin{cases}-1,&x<-2\\\\0,&-2\\le x<2\\\\1,&x\\ge2\\end{cases}'

async function step(name, fn) {
  try { const d = await fn(); results.push({ name, pass: true, detail: d }); console.log('PASS', name, '-', d) }
  catch (e) { results.push({ name, pass: false, detail: e.message }); console.log('FAIL', name, '-', e.message) }
}

const q1 = {
  id: 1, subject: 1, question_type: 'fill', difficulty: 2, status: 'approved',
  content: CASES, answer: { text: 'y=\\frac{1}{x}' }, explanation: '由 f(x)=\\frac{1}{x} 推导，得 y=\\frac{1}{x}。',
  knowledge_points: [{ id: 1, name: '微积分' }], options: [],
  content_hash: 'aaa', created_at: '2026-12-06T00:00:00Z', updated_at: '2026-12-06T00:00:00Z',
}
const q2 = {
  ...q1, id: 2, question_type: 'single', content: '设 y=x^2，求 \\sqrt{4} 的值。', answer: { A: true },
  explanation: '普通解析，无公式。',
  options: [{ id: 21, label: 'A', content: '\\sqrt{4}=2' }, { id: 22, label: 'B', content: '普通选项' }],
}
const paper = {
  id: 9, paper_date: '2026-12-06', generated_at: '2026-12-06T00:05:00Z', question_count: 2,
  answer_unlock_at: new Date(Date.now() - 60000).toISOString(), selection_report: { total_reused: 0 },
  items: [
    { question_id: 101, order: 0, difficulty: 2, snapshot: { content: CASES, question_type: 'single', knowledge_points: [], options: [{ label: 'A', content: '\\frac{1}{x}' }, { label: 'B', content: '普通选项' }] } },
    { question_id: 102, order: 1, difficulty: 1, snapshot: { content: '设 y=\\frac{1}{x}。', question_type: 'fill', knowledge_points: [], options: [] } },
  ],
}

async function newPage(browser, viewport) {
  const ctx = await browser.newContext({ viewport, ignoreHTTPSErrors: true })
  const page = await ctx.newPage()
  const errors = []
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))
  await page.route('http://127.0.0.1:5173/api/**', async (route) => {
    const req = route.request(); const p = new URL(req.url()).pathname
    let status = 200, body = {}
    if (p === '/api/auth/csrf/') body = { detail: 'ok' }
    else if (p === '/api/auth/me/') body = { user: { id: 1, username: 'tester', is_staff: true } }
    else if (p === '/api/questions/' && req.method() === 'GET') body = [q1, q2]
    else if (p === '/api/questions/1/') body = q1
    else if (p === '/api/questions/2/') body = q2
    else if (p === '/api/subjects/') body = [{ id: 1, name: '数学' }]
    else if (p === '/api/knowledge-points/') body = [{ id: 1, name: '微积分', subject: 1 }]
    else if (p === '/api/papers/status/') body = { paper_id: 9, can_generate: true }
    else if (p === '/api/papers/' && req.method() === 'GET') body = [{ id: 9, paper_date: paper.paper_date, question_count: 2, generated_at: paper.generated_at, status: 'ready' }]
    else if (p === '/api/papers/9/' && req.method() === 'GET') body = paper
    else if (p === '/api/papers/9/answers/' && req.method() === 'GET') {
      body = { server_now: new Date().toISOString(), items: [
        { question_id: 101, answer: { A: true }, user_answer: { A: true }, submitted: true, is_correct: true, explanation: '解析里的 y=\\frac{1}{x} 应渲染。' },
        { question_id: 102, answer: { text: 'y=\\frac{1}{x}' }, user_answer: { text: 'y=\\frac{1}{x}' }, submitted: true, is_correct: true, explanation: '（无）' },
      ] }
    }
    await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  })
  return { ctx, page, errors }
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })

  // ===== 题库页 =====
  {
    const { ctx, page, errors } = await newPage(browser, { width: 1280, height: 900 })
    await page.goto(BASE + '/questions', { waitUntil: 'networkidle' })
    await page.locator('.el-table__row').first().waitFor()
    await step('题库列表题干渲染公式', async () => {
      const n = await page.locator('.el-table__row').first().locator('.katex').count()
      assert.ok(n >= 1, '列表题干未渲染')
      await page.locator('.el-table').screenshot({ path: `${OUT}/D_view_qb_list.png` })
      return `列表首个题干 katex=${n}`
    })
    await step('题库详情：题干/答案/解析均渲染', async () => {
      await page.locator('.el-table__row').first().getByRole('button', { name: '详情' }).click()
      const dlg = page.locator('.el-dialog').first()
      await dlg.locator('.katex-display').first().waitFor()
      const desc = dlg.locator('.el-descriptions')
      const n = await desc.locator('.katex').count()
      assert.ok(n >= 3, `详情 katex 仅 ${n}，题干/答案/解析应有 3 处`)
      await dlg.screenshot({ path: `${OUT}/D_view_qb_detail_answer.png` })
      return `详情描述区 katex=${n}`
    })
    await step('题库详情：选项渲染公式', async () => {
      await page.locator('.el-dialog').first().locator('button').filter({ hasText: '关闭' }).click()
      await page.waitForTimeout(150)
      await page.locator('.el-table__row').nth(1).getByRole('button', { name: '详情' }).click()
      const dlg = page.locator('.el-dialog').first()
      await dlg.locator('.detail-option').first().waitFor()
      const n = await dlg.locator('.detail-option .katex').count()
      assert.ok(n >= 1, '选项未渲染')
      await dlg.screenshot({ path: `${OUT}/D_view_qb_detail_option.png` })
      return `选项区 katex=${n}`
    })
    await step('题库页无 console 错误', async () => {
      assert.strictEqual(errors.length, 0, errors.join(' | '))
      return 'console 错误 0'
    })
    await ctx.close()
  }

  // ===== 每日试卷页（桌面 + 手机）=====
  {
    const { ctx, page, errors } = await newPage(browser, { width: 1280, height: 900 })
    await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
    await page.locator('.paper-desktop-table .el-table__row').first().waitFor()
    await step('试卷列表题干渲染公式', async () => {
      const n = await page.locator('.paper-desktop-table .el-table__row').first().locator('.content-cell .katex').count()
      assert.ok(n >= 1, '试卷列表题干未渲染')
      await page.locator('.paper-desktop-table').screenshot({ path: `${OUT}/D_view_dp_list.png` })
      return `试卷列表题干 katex=${n}`
    })
    await step('答题弹窗：题干/选项/答案/解析渲染', async () => {
      await page.locator('.paper-desktop-table .el-table__row').first().click()
      const d = page.locator('.answer-dialog')
      await d.locator('.katex-display').first().waitFor()
      const q = await d.locator('.el-descriptions').first().locator('.katex').count()
      const opt = await d.locator('.options-block .katex').count()
      const exp = await d.locator('.answer-block .el-descriptions__cell').filter({ hasText: '解析' }).locator('.katex').count()
      assert.ok(q >= 1, `题干未渲染(${q})`)
      assert.ok(opt >= 1, `选项未渲染(${opt})`)
      assert.ok(exp >= 1, `解析未渲染(${exp})`)
      await d.screenshot({ path: `${OUT}/D_view_dp_answer.png` })
      // 填空题答案（537 题含 LaTeX 的字段）单独验证
      await d.locator('.nav-num').nth(1).click()
      const ans = await d.locator('.answer-block .katex').count()
      assert.ok(ans >= 1, `答案字段未渲染(${ans})`)
      await d.screenshot({ path: `${OUT}/D_view_dp_answer_field.png` })
      return `题干=${q} 选项=${opt} 解析=${exp} 填空答案=${ans}`
    })
    await step('手机竖屏 375px：卡片题干与弹窗公式正常', async () => {
      await page.setViewportSize({ width: 375, height: 812 })
      await page.waitForTimeout(200)
      const mobile = await page.locator('.mobile-paper-card').first().locator('.katex').count()
      assert.ok(mobile >= 1, `手机卡片题干未渲染(${mobile})`)
      const d = page.locator('.answer-dialog')
      if (!(await d.isVisible())) await page.locator('.mobile-paper-card').first().click()
      await d.locator('.answer-block .katex').first().waitFor()
      await page.screenshot({ path: `${OUT}/D_view_dp_mobile375.png` })
      return `手机卡片 katex=${mobile}`
    })
    await step('试卷页无 console 错误', async () => {
      assert.strictEqual(errors.length, 0, errors.join(' | '))
      return 'console 错误 0'
    })
    await ctx.close()
  }

  fs.writeFileSync(`${OUT}/D_view_results.json`, JSON.stringify(results, null, 2))
  await browser.close()
  const failed = results.filter(r => !r.pass).length
  console.log('TOTAL', results.length, 'FAILED', failed)
  process.exit(failed ? 1 : 0)
})().catch(e => { console.error('FATAL', e); process.exit(2) })
