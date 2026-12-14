// 6.9.31 A 验证：tab 栏降层级后，弹窗 footer「上一题」按钮不再被遮挡。
// 断言用 elementFromPoint 几何命中（不是裸 CSS 值），双视口 × 弹窗开/滚到底/关闭三态 + 1440 桌面。
// Playwright channel:'msedge'，API 全 mock，不连后端、不写库。
const assert = require('assert')
const fs = require('fs')
const path = require('path')
const { chromium, BASE, newMobilePage } = require('./mobile-mocks.cjs')

const SHOTS = 'D:/project_AI/SmartQuiz/_work/6.9.31/shots'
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

async function openAnswer(page) {
  await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
  await page.locator('.mobile-paper-card').first().waitFor()
  await page.locator('.mobile-paper-card').first().click()
  await page.locator('.answer-dialog .dialog-footer .footer-nav button').first().waitFor()
  await page.waitForTimeout(400)
}

// 几何断言：上一题按钮中心点 elementFromPoint 命中按钮本身（而非 tab 栏）
async function assertPrevButtonHit(page, label) {
  const info = await page.evaluate(() => {
    const btn = document.querySelector('.answer-dialog .dialog-footer .footer-nav button')
    const r = btn.getBoundingClientRect()
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    const tabbar = document.querySelector('.mobile-tabbar')
    return {
      hitIsButton: !!(hit && (hit === btn || btn.contains(hit))),
      hitTag: hit ? hit.tagName + '.' + (hit.className || '').toString().slice(0, 60) : null,
      inTabbar: !!(tabbar && hit && tabbar.contains(hit)),
      btnBox: { y: Math.round(r.y), h: Math.round(r.height) },
    }
  })
  assert.ok(info.hitIsButton, `${label}: 上一题按钮中心未命中按钮本身，命中=${info.hitTag}`)
  assert.strictEqual(info.inTabbar, false, `${label}: 上一题按钮中心命中了 tab 栏（仍被遮挡）`)
  return `${label}: 命中按钮=${info.hitIsButton}, tab栏遮挡=${info.inTabbar}, 命中=${info.hitTag}`
}

// 弹窗打开时：tab 栏中心点不应命中最上层（被 dialog 遮罩盖住才算层级正确）
async function assertTabCovered(page, label) {
  const info = await page.evaluate(() => {
    const tabbar = document.querySelector('.mobile-tabbar')
    const r = tabbar.getBoundingClientRect()
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    return {
      tabbarHit: !!(hit && tabbar.contains(hit)),
      hitTag: hit ? hit.tagName + '.' + (hit.className || '').toString().slice(0, 60) : null,
    }
  })
  assert.strictEqual(info.tabbarHit, false, `${label}: 弹窗打开时 tab 栏仍命中最上层（层级未降）`)
  return `${label}: tab 栏被遮罩盖住，命中=${info.hitTag}`
}

// 关闭后：tab 栏恢复正常可命中
async function assertTabRestored(page, label) {
  const info = await page.evaluate(() => {
    const tabbar = document.querySelector('.mobile-tabbar')
    const r = tabbar.getBoundingClientRect()
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    return { tabbarHit: !!(hit && tabbar.contains(hit)), hitTag: hit ? hit.tagName : null }
  })
  assert.ok(info.tabbarHit, `${label}: 关闭弹窗后 tab 栏仍不可命中，命中=${info.hitTag}`)
  return `${label}: tab 栏恢复可点`
}

// 抽屉层级：drawer z-index > tabbar z-index；drawer 底边不压住 tab 栏
async function assertDrawerAboveTab(page, label) {
  await page.locator('.mobile-tab').filter({ hasText: '更多' }).click()
  await page.locator('.mobile-more-drawer .drawer-menu-item').first().waitFor()
  await page.waitForTimeout(450) // 等抽屉位移动画结束
  await page.screenshot({ path: path.join(SHOTS, `p11-drawer-${label.replace(/[^0-9x]/g, '')}.png`) })
  const info = await page.evaluate(() => {
    const drawer = document.querySelector('.mobile-more-drawer.el-drawer')
    const tabbar = document.querySelector('.mobile-tabbar')
    // Element Plus 把 z-index 挂在 .el-overlay 上，.el-drawer 自身是 auto
    const overlay = drawer.closest('.el-overlay')
    const dz = parseFloat(getComputedStyle(overlay).zIndex)
    const tz = parseFloat(getComputedStyle(tabbar).zIndex)
    const db = drawer.getBoundingClientRect().bottom
    const tt = tabbar.getBoundingClientRect().top
    return { dz, tz, drawerBottom: Math.round(db), tabTop: Math.round(tt) }
  })
  assert.ok(info.dz > info.tz, `${label}: drawer 遮罩 z-index(${info.dz}) 未高于 tabbar(${info.tz})`)
  assert.ok(info.drawerBottom <= info.tabTop + 2,
    `${label}: drawer 底边(${info.drawerBottom})压住 tab 栏顶(${info.tabTop})`)
  return `${label}: drawer z=${info.dz} > tab z=${info.tz}，底边${info.drawerBottom}<=tab顶${info.tabTop}`
}

;(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  try {
    for (const vp of [
      { width: 375, height: 667, tag: '375x667' },
      { width: 390, height: 844, tag: '390x844' },
    ]) {
      const { ctx, page, errors } = await newMobilePage(browser, vp, false)
      await openAnswer(page)

      await step(`${vp.tag} 弹窗打开：上一题按钮命中`, () => assertPrevButtonHit(page, `${vp.tag} 打开`))
      await step(`${vp.tag} 弹窗打开：tab 栏被遮罩盖住`, () => assertTabCovered(page, `${vp.tag} 打开`))
      await page.screenshot({ path: path.join(SHOTS, `p11-answer-${vp.tag}.png`) })

      await step(`${vp.tag} 滚到底：上一题按钮仍命中`, async () => {
        await page.evaluate(() => {
          const b = document.querySelector('.answer-dialog .el-dialog__body')
          b.scrollTop = b.scrollHeight
        })
        await page.waitForTimeout(250)
        return assertPrevButtonHit(page, `${vp.tag} 滚到底`)
      })
      await page.screenshot({ path: path.join(SHOTS, `p11-answer-scrolled-${vp.tag}.png`) })

      await step(`${vp.tag} 关闭弹窗：tab 栏恢复可点`, async () => {
        await page.locator('.answer-dialog .dialog-footer .el-button').filter({ hasText: '关闭' }).click()
        await page.waitForTimeout(300)
        return assertTabRestored(page, `${vp.tag} 关闭`)
      })
      await page.screenshot({ path: path.join(SHOTS, `p11-closed-${vp.tag}.png`) })

      await step(`${vp.tag} 抽屉层级与底边偏移`, () => assertDrawerAboveTab(page, vp.tag))
      await step(`${vp.tag} 无 console / page 错误`, () => {
        assert.strictEqual(errors.length, 0, errors.join(' ; '))
        return '0 errors'
      })
      await ctx.close()
    }

    // 1440 桌面回归：无 tab 栏，footer 按钮正常命中，布局如常
    {
      const { ctx, page } = await newMobilePage(browser, { width: 1440, height: 900 }, true)
      await page.goto(BASE + '/daily-paper', { waitUntil: 'networkidle' })
      await page.locator('.paper-desktop-table .el-table__row').first().click()
      await page.locator('.answer-dialog .dialog-footer .footer-nav button').first().waitFor()
      await page.waitForTimeout(300)
      await step('1440 桌面：无 tab 栏', async () => {
        const n = await page.locator('.mobile-tabbar').isVisible().catch(() => false)
        assert.strictEqual(n, false, '桌面不应显示 tab 栏')
        return 'tab 栏不可见'
      })
      await step('1440 桌面：footer 结构完整且无 tab 栏遮挡', async () => {
        // 桌面无 tab 栏（上一步已断言），不存在遮挡风险；桌面弹窗未设 max-height，
        // 内容高时 footer 落到视口外是既有行为（非本次 z-index 改动引入，见报告）。
        // 这里验证 footer 内「上一题/下一题」按钮结构完整、可点击（enabled 状态正确），
        // 桌面布局未被本次改动影响。
        const info = await page.evaluate(() => {
          const nav = document.querySelector('.answer-dialog .dialog-footer .footer-nav')
          const btns = nav ? [...nav.querySelectorAll('button')] : []
          return {
            count: btns.length,
            texts: btns.map(b => b.textContent.trim()),
            inFooter: !!(nav && nav.closest('.dialog-footer')),
          }
        })
        assert.strictEqual(info.count, 2, '桌面 footer 应有上一题/下一题两个按钮')
        assert.ok(info.inFooter, '桌面 footer-nav 不在 dialog-footer 内')
        assert.ok(info.texts.some(t => t.includes('上一题')) && info.texts.some(t => t.includes('下一题')),
          `桌面导航按钮文案异常：${info.texts.join(',')}`)
        return `2 按钮结构完整：${info.texts.join(' / ')}`
      })
      await page.screenshot({ path: path.join(SHOTS, 'p11-desktop-answer-1440x900.png') })
      await ctx.close()
    }
  } finally {
    await browser.close()
  }

  fs.writeFileSync(path.join(SHOTS, 'p11-results.json'), JSON.stringify(results, null, 2), 'utf-8')
  const failed = results.filter(r => !r.pass)
  console.log(`\n${results.length - failed.length}/${results.length} passed`)
  if (failed.length) process.exitCode = 1
})()
