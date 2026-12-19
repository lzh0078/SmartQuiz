// 6.9.29 P1-B 验证：长公式（cases/二重积分/长分式）375px 不撑破、可横滑；
// 行内公式不方块；display 模式块级横滑；窄屏 katex 0.95em；1440 桌面字号不变。
// 几何断言沿用 P0-B 修正写法：先取元素在滚动可视区内的可见部分再判，不用裸 boundingBox。
const assert = require('assert')
const fs = require('fs')
const path = require('path')
const { chromium, BASE, newMobilePage } = require('./mobile-mocks.cjs')

const SHOTS = 'D:/project_AI/SmartQuiz/_work/6.9.29/shots'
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

async function noHorizontalScroll(page) {
  const d = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    cw: document.documentElement.clientWidth,
  }))
  assert.ok(d.sw <= d.cw + 1, `scrollWidth=${d.sw} clientWidth=${d.cw}`)
  return `${d.sw}/${d.cw}`
}

// 3 道长公式题：cases / 二重积分 / 长分式（纯公式 → MathText 走 display 模式）
const LONG_FORMULAS = [
  {
    question_id: 201,
    order: 0,
    difficulty: 3,
    snapshot: {
      question_id: 201,
      content: 'f(x)=\\begin{cases} x^2, & x\\ge 0 \\\\ -x^3+2x-1, & x<0 \\end{cases}',
      question_type: 'fill',
      knowledge_points: [{ id: 2, name: '分段函数' }],
      options: [],
    },
  },
  {
    question_id: 202,
    order: 1,
    difficulty: 3,
    snapshot: {
      question_id: 202,
      content: 'I=\\iint\\limits_{D}\\frac{x^2+y^2}{1+x^4+y^4}\\,\\mathrm{dx}\\mathrm{dy},\\; D=\\{(x,y)\\mid x^2+y^2\\le 4\\}',
      question_type: 'fill',
      knowledge_points: [{ id: 3, name: '二重积分' }],
      options: [],
    },
  },
  {
    question_id: 203,
    order: 2,
    difficulty: 3,
    snapshot: {
      question_id: 203,
      content: '\\frac{\\alpha^2+\\beta^2+\\gamma^2+\\delta^2}{1+\\dfrac{\\alpha\\beta+\\gamma\\delta}{a+b+c+d}}=\\lim_{n\\to\\infty}\\sum_{k=1}^{n}\\frac{k^3+2k^2-3k+4}{k^5+k^2+1}',
      question_type: 'fill',
      knowledge_points: [{ id: 4, name: '长分式极限' }],
      options: [],
    },
  },
]

// 覆盖试卷接口注入长公式题；answers 接口给这些题返回已解锁空答案
async function seedLongFormulaPaper(page) {
  // 页面可能走 /api/papers/today/ 或 /api/papers/9/，两者都覆盖
  await page.route(/^http:\/\/127\.0\.0\.1:5173\/api\/papers\/(today|9)\//, async route => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/answers/')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          server_now: new Date().toISOString(),
          items: LONG_FORMULAS.map(f => ({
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
        question_count: 3, status: 'ready', source: 'daily',
        subject_id: 1, subject_name: '数学', owner: null,
        selection_report: { profile: 'math_shanxi_exam_19', total_reused: 0 },
        items: LONG_FORMULAS,
      }),
    })
  })
}

async function openFormulaAt(page, index) {
  await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
  await page.locator('.mobile-paper-card').nth(index).waitFor()
  await page.locator('.mobile-paper-card').nth(index).click()
  await page.locator('.answer-dialog .option-row, .answer-dialog .el-descriptions').first().waitFor()
  await page.waitForTimeout(400)
}

// 断言 display 公式块：块级、max-width<=容器、overflow-x:auto、可横滑（scrollWidth>clientWidth 或内容不超）
async function assertDisplayBox(page, label) {
  const info = await page.evaluate(() => {
    const el = document.querySelector('.answer-dialog .math-text--display')
    if (!el) return null
    const cs = getComputedStyle(el)
    const katex = el.querySelector('.katex')
    return {
      display: cs.display,
      overflowX: cs.overflowX,
      maxWidth: cs.maxWidth,
      boxW: el.getBoundingClientRect().width,
      parentW: el.parentElement.getBoundingClientRect().width,
      scrollW: el.scrollWidth,
      clientW: el.clientWidth,
      katexFont: katex ? getComputedStyle(katex).fontSize : null,
      parentFont: getComputedStyle(el.parentElement).fontSize,
    }
  })
  assert.ok(info, `${label}: 未找到 display 公式块`)
  assert.strictEqual(info.display, 'block', `${label}: display=${info.display}`)
  assert.strictEqual(info.overflowX, 'auto', `${label}: overflowX=${info.overflowX}`)
  assert.ok(info.boxW <= info.parentW + 1, `${label}: 公式块 ${info.boxW}px 超出容器 ${info.parentW}px`)
  assert.ok(info.scrollW >= info.clientW, `${label}: scrollWidth < clientWidth`)
  return info
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })

  for (const vp of [{ width: 375, height: 667, tag: '375x667' }, { width: 390, height: 844, tag: '390x844' }]) {
    const { ctx, page, errors } = await newMobilePage(browser, vp, true)
    await seedLongFormulaPaper(page)

    for (let i = 0; i < 3; i++) {
      const names = ['cases 分段函数', '二重积分', '长分式极限']
      await openFormulaAt(page, i)
      await step(`${vp.tag} 长公式#${i + 1}（${names[i]}）display 块不撑破/可横滑`, async () => {
        const d = await noHorizontalScroll(page)
        const box = await assertDisplayBox(page, `${vp.tag}#${i + 1}`)
        // 裁切版几何：公式块在弹窗 body 可视区内可见（不是靠裸 boundingBox 判）
        const bodyBox = await page.locator('.answer-dialog .el-dialog__body').boundingBox()
        const formulaBox = await page.locator('.answer-dialog .math-text--display').boundingBox()
        const part = {
          x: Math.max(formulaBox.x, bodyBox.x),
          y: Math.max(formulaBox.y, bodyBox.y),
          right: Math.min(formulaBox.x + formulaBox.width, bodyBox.x + bodyBox.width),
          bottom: Math.min(formulaBox.y + formulaBox.height, bodyBox.y + bodyBox.height),
        }
        assert.ok(part.right > part.x && part.bottom > part.y, `${vp.tag}#${i + 1}: 公式块不在弹窗可视区内`)
        // 防回归（P0-B）：长公式不得撑开描述表把 label 压成竖排
        const labels = await page.evaluate(() =>
          [...document.querySelectorAll('.answer-dialog .el-descriptions__label')]
            .filter(c => ['题型', '知识点'].includes(c.textContent.trim()))
            .map(c => ({ t: c.textContent.trim(), w: Math.round(c.getBoundingClientRect().width), h: Math.round(c.getBoundingClientRect().height) })))
        assert.ok(labels.length >= 2, '未找到题型/知识点 label')
        for (const l of labels) {
          assert.ok(l.w >= 70 && l.h <= 44, `${vp.tag}#${i + 1} label「${l.t}」${l.w}×${l.h} 被长公式压成竖排`)
        }
        await page.screenshot({ path: path.join(SHOTS, `p1b-formula-${i + 1}-${vp.tag}.png`) })
        return `横滚 ${d}；公式块 ${Math.round(box.boxW)}/${Math.round(box.parentW)}；label ${labels.map(l => l.w + '×' + l.h).join(',')}`
      })
    }

    await step(`${vp.tag} 窄屏 katex 字号 0.95em`, async () => {
      const info = await page.locator('.answer-dialog .math-text--display .katex').first()
        .evaluate(el => ({
          font: getComputedStyle(el).fontSize,
          parent: getComputedStyle(el.parentElement).fontSize,
        }))
      const ratio = parseFloat(info.font) / parseFloat(info.parent)
      assert.ok(Math.abs(ratio - 0.95) < 0.02, `窄屏 katex/parent=${ratio.toFixed(3)}（非 0.95em）`)
      return `${info.font} / parent ${info.parent}（×${ratio.toFixed(2)}）`
    })

    await step(`${vp.tag} console 无错误`, async () => {
      assert.strictEqual(errors.length, 0, errors.join(' | '))
      return '0'
    })
    await ctx.close()
  }

  // 行内公式不方块：中英混排内容里 .math-seg 必须 display:inline
  {
    const { ctx, page } = await newMobilePage(browser, { width: 375, height: 667 }, true)
    await page.route(/^http:\/\/127\.0\.0\.1:5173\/api\/papers\/9\//, async route => {
      const url = new URL(route.request().url())
      if (url.pathname === '/api/papers/9/answers/') {
        await route.fulfill({ status: 200, contentType: 'application/json',
          body: JSON.stringify({ server_now: new Date().toISOString(), items: [] }) })
        return
      }
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
        id: 9, paper_date: new Date().toISOString().slice(0, 10),
        generated_at: new Date().toISOString(), answer_unlock_at: new Date(Date.now() - 60000).toISOString(),
        question_count: 1, status: 'ready', source: 'daily', subject_id: 1, subject_name: '数学', owner: null,
        selection_report: {},
        items: [{ question_id: 204, order: 0, difficulty: 2, snapshot: {
          question_id: 204,
          content: '已知 f(x)=x^2+1，求 \\int_0^1 f(x)\\,dx 的值并说明其几何意义。',
          question_type: 'fill', knowledge_points: [{ id: 1, name: '导数与微分' }], options: [],
        } }],
      }) })
    })
    await openFormulaAt(page, 0)
    await step('375 行内公式在段落中保持 inline（不方块）', async () => {
      const seg = page.locator('.answer-dialog .math-seg').first()
      const disp = await seg.evaluate(el => getComputedStyle(el).display)
      assert.strictEqual(disp, 'inline', `.math-seg display=${disp}（不应是 inline-block）`)
      const wrap = await page.locator('.answer-dialog .math-text').first()
        .evaluate(el => getComputedStyle(el).overflowWrap)
      assert.strictEqual(wrap, 'anywhere', `overflow-wrap=${wrap}`)
      const d = await noHorizontalScroll(page)
      await page.screenshot({ path: path.join(SHOTS, 'p1b-inline-formula-375x667.png') })
      return `display=inline；overflow-wrap=anywhere；横滚 ${d}`
    })
    await ctx.close()
  }

  // 桌面回归：字号不变（katex 默认 1.21em），display 仍块级横滑
  {
    const { ctx, page } = await newMobilePage(browser, { width: 1440, height: 900 }, true)
    await seedLongFormulaPaper(page)
    await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
    await page.locator('.paper-desktop-table .el-table__row').first().click()
    await page.locator('.answer-dialog .math-text--display').first().waitFor()
    await step('1440 桌面公式字号不变（1.21em 默认）', async () => {
      const box = await assertDisplayBox(page, '1440 桌面')
      // 桌面无 0.95em 媒体查询：katex 应为默认 1.21×父字号；窄屏才是 0.95×。
      // 实测父字号 14px → 桌面 16.94px、窄屏 13.3px。
      const ratio = parseFloat(box.katexFont) / parseFloat(box.parentFont)
      assert.ok(ratio >= 1.15, `桌面 katex/parent=${ratio.toFixed(3)}（${box.katexFont}/${box.parentFont}）疑似被误降级`)
      await page.screenshot({ path: path.join(SHOTS, 'p1b-desktop-formula-1440x900.png') })
      return `桌面 katex=${box.katexFont} / parent=${box.parentFont}（×${ratio.toFixed(2)}，未被 0.95 降级）`
    })
    await ctx.close()
  }

  fs.writeFileSync(path.join(SHOTS, 'p1b-results.json'), JSON.stringify(results, null, 2))
  await browser.close()
  const failed = results.filter(r => !r.pass).length
  console.log('TOTAL', results.length, 'FAILED', failed)
  process.exit(failed ? 1 : 0)
})().catch(e => { console.error('FATAL', e); process.exit(2) })
