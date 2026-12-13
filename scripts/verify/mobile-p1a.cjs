// 6.9.29 P1-A 验证：错题本 <768px 卡片列表，375 无横滚、≥8 行可滚动、查看打开明细、桌面仍表格。
// 几何断言沿用 P0-B 修正后的写法：先取元素在滚动可视区内的可见部分再判可见性，不用裸 boundingBox。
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

// 元素在滚动可视区（document viewport）内的可见部分；完全被裁切返回 null。
function visiblePart(box, viewport) {
  const x = Math.max(box.x, viewport.x)
  const y = Math.max(box.y, viewport.y)
  const right = Math.min(box.x + box.width, viewport.x + viewport.width)
  const bottom = Math.min(box.y + box.height, viewport.y + viewport.height)
  if (right <= x || bottom <= y) return null
  return { x, y, width: right - x, height: bottom - y }
}

// 覆盖 summary 接口：10 个分组（≥8），字段名与后端一致。
async function seedManyGroups(page) {
  await page.route(/^http:\/\/127\.0\.0\.1:5173\/api\/wrong-book\/summary\//, async route => {
    const groups = []
    for (let i = 1; i <= 10; i++) {
      groups.push({
        knowledge_point_id: i,
        knowledge_point_name: `知识点${i}：函数与导数应用`,
        subject_name: '数学',
        total: i + 2,
        unmastered: i % 3 + 1,
        mastered: i % 2,
        last_wrong_at: `2026-12-${String(i).padStart(2, '0')} 10:30`,
      })
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ total: 55, unmastered_total: 20, mastered_total: 5, groups }),
    })
  })
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })

  for (const vp of [{ width: 375, height: 667, tag: '375x667' }, { width: 390, height: 844, tag: '390x844' }]) {
    const { ctx, page, errors } = await newMobilePage(browser, vp, true)
    await seedManyGroups(page)
    await page.goto(BASE + '/wrong-book', { waitUntil: 'networkidle' })
    await page.locator('.mobile-wrong-card').first().waitFor()

    await step(`${vp.tag} 错题本无横滚 + 卡片截图`, async () => {
      const d = await noHorizontalScroll(page)
      await page.screenshot({ path: path.join(SHOTS, `p1a-wrong-book-${vp.tag}.png`) })
      return d
    })

    await step(`${vp.tag} 表格隐藏 / 卡片显示（≥8 行）`, async () => {
      const tableVisible = await page.locator('.summary-desktop-table').isVisible()
      assert.strictEqual(tableVisible, false, '窄屏表格仍可见')
      const n = await page.locator('.mobile-wrong-card').count()
      assert.ok(n >= 8, `卡片仅 ${n} 张`)
      const listVisible = await page.locator('.mobile-wrong-list').isVisible()
      assert.strictEqual(listVisible, true, '卡片列表不可见')
      return `表格隐藏；卡片 ${n} 张`
    })

    await step(`${vp.tag} 卡片字段完整（名称/标签/时间/查看）`, async () => {
      const card = page.locator('.mobile-wrong-card').first()
      assert.ok((await card.locator('.wrong-card-title').innerText()).trim().length > 0, '缺知识点名')
      const tags = await card.locator('.wrong-card-tags .el-tag').allInnerTexts()
      assert.strictEqual(tags.length, 3, `小标签应 3 个，实际 ${tags.join('/')}`)
      assert.ok(tags.some(t => t.includes('错题')) && tags.some(t => t.includes('未掌握')) && tags.some(t => t.includes('已掌握')),
        `标签内容不符：${tags.join('/')}`)
      const time = await card.locator('.wrong-card-time').innerText()
      assert.ok(time.includes('最近错误'), '缺最近错误时间')
      assert.ok(await card.locator('.wrong-card-view').isVisible(), '缺「查看」按钮')
      return `标签 ${tags.map(t => t.trim()).join('、')}；时间 ${time.trim()}`
    })

    await step(`${vp.tag} 列表可滚动（≥8 行内容超出视口）`, async () => {
      const d = await page.evaluate(() => ({
        sh: document.documentElement.scrollHeight,
        ch: document.documentElement.clientHeight,
      }))
      assert.ok(d.sh > d.ch + 40, `列表不可滚动 sh=${d.sh} ch=${d.ch}`)
      // 裁切版几何：滚动到底后最后一张卡片仍在可视区内可见
      await page.evaluate(() => { document.documentElement.scrollTop = document.documentElement.scrollHeight })
      await page.waitForTimeout(150)
      const last = page.locator('.mobile-wrong-card').last()
      const lastBox = await last.boundingBox()
      const vpBox = { x: 0, y: 0, width: vp.width, height: vp.height }
      assert.ok(visiblePart(lastBox, vpBox), '滚到底后末卡不可见')
      await page.evaluate(() => { document.documentElement.scrollTop = 0 })
      return `scrollHeight=${d.sh} > ${d.ch}；末卡可见`
    })

    await step(`${vp.tag} 「查看」打开明细弹窗`, async () => {
      const card = page.locator('.mobile-wrong-card').first()
      const title = (await card.locator('.wrong-card-title').innerText()).trim()
      await card.locator('.wrong-card-view').click()
      await page.locator('.el-dialog').waitFor({ state: 'visible' })
      const dialogTitle = await page.locator('.el-dialog__title').innerText()
      assert.ok(dialogTitle.includes(title), `弹窗标题「${dialogTitle}」不含知识点名「${title}」`)
      await page.locator('.wrong-item').first().waitFor()
      return `明细弹窗打开，标题「${dialogTitle.trim()}」`
    })

    await step(`${vp.tag} console 无错误`, async () => {
      assert.strictEqual(errors.length, 0, errors.join(' | '))
      return '0'
    })
    await ctx.close()
  }

  // 桌面回归：表格可见、卡片隐藏
  {
    const { ctx, page } = await newMobilePage(browser, { width: 1440, height: 900 }, true)
    await seedManyGroups(page)
    await page.goto(BASE + '/wrong-book', { waitUntil: 'networkidle' })
    await page.locator('.summary-desktop-table').waitFor({ state: 'visible' })
    await step('1440 桌面错题本仍是表格', async () => {
      assert.ok(await page.locator('.summary-desktop-table').isVisible(), '桌面表格不可见')
      assert.strictEqual(await page.locator('.mobile-wrong-list').isVisible(), false, '桌面卡片列表未隐藏')
      const rows = await page.locator('.summary-desktop-table .el-table__row').count()
      assert.ok(rows >= 8, `桌面表格仅 ${rows} 行`)
      await page.screenshot({ path: path.join(SHOTS, 'p1a-desktop-wrong-book-1440x900.png') })
      return `表格 ${rows} 行；卡片隐藏`
    })
    await ctx.close()
  }

  fs.writeFileSync(path.join(SHOTS, 'p1a-results.json'), JSON.stringify(results, null, 2))
  await browser.close()
  const failed = results.filter(r => !r.pass).length
  console.log('TOTAL', results.length, 'FAILED', failed)
  process.exit(failed ? 1 : 0)
})().catch(e => { console.error('FATAL', e); process.exit(2) })
