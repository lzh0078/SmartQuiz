// 6.9.29 P0-B 验证：选项触控尺寸/整行可点、提交按钮移入 footer 后几何不遮挡选项、
// 描述表 label 不竖排、retest 标记、无横滚。
// 关键几何断言在「首开非滚动 / 滚动到底 / 关闭再打开」三态下都执行，375 与 390 双视口。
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

async function openAnswer(page, url = BASE + '/daily-paper') {
  await page.goto(url, { waitUntil: 'networkidle' })
  await page.locator('.mobile-paper-card').first().waitFor()
  await page.locator('.mobile-paper-card').first().click()
  await page.locator('.answer-dialog .option-row').first().waitFor()
  await page.waitForTimeout(400)
}

async function verifyTouch(page) {
  const rows = page.locator('.answer-dialog .option-row')
  const n = await rows.count()
  assert.ok(n >= 2, `选项行仅 ${n}`)
  const heights = []
  let minGap = Infinity
  for (let i = 0; i < Math.min(n, 4); i++) {
    const box = await rows.nth(i).boundingBox()
    heights.push(Math.round(box.height * 10) / 10)
    if (i > 0) {
      const prev = await rows.nth(i - 1).boundingBox()
      minGap = Math.min(minGap, Math.round((box.y - prev.y - prev.height) * 10) / 10)
    }
  }
  assert.ok(heights.every(h => h >= 44), `存在低于 44px 的行：${heights.join(',')}`)
  assert.ok(minGap >= 12, `行间距 ${minGap} < 12`)
  const lineHeight = await rows.first().evaluate(el => getComputedStyle(el).lineHeight)
  return `行高 ${heights.join('/')}；最小行距 ${minGap}；line-height ${lineHeight}`
}

// 两个矩形是否有重叠面积（boundingBox 均相对 viewport）
function intersects(a, b) {
  return a.x < b.x + b.width && b.x < a.x + a.width &&
         a.y < b.y + b.height && b.y < a.y + a.height
}

// 选项行在滚动可视区内的可见部分。body 是 overflow-y:auto 容器，
// 落在可视区外的行被裁切（用户看不到），其原始 boundingBox 不应参与遮挡判断。
function visiblePart(row, body) {
  const x = Math.max(row.x, body.x)
  const y = Math.max(row.y, body.y)
  const right = Math.min(row.x + row.width, body.x + body.width)
  const bottom = Math.min(row.y + row.height, body.y + body.height)
  if (right <= x || bottom <= y) return null // 完全被裁切
  return { x, y, width: right - x, height: bottom - y }
}

/**
 * 缺陷 1 的核心几何断言：
 * - 窄屏提交按钮必须在 #footer，position 不得再是 sticky；
 * - 按钮在视口内、body 内不再保留桌面提交按钮；
 * - 按钮 boundingBox 与「每一个」.option-row 的 boundingBox 都不相交。
 */
async function verifySubmitGeometry(page, state, screenshotSuffix) {
  const btn = page.locator('.answer-dialog .footer-submit')
  assert.strictEqual(await btn.count(), 1, `${state}: footer 提交按钮数量应为 1`)
  assert.ok(await btn.isVisible(), `${state}: footer 提交按钮不可见`)
  const pos = await btn.evaluate(el => getComputedStyle(el).position)
  assert.notStrictEqual(pos, 'sticky', `${state}: 仍在使用 sticky=${pos}`)
  const vh = await page.evaluate(() => document.documentElement.clientHeight)
  const btnBox = await btn.boundingBox()
  assert.ok(btnBox && btnBox.y >= 0 && btnBox.y + btnBox.height <= vh + 1,
    `${state}: 按钮不在视口内 ${JSON.stringify(btnBox)}`)

  const bodyBox = await page.locator('.answer-dialog .el-dialog__body').boundingBox()
  const rows = page.locator('.answer-dialog .option-row')
  const n = await rows.count()
  assert.ok(n > 0, `${state}: 无选项行`)
  const overlaps = []
  let checked = 0
  for (let i = 0; i < n; i++) {
    const r = await rows.nth(i).boundingBox()
    const part = r && visiblePart(r, bodyBox)
    if (!part) continue // 被滚动区裁切，不可见，不构成遮挡
    checked++
    if (intersects(btnBox, part)) overlaps.push(i + 1)
  }
  // 结构性保证：按钮必须完全位于滚动可视区之外（footer 在 body 之外），
  // 这样无论怎么滚动，都不可能压住任何可见的选项行。
  assert.ok(btnBox.y >= bodyBox.y + bodyBox.height - 1 || btnBox.y + btnBox.height <= bodyBox.y + 1,
    `${state}: 按钮进入了滚动可视区 btn=${JSON.stringify(btnBox)} body=${JSON.stringify(bodyBox)}`)
  assert.strictEqual(overlaps.length, 0, `${state}: 提交按钮与可见选项行 ${overlaps.join(',')} 相交`)

  const inBody = await page.locator('.answer-dialog .el-dialog__body .submit-row').count()
  assert.strictEqual(inBody, 0, `${state}: 窄屏 body 内仍保留桌面提交按钮`)
  if (screenshotSuffix) {
    await page.screenshot({ path: path.join(SHOTS, `p0b-answer-scrolled-${screenshotSuffix}.png`) })
  }
  return `${state}: 按钮在滚动区外；${checked}/${n} 可见行均不相交；按钮 y=${Math.round(btnBox.y)}/${vh}`
}

// 缺陷 2 的几何断言：「题型」「知识点」label 必须有足够宽度、保持单行
async function verifyDescriptionLabels(page) {
  const info = await page.evaluate(() => {
    const cells = [...document.querySelectorAll('.answer-dialog .el-descriptions__label')]
    return cells
      .map(c => ({
        text: (c.textContent || '').trim(),
        w: Math.round(c.getBoundingClientRect().width),
        h: Math.round(c.getBoundingClientRect().height),
      }))
      .filter(x => x.text === '题型' || x.text === '知识点')
  })
  assert.ok(info.length >= 2, `未找到「题型」「知识点」label：${JSON.stringify(info)}`)
  for (const x of info) {
    assert.ok(x.w >= 70, `${x.text} label 宽 ${x.w}px < 70（被压成竖排）`)
    assert.ok(x.h <= 44, `${x.text} label 高 ${x.h}px（文字竖排成多行）`)
  }
  return info.map(x => `${x.text} ${x.w}×${x.h}`).join('；')
}

async function scrollToBottom(page) {
  const info = await page.locator('.answer-dialog .el-dialog__body').evaluate(el => {
    el.scrollTop = el.scrollHeight
    return { top: el.scrollTop, h: el.scrollHeight, c: el.clientHeight }
  })
  assert.ok(info.top > 0, `弹窗未滚动 ${JSON.stringify(info)}`)
  await page.waitForTimeout(200)
  return info.top
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })

  for (const vp of [{ width: 375, height: 667, tag: '375x667' }, { width: 390, height: 844, tag: '390x844' }]) {
    const { ctx, page, errors } = await newMobilePage(browser, vp, true)

    await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
    await page.locator('.mobile-paper-card').first().waitFor()
    await step(`${vp.tag} 每日试卷无横滚截图`, async () => {
      const d = await noHorizontalScroll(page)
      await page.screenshot({ path: path.join(SHOTS, `p0b-daily-paper-${vp.tag}.png`) })
      return d
    })

    await page.goto(BASE + '/wrong-book', { waitUntil: 'networkidle' })
    await page.locator('.wrong-book-page').waitFor()
    await step(`${vp.tag} 错题本无横滚截图`, async () => {
      const d = await noHorizontalScroll(page)
      await page.screenshot({ path: path.join(SHOTS, `p0b-wrong-book-${vp.tag}.png`) })
      return d
    })

    await openAnswer(page)
    await step(`${vp.tag} 选项行 ≥44px / 行距 ≥12px`, () => verifyTouch(page))
    await step(`${vp.tag} 整行可点（点空白区域选中）`, async () => {
      const row = page.locator('.answer-dialog .option-row').first()
      await row.scrollIntoViewIfNeeded()
      await page.waitForTimeout(150)
      const box = await row.boundingBox()
      await page.mouse.click(box.x + box.width * 0.8, box.y + box.height / 2)
      await page.waitForTimeout(150)
      const checked = await row.locator('.el-radio.is-checked, .el-checkbox.is-checked').count()
      assert.ok(checked >= 1, '整行点击未选中')
      return '行右侧空白点击命中'
    })
    await step(`${vp.tag} 答题页无横滚 + 截图`, async () => {
      const d = await noHorizontalScroll(page)
      await page.screenshot({ path: path.join(SHOTS, `p0b-answer-${vp.tag}.png`) })
      return d
    })
    await step(`${vp.tag} 描述表 label 不竖排`, () => verifyDescriptionLabels(page))
    await step(`${vp.tag} 提交按钮在 footer / 非滚动态不与选项相交`, async () => {
      await page.locator('.answer-dialog .el-dialog__body').evaluate(el => { el.scrollTop = 0 })
      await page.waitForTimeout(100)
      return verifySubmitGeometry(page, `${vp.tag} 首开非滚动`)
    })

    await step(`${vp.tag} 滚动到底：提交按钮不与选项相交 + 截图`, async () => {
      const top = await scrollToBottom(page)
      await verifySubmitGeometry(page, `${vp.tag} 滚动到底`, vp.tag)
      return `滚动 ${top}px 后仍不相交`
    })

    await step(`${vp.tag} 关闭再打开：非滚动态不与选项相交`, async () => {
      const closeBtn = page.locator('.answer-dialog .dialog-footer button').filter({ hasText: '关闭' })
      await closeBtn.click()
      await page.locator('.answer-dialog').waitFor({ state: 'hidden' })
      await page.locator('.mobile-paper-card').first().click()
      await page.locator('.answer-dialog .footer-submit').waitFor()
      await page.locator('.answer-dialog .el-dialog__body').evaluate(el => { el.scrollTop = 0 })
      await page.waitForTimeout(300)
      return verifySubmitGeometry(page, `${vp.tag} 重开非滚动`)
    })
    await step(`${vp.tag} 重开后滚动到底：提交按钮不与选项相交`, async () => {
      const top = await scrollToBottom(page)
      return `${await verifySubmitGeometry(page, `${vp.tag} 重开滚动到底`)}；滚动 ${top}px`
    })

    await step(`${vp.tag} retest 标记不挤标题`, async () => {
      await page.goto(BASE + '/daily-paper?paper=9&from=retest', { waitUntil: 'networkidle' })
      await page.locator('.retest-tag').waitFor()
      assert.ok(await page.locator('.retest-tag').isVisible(), 'retest 标记不可见')
      const titleBox = await page.locator('.page-title').first().boundingBox()
      assert.ok(titleBox.height <= 32, `标题高度 ${titleBox.height}（被挤成两行）`)
      const fontSize = await page.locator('.retest-tag').evaluate(el => getComputedStyle(el).fontSize)
      assert.strictEqual(fontSize, '12px', `标记字号 ${fontSize}`)
      const d = await noHorizontalScroll(page)
      await page.screenshot({ path: path.join(SHOTS, `p0b-retest-${vp.tag}.png`) })
      return `标题高 ${titleBox.height}px；标记 ${fontSize}；横滚 ${d}`
    })
    await step(`${vp.tag} console 无错误`, async () => {
      assert.strictEqual(errors.length, 0, errors.join(' | '))
      return '0'
    })
    await ctx.close()
  }

  // 桌面回归：提交按钮仍留在内容流，footer 不再渲染窄屏按钮，桌面布局不变
  {
    const { ctx, page } = await newMobilePage(browser, { width: 1440, height: 900 }, true)
    await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
    await page.locator('.paper-desktop-table .el-table__row').first().click()
    await page.locator('.answer-dialog .option-row').first().waitFor()
    await step('1440 桌面提交按钮留在内容流', async () => {
      const pos = await page.locator('.answer-dialog .el-dialog__body .submit-row')
        .evaluate(el => getComputedStyle(el).position)
      assert.strictEqual(pos, 'static', `position=${pos}`)
      assert.strictEqual(await page.locator('.answer-dialog .footer-submit').count(), 0,
        '桌面不应渲染 footer 提交按钮')
      await page.screenshot({ path: path.join(SHOTS, 'p0b-desktop-answer-1440x900.png') })
      return 'static，footer 无窄屏按钮（桌面布局不变）'
    })
    await ctx.close()
  }

  fs.writeFileSync(path.join(SHOTS, 'p0b-results.json'), JSON.stringify(results, null, 2))
  await browser.close()
  const failed = results.filter(r => !r.pass).length
  console.log('TOTAL', results.length, 'FAILED', failed)
  process.exit(failed ? 1 : 0)
})().catch(e => { console.error('FATAL', e); process.exit(2) })
