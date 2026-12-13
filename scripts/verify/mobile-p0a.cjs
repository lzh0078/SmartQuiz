// 6.9.29 P0-A 验证：窄屏底部 tab + 「更多」抽屉 + 逐页可达 + 无横滚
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

const MENUS = [
  { title: '首页', path: '/', slug: 'home', selector: '.dashboard-page' },
  { title: '每日试卷', path: '/daily-paper', slug: 'daily-paper', selector: '.page-container' },
  { title: '错题本', path: '/wrong-book', slug: 'wrong-book', selector: '.wrong-book-page' },
  { title: '题库管理', path: '/questions', slug: 'questions', selector: '.page-container' },
  { title: '学科管理', path: '/subjects', slug: 'subjects', selector: '.page-container' },
  { title: '知识点管理', path: '/knowledge-points', slug: 'knowledge-points', selector: '.page-container' },
  { title: '导入管理', path: '/imports', slug: 'imports', selector: '.page-container' },
  { title: 'API 测试', path: '/api-test', slug: 'api-test', selector: '.app-container' },
]
const BASE_MENUS = MENUS.slice(0, 3)

async function openDrawer(page) {
  await page.locator('.mobile-tab').filter({ hasText: '更多' }).click()
  await page.locator('.mobile-more-drawer .drawer-menu-item').first().waitFor()
  // el-drawer 的 btt 入场动画约 300ms，截图前等它落位
  await page.waitForTimeout(450)
}

async function noHorizontalScroll(page) {
  const d = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    cw: document.documentElement.clientWidth,
  }))
  assert.ok(d.sw <= d.cw + 1, `scrollWidth=${d.sw} clientWidth=${d.cw}`)
  return `${d.sw}/${d.cw}`
}

async function visitEach(page, menus, viewportLabel, showSlugs) {
  for (const menu of menus) {
    await openDrawer(page)
    await page.locator('.mobile-more-drawer .drawer-menu-item')
      .filter({ hasText: menu.title }).click()
    await page.waitForURL(u => new URL(u).pathname === menu.path)
    await page.locator(menu.selector).first().waitFor()
    await page.waitForTimeout(200)
    const dims = await noHorizontalScroll(page)
    if (showSlugs.includes(menu.slug)) {
      await page.screenshot({ path: path.join(SHOTS, `p0a-${menu.slug}-${viewportLabel}.png`), fullPage: false })
    }
    results.push({ name: `可达 ${menu.title} @${viewportLabel}`, pass: true, detail: `${menu.path} 横滚 ${dims}` })
    console.log('PASS 可达', menu.title, menu.path, dims)
    // 回到首页，保证下一个菜单从干净状态打开
    await page.goto(BASE + '/', { waitUntil: 'networkidle' })
    await page.locator('.mobile-tabbar').waitFor()
  }
}

async function captureAnswer(page, suffix) {
  await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
  await page.locator('.mobile-paper-card').first().waitFor()
  await page.locator('.mobile-paper-card').first().click()
  await page.locator('.answer-dialog .option-row').first().waitFor()
  await page.waitForTimeout(250)
  await page.screenshot({ path: path.join(SHOTS, `p0a-answer-${suffix}.png`), fullPage: false })
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })

  // ---- 管理员 375×667 ----
  {
    const { ctx, page, errors } = await newMobilePage(browser, { width: 375, height: 667 }, true)
    await page.goto(BASE + '/', { waitUntil: 'networkidle' })
    await step('375 底部 tab 为 4 项', async () => {
      const texts = await page.locator('.mobile-tab').allInnerTexts()
      assert.deepStrictEqual(texts.map(t => t.trim()), ['首页', '每日试卷', '错题本', '更多'])
      return texts.join('/')
    })
    // 任务书正文写「管理员 7 项」，但 §2.1 配置是 3 基础 + 5 管理 = 8 项；
    // 按配置实现（保留全部有权限页面），不人为删项。
    await step('375 抽屉管理员 8 项（配置 3+5）+ 打开态截图', async () => {
      await openDrawer(page)
      const texts = await page.locator('.drawer-menu-item').allInnerTexts()
      assert.strictEqual(texts.length, 8, texts.join(','))
      await page.screenshot({ path: path.join(SHOTS, 'p0a-drawer-admin-375x667.png') })
      return texts.map(t => t.trim()).join('、')
    })
    await step('375 底部 tab 三项跳转正常', async () => {
      await page.keyboard.press('Escape')
      await page.waitForTimeout(200)
      for (const menu of BASE_MENUS) {
        await page.locator('.mobile-tab').filter({ hasText: menu.title }).click()
        await page.waitForURL(u => new URL(u).pathname === menu.path)
      }
      return '首页/每日试卷/错题本均可点'
    })
    await visitEach(page, MENUS, '375x667', ['wrong-book', 'daily-paper'])
    await step('375 答题页截图', async () => {
      await captureAnswer(page, '375x667')
      return '已截图'
    })
    await step('375 console 无错误', async () => {
      assert.strictEqual(errors.length, 0, errors.join(' | '))
      return '0'
    })
    await ctx.close()
  }

  // ---- 普通用户 375×667 ----
  {
    const { ctx, page, errors } = await newMobilePage(browser, { width: 375, height: 667 }, false)
    await page.goto(BASE + '/', { waitUntil: 'networkidle' })
    await step('普通用户抽屉仅 3 项', async () => {
      await openDrawer(page)
      const texts = await page.locator('.drawer-menu-item').allInnerTexts()
      assert.strictEqual(texts.length, 3, texts.join(','))
      await page.screenshot({ path: path.join(SHOTS, 'p0a-drawer-user-375x667.png') })
      return texts.map(t => t.trim()).join('、')
    })
    await page.goto(BASE + '/', { waitUntil: 'networkidle' })
    await visitEach(page, BASE_MENUS, '375x667-user', [])
    await step('普通用户 console 无错误', async () => {
      assert.strictEqual(errors.length, 0, errors.join(' | '))
      return '0'
    })
    await ctx.close()
  }

  // ---- 390×844 管理员：抽屉 + 关键页 ----
  {
    const { ctx, page } = await newMobilePage(browser, { width: 390, height: 844 }, true)
    await page.goto(BASE + '/', { waitUntil: 'networkidle' })
    await step('390 抽屉打开态截图 + 无横滚', async () => {
      await openDrawer(page)
      await page.screenshot({ path: path.join(SHOTS, 'p0a-drawer-admin-390x844.png') })
      return await noHorizontalScroll(page)
    })
    await page.goto(BASE + '/', { waitUntil: 'networkidle' })
    await visitEach(page, MENUS.slice(0, 3), '390x844', ['wrong-book', 'daily-paper'])
    await step('390 答题页截图', async () => {
      await captureAnswer(page, '390x844')
      return '已截图'
    })
    await ctx.close()
  }

  // ---- 桌面 1440×900：布局不变 ----
  {
    const { ctx, page } = await newMobilePage(browser, { width: 1440, height: 900 }, true)
    await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
    await step('1440 侧栏可见 / 底部 tab 隐藏', async () => {
      assert.ok(await page.locator('.app-sidebar').isVisible(), '侧栏不可见')
      assert.ok(!(await page.locator('.mobile-tabbar').isVisible()), '桌面出现底部 tab')
      await page.screenshot({ path: path.join(SHOTS, 'p0a-desktop-daily-1440x900.png') })
      return '侧栏正常、无 tab'
    })
    await ctx.close()
  }

  fs.writeFileSync(path.join(SHOTS, 'p0a-results.json'), JSON.stringify(results, null, 2))
  await browser.close()
  const failed = results.filter(r => !r.pass).length
  console.log('TOTAL', results.length, 'FAILED', failed)
  process.exit(failed ? 1 : 0)
})().catch(e => { console.error('FATAL', e); process.exit(2) })
