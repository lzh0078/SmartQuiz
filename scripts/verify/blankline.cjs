// 6.9.30 任务 A 验证：375×667 下三道真实填空线题（208/188/192）的公式已渲染。
// 断言：题干 DOM 有 .katex、无 .katex-error、无残留裸下划线（________ 已被转成 underline）。
// Playwright channel: 'msedge'；API 全 mock，不连后端、不写库、不动题库数据。
const assert = require('assert')
const fs = require('fs')
const path = require('path')
const { chromium, BASE, newMobilePage } = require('./mobile-mocks.cjs')

const SHOTS = 'D:/project_AI/SmartQuiz/_work/6.9.30/shots'
fs.mkdirSync(SHOTS, { recursive: true })

const results = []
async function step(name, fn) {
  try {
    const detail = await fn()
    results.push({ name, pass: true, detail })
    console.log('PASS', name, '-', detail)
  } catch (e) {
    results.push({ name, pass: false, detail: e.message })
    console.log('FAIL', name, '-', e.message)
  }
}

// 真实题干文本，来自生产库导出 _work/review/lim_samples.json（不编造）
const REAL = [
  { qid: 208, content: '21. lim(x→0) x²·arctan(1/x) =________。' },
  { qid: 188, content: '2. 由题得 lim(2x)/(3x²+mx)=lim 2/(3x+m)=2/m=1，解得 m=2。' },
  { qid: 192, content: '5. lim(n→∞) n·sin(2/n)=________。' },
]

const items = REAL.map((r, i) => ({
  question_id: r.qid,
  order: i,
  difficulty: 2,
  snapshot: {
    question_id: r.qid,
    content: r.content,
    question_type: 'fill',
    knowledge_points: [{ id: 1, name: '导数与微分' }],
    options: [],
  },
}))

async function seedPaper(page) {
  await page.route(/^http:\/\/127\.0\.0\.1:5173\/api\/papers\/(today|9)\//, async route => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/answers/')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          server_now: new Date().toISOString(),
          items: items.map(f => ({
            question_id: f.question_id, answer: null, submitted: false,
            is_correct: false, explanation: '',
          })),
        }),
      })
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 9,
        paper_date: new Date().toISOString().slice(0, 10),
        generated_at: new Date().toISOString(),
        answer_unlock_at: new Date(Date.now() - 60000).toISOString(),
        question_count: items.length, status: 'ready', source: 'daily',
        subject_id: 1, subject_name: '数学', owner: null,
        selection_report: { profile: 'math_shanxi_exam_19', total_reused: 0 },
        items,
      }),
    })
  })
}

async function inspectStem(page) {
  return page.evaluate(() => {
    const stem = document.querySelector('.answer-dialog .stem-with-report')
    const katexNodes = stem ? stem.querySelectorAll('.katex') : []
    const errNodes = stem ? stem.querySelectorAll('.katex-error') : []
    const text = stem ? stem.textContent : ''
    return {
      katex: katexNodes.length,
      errors: errNodes.length,
      text,
      hasRawBlank: /_{3,}|＿{3,}/.test(text),
      underline: stem ? stem.querySelectorAll('.rule').length : 0,
    }
  })
}

async function openAt(page, index) {
  await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
  await page.locator('.mobile-paper-card').nth(index).waitFor()
  await page.locator('.mobile-paper-card').nth(index).click()
  await page.locator('.answer-dialog .stem-with-report').waitFor()
  await page.waitForTimeout(400)
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  try {
    const { ctx, page, errors } = await newMobilePage(browser, { width: 375, height: 667 }, true)
    await seedPaper(page)

    await step('375×667 三道真实填空题逐题渲染断言', async () => {
      const summary = []
      for (let i = 0; i < REAL.length; i++) {
        await openAt(page, i)
        const info = await inspectStem(page)
        assert.ok(info.katex > 0, `题 ${REAL[i].qid} 题干无 .katex（公式降级）`)
        assert.strictEqual(info.errors, 0, `题 ${REAL[i].qid} 出现 katex-error`)
        assert.strictEqual(info.hasRawBlank, false, `题 ${REAL[i].qid} 残留裸下划线`)
        const shot = path.join(SHOTS, `blankline-${REAL[i].qid}-375x667.png`)
        await page.screenshot({ path: shot })
        summary.push(`${REAL[i].qid}:katex=${info.katex},underline=${info.underline}`)
      }
      return summary.join(' | ')
    })

    await step('无 console / page 错误', () => {
      assert.strictEqual(errors.length, 0, errors.join(' ; '))
      return '0 errors'
    })

    await ctx.close()
  } finally {
    await browser.close()
  }

  fs.writeFileSync(
    path.join(SHOTS, 'blankline-results.json'),
    JSON.stringify(results, null, 2),
    'utf-8',
  )
  const failed = results.filter(r => !r.pass)
  console.log(`\n${results.length - failed.length}/${results.length} passed`)
  if (failed.length) process.exitCode = 1
})()
