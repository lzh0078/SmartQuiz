// 6.9.29 P0-B 验证：选项触控尺寸/整行可点、提交条 sticky、retest 标记、无横滚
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

async function verifyTouch(page, label) {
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

async function verifySticky(page, label, screenshotSuffix) {
  const bar = page.locator('.answer-dialog .submit-row')
  const pos = await bar.evaluate(el => getComputedStyle(el).position)
  assert.strictEqual(pos, 'sticky', `position=${pos}`)
  const topBox = await bar.boundingBox()
  const vh = await page.evaluate(() => document.documentElement.clientHeight)
  assert.ok(topBox.y + topBox.height <= vh + 1, `初始态按钮超出视口 ${topBox.y + topBox.height}/${vh}`)

  // 把弹窗内容滚到最底，验证按钮仍在视口底部、内容可滚
  const scrolled = await page.locator('.answer-dialog .el-dialog__body').evaluate(el => {
    el.scrollTop = el.scrollHeight
    return { top: el.scrollTop, h: el.scrollHeight, c: el.clientHeight }
  })
  assert.ok(scrolled.top > 0, `弹窗未滚动 ${JSON.stringify(scrolled)}`)
  await page.waitForTimeout(200)
  const bottomBox = await bar.boundingBox()
  const bodyBox = await page.locator('.answer-dialog .el-dialog__body').boundingBox()
  assert.ok(bottomBox.y + bottomBox.height <= vh + 1, `滚动后按钮超出视口`)
  const padBottom = await page.locator('.answer-dialog .el-dialog__body')
    .evaluate(el => parseFloat(getComputedStyle(el).paddingBottom))
  const gap = bodyBox.y + bodyBox.height - padBottom - (bottomBox.y + bottomBox.height)
  assert.ok(Math.abs(gap) <= 8, `按钮未贴在弹窗内容区底部，gap=${gap}`)
  await page.screenshot({ path: path.join(SHOTS, `p0b-answer-scrolled-${screenshotSuffix}.png`) })
  return `position=sticky；滚动 ${scrolled.top}px；按钮距内容区底 ${Math.round(gap)}px`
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
    await step(`${vp.tag} 选项行 ≥44px / 行距 ≥12px`, () => verifyTouch(page, vp.tag))
    await step(`${vp.tag} 整行可点（点空白区域选中）`, async () => {
      const row = page.locator('.answer-dialog .option-row').first()
      await row.scrollIntoViewIfNeeded()
      await page.waitForTimeout(150)
      const box = await row.boundingBox()
      // 点在选项文字右侧的空白 label 区域（文字很短），验证整行而非小圆圈可点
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
    await step(`${vp.tag} 提交按钮 sticky 常驻`, async () =>
      verifySticky(page, vp.tag, vp.tag))

    await step(`${vp.tag} retest 标记不挤标题`, async () => {
      // 截页面头部（不打开答题弹窗），才能看到标题与重练标记同排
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

  // 桌面回归：sticky 只在窄屏生效，桌面提交按钮保持原位
  {
    const { ctx, page } = await newMobilePage(browser, { width: 1440, height: 900 }, true)
    await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
    await page.locator('.paper-desktop-table .el-table__row').first().click()
    await page.locator('.answer-dialog .option-row').first().waitFor()
    await step('1440 桌面提交按钮不 sticky', async () => {
      const pos = await page.locator('.answer-dialog .submit-row').evaluate(el => getComputedStyle(el).position)
      assert.strictEqual(pos, 'static', `position=${pos}`)
      await page.screenshot({ path: path.join(SHOTS, 'p0b-desktop-answer-1440x900.png') })
      return 'static（桌面布局不变）'
    })
    await ctx.close()
  }

  fs.writeFileSync(path.join(SHOTS, 'p0b-results.json'), JSON.stringify(results, null, 2))
  await browser.close()
  const failed = results.filter(r => !r.pass).length
  console.log('TOTAL', results.length, 'FAILED', failed)
  process.exit(failed ? 1 : 0)
})().catch(e => { console.error('FATAL', e); process.exit(2) })
