// 6.9.32 B：桌面/窄屏答题弹窗 footer 几何断言（Playwright msedge，API 全 mock，不连后端不写库）
// 视口 1440×900 / 1280×720 / 375×667 / 390×844；长内容题；打开 / 滚到底 / 关闭再打开三态。
// 核心断言：footer 按钮 rect 完全在视口内 + elementFromPoint 命中按钮。
const assert = require('assert')
const fs = require('fs')
const path = require('path')
const { chromium, BASE, localDate, newMobilePage } = require('./mobile-mocks.cjs')

const SHOTS = 'D:/project_AI/SmartQuiz/_work/6.9.32/shots'
const OUT = 'D:/project_AI/SmartQuiz/_work/6.9.32/desktop-footer-assertions.json'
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

const LONG = '这是一道用于验证弹窗高度的长内容题：' +
  '设平面区域 D 由多条直线围成，求二重积分并写出完整推导过程。'.repeat(14)
const LONG_OPT = '选项内容较长，用于把弹窗内容高度撑出视口，确保滚动容器真的发生溢出。'.repeat(3)
const LONG_EXP = '【精析】先画出积分区域，再选择先对 y 后对 x 的积分次序，逐步化简被积函数并代回初始条件。'.repeat(12)

function longPaper() {
  const today = localDate()
  const generatedAt = new Date(Date.now() - 60000).toISOString()
  const unlockedAt = new Date(Date.now() - 30000).toISOString()
  const base = (id, n, type) => ({
    question_id: id,
    order: n,
    difficulty: 2,
    snapshot: {
      question_id: id,
      content: `${n + 1}. ${LONG}`,
      question_type: type,
      knowledge_points: [{ id: 1, name: '导数与微分' }],
      options: type === 'single'
        ? ['A', 'B', 'C', 'D'].map(label => ({ label, content: `${label}. ${LONG_OPT}` }))
        : [],
    },
  })
  const paper = {
    id: 9,
    paper_date: today,
    generated_at: generatedAt,
    answer_unlock_at: unlockedAt,
    question_count: 3,
    status: 'ready',
    source: 'daily',
    subject_id: 1,
    subject_name: '数学',
    owner: null,
    selection_report: { profile: 'math_shanxi_exam_19', total_reused: 0 },
    papers: [{ id: 9, paper_date: today, question_count: 3, status: 'ready', subject_id: 1 }],
    items: [base(101, 0, 'single'), base(102, 1, 'fill'), base(103, 2, 'single')],
  }
  const answers = {
    server_now: new Date().toISOString(),
    items: paper.items.map(i => ({
      question_id: i.question_id,
      answer: i.snapshot.question_type === 'single' ? { B: true } : { text: '长答案' },
      submitted: false,
      is_correct: false,
      explanation: LONG_EXP,
    })),
  }
  return { paper, answers }
}

async function useLongPaper(page) {
  const { paper, answers } = longPaper()
  // 后注册的 route 优先，覆盖 mobile-mocks 的短内容 fixture
  await page.route(/^http:\/\/127\.0\.0\.1:5173\/api\/papers\//, async route => {
    const p = new URL(route.request().url()).pathname
    let body
    if (p === '/api/papers/today/' || p === '/api/papers/9/') body = paper
    else if (p === '/api/papers/9/answers/') body = answers
    else if (p === '/api/papers/') body = paper.papers
    else { await route.fallback(); return }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  })
  return { paper, answers }
}

async function openDialog(page, vp) {
  await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
  if (vp.width <= 768) {
    await page.locator('.mobile-paper-card').first().waitFor()
    await page.locator('.mobile-paper-card').first().click()
  } else {
    await page.locator('.paper-desktop-table .el-table__row').first().waitFor()
    await page.locator('.paper-desktop-table .el-table__row').first().click()
  }
  await page.locator('.answer-dialog .option-row').first().waitFor()
  await page.waitForTimeout(350)
}

// 核心几何断言，返回每个 footer 按钮的矩形与命中信息
async function footerGeometry(page, state) {
  const info = await page.evaluate(() => {
    const buttons = [...document.querySelectorAll('.answer-dialog .dialog-footer button')]
      .filter(b => b.getClientRects().length > 0)
    const vh = window.innerHeight
    return buttons.map(b => {
      const r = b.getBoundingClientRect()
      const cx = r.left + r.width / 2
      const cy = r.top + r.height / 2
      const hit = document.elementFromPoint(cx, cy)
      return {
        text: (b.textContent || '').trim(),
        top: Math.round(r.top * 10) / 10,
        bottom: Math.round(r.bottom * 10) / 10,
        left: Math.round(r.left * 10) / 10,
        right: Math.round(r.right * 10) / 10,
        viewportHeight: vh,
        inViewport: r.top >= 0 && r.bottom <= vh,
        hit: hit === b || b.contains(hit),
        hitText: hit ? (hit.textContent || '').trim().slice(0, 24) : null,
      }
    })
  })
  assert.ok(info.length >= 3, `${state}: footer 按钮不足 3 个：${JSON.stringify(info)}`)
  for (const b of info) {
    assert.ok(b.inViewport, `${state}: 「${b.text}」在视口外 bottom=${b.bottom}/${b.viewportHeight}`)
    assert.ok(b.hit, `${state}: 「${b.text}」elementFromPoint 未命中，命中=${b.hitText}`)
  }
  return info
}

async function scrollState(page) {
  return page.locator('.answer-dialog .el-dialog__body').evaluate(el => {
    el.scrollTop = el.scrollHeight
    return { top: Math.round(el.scrollTop), scrollHeight: el.scrollHeight, clientHeight: el.clientHeight }
  })
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  let failed = 0
  try {
    for (const vp of [
      { width: 1440, height: 900, tag: '1440x900' },
      { width: 1280, height: 720, tag: '1280x720' },
      { width: 375, height: 667, tag: '375x667' },
      { width: 390, height: 844, tag: '390x844' },
    ]) {
      const { ctx, page, errors } = await newMobilePage(browser, vp, true)
      await useLongPaper(page)
      await openDialog(page, vp)

      await step(`${vp.tag} 内容确实溢出（body 可滚动）`, async () => {
        const d = await page.locator('.answer-dialog .el-dialog__body').evaluate(el => ({
          scrollHeight: el.scrollHeight, clientHeight: el.clientHeight,
          overflowY: getComputedStyle(el).overflowY,
        }))
        assert.ok(d.scrollHeight > d.clientHeight + 50, `未溢出：${JSON.stringify(d)}`)
        assert.strictEqual(d.overflowY, 'auto', `overflow-y=${d.overflowY}`)
        return `scrollHeight=${d.scrollHeight} clientHeight=${d.clientHeight}`
      })

      await step(`${vp.tag} 打开态：footer 按钮在视口内且命中`, async () => {
        const info = await footerGeometry(page, `${vp.tag} 打开`)
        if (vp.width >= 1280) {
          await page.screenshot({ path: path.join(SHOTS, `desktop-${vp.tag}-open.png`) })
        }
        return info.map(b => `${b.text}@${b.bottom}/${b.viewportHeight}`).join(' ')
      })

      await step(`${vp.tag} 滚动到底：footer 按钮仍在视口内且命中`, async () => {
        const s = await scrollState(page)
        assert.ok(s.top > 0, `未发生滚动：${JSON.stringify(s)}`)
        const info = await footerGeometry(page, `${vp.tag} 滚动到底`)
        return `scrollTop=${s.top}；` + info.map(b => `${b.text}@${b.bottom}/${b.viewportHeight}`).join(' ')
      })

      await step(`${vp.tag} 下一题可点：切到第 2 题且 footer 仍可见`, async () => {
        const btn = page.locator('.answer-dialog .dialog-footer button').filter({ hasText: '下一题' })
        await btn.click()
        await page.waitForTimeout(250)
        const pos = await page.locator('.answer-dialog .nav-position').textContent()
        assert.ok(pos.includes('2 / 3'), `未切到第 2 题：${pos}`)
        await footerGeometry(page, `${vp.tag} 切题后`)
        return pos.trim()
      })

      await step(`${vp.tag} 关闭态：弹窗关闭且可重开`, async () => {
        const closeBtn = page.locator('.answer-dialog .dialog-footer button').filter({ hasText: '关闭' })
        await closeBtn.click()
        await page.locator('.answer-dialog').waitFor({ state: 'hidden' })
        if (vp.width <= 768) await page.locator('.mobile-paper-card').first().click()
        else await page.locator('.paper-desktop-table .el-table__row').first().click()
        await page.locator('.answer-dialog .option-row').first().waitFor()
        await page.waitForTimeout(250)
        const info = await footerGeometry(page, `${vp.tag} 重开`)
        return `重开后 ${info.length} 个按钮均命中`
      })

      await step(`${vp.tag} 提交按钮位置符合断点`, async () => {
        const submitInBody = await page.locator('.answer-dialog .el-dialog__body .submit-row').count()
        const submitInFooter = await page.locator('.answer-dialog .el-dialog__footer .footer-submit').count()
        assert.strictEqual(submitInBody, vp.width <= 768 ? 0 : 1,
          `body 内提交按钮=${submitInBody}，期望 ${vp.width <= 768 ? 0 : 1}`)
        assert.strictEqual(submitInFooter, vp.width <= 768 ? 1 : 0,
          `footer 提交按钮=${submitInFooter}，期望 ${vp.width <= 768 ? 1 : 0}`)
        return `body=${submitInBody} footer=${submitInFooter}`
      })

      await step(`${vp.tag} 无控制台错误`, async () => {
        assert.strictEqual(errors.length, 0, errors.join(' | '))
        return '0 errors'
      })
      await ctx.close()
    }
  } finally {
    await browser.close()
  }

  const summary = {
    task: '6.9.32 B desktop footer geometry',
    viewports: ['1440x900', '1280x720', '375x667', '390x844'],
    states: ['open', 'scrolled-bottom', 'closed-and-reopened'],
    assertion: 'footer 按钮 rect.top>=0 && rect.bottom<=innerHeight && (hit===btn || btn.contains(hit))',
    total: results.length,
    passed: results.filter(r => r.pass).length,
    failed,
    results,
  }
  failed = results.filter(r => !r.pass).length
  summary.failed = failed
  fs.writeFileSync(OUT, JSON.stringify(summary, null, 2), 'utf8')
  console.log(`RESULT ${summary.passed}/${summary.total} -> ${OUT}`)
  if (failed) process.exitCode = 1
})().catch(e => { console.error(e); process.exit(1) })
