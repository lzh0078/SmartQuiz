// 6.9.11-D MathText 组件 6 项验收（Playwright 驱动本机 Edge，真实 DOM）
// 自包含：运行时在 frontend/ 下生成临时验收页，结束后删除，不污染工程。
// 需先启动前端开发服务器：npm run dev -- --host 127.0.0.1 --port 5173
const assert = require('assert')
const fs = require('fs')
const path = require('path')

const ROOT = path.resolve(__dirname, '../..')
const FRONTEND = path.join(ROOT, 'frontend')
const OUT = path.join(ROOT, '_work/6.9.11')
const BASE = 'http://127.0.0.1:5173/math-proof.html'
const TEMP_HTML = path.join(FRONTEND, 'math-proof.html')
const TEMP_JS = path.join(FRONTEND, 'src/__math_proof.js')

let chromium
try {
  ({ chromium } = require('playwright'))
} catch (e) {
  ({ chromium } = require('C:/Users/29804/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright'))
}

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

function writeTempPage() {
  fs.mkdirSync(OUT, { recursive: true })
  fs.writeFileSync(TEMP_HTML,
    '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">' +
    '<link rel="icon" href="data:,"><title>MathText 验收临时页</title></head>' +
    '<body style="margin:0;padding:12px;font-family:sans-serif">' +
    '<div id="app"></div><script type="module" src="/src/__math_proof.js"></script>' +
    '</body></html>\n', 'utf8')
  // 用 String.raw 定义真实字符串，再由 JSON.stringify 生成合法的 JS 字面量，避免多层转义出错
  const fixtures = [
    { id: 'c1', name: '1 分段函数', text: String.raw`f(x)=\begin{cases}-1,&x<-2\\0,&-2\le x<2\\1,&x\ge2\end{cases}` },
    { id: 'c2', name: '2 分数', text: String.raw`y=\frac{1}{x}` },
    { id: 'c3', name: '3 中英混排', text: String.raw`已知函数 f(x)=\frac{1}{x}，当 x^2>0 时求值。` },
    { id: 'c4', name: '4 纯文本', text: '已知 x² ≥ 0，√x 有意义。' },
    { id: 'c5', name: '5 非法 LaTeX', text: String.raw`\frac{1` },
    { id: 'c6', name: '6 长公式 375px', text: String.raw`f(x)=\begin{cases}-1,&x<-2\\0,&-2\le x<2\\1,&x\ge2\end{cases}\quad g(x)=\int_{0}^{1}\frac{x^2+1}{x+1}\,dx+\sum_{n=1}^{\infty}\frac{(-1)^{n+1}}{n^2+3n+2}\sin(nx)+\sqrt[3]{x^4+2x^2+1}` },
  ]
  fs.writeFileSync(TEMP_JS, `import { createApp, h } from 'vue'
import MathText from './components/MathText.vue'

const cases = ${JSON.stringify(fixtures, null, 2)}

createApp({
  setup() {
    return () => h('div', { style: 'max-width:680px' },
      cases.map((c) => h('div', { id: c.id, 'data-name': c.name, style: 'margin:8px 0;border:1px solid #ddd;padding:8px' }, [
        h('div', { style: 'font-size:12px;color:#666' }, c.name),
        h(MathText, { text: c.text }),
      ])))
  },
}).mount('#app')
`, 'utf8')
}

function removeTempPage() {
  for (const p of [TEMP_HTML, TEMP_JS]) {
    try { fs.unlinkSync(p) } catch (e) { if (e.code !== 'ENOENT') console.warn('清理临时文件失败:', p, e.message) }
  }
}

;(async () => {
  writeTempPage()
  const browser = await chromium.launch({ channel: 'msedge', headless: true })
  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } })
    const page = await ctx.newPage()
    const consoleErrors = []
    page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()) })
    page.on('pageerror', (e) => consoleErrors.push('PAGEERROR: ' + e.message))
    await page.goto(BASE, { waitUntil: 'networkidle' })
    await page.locator('#c6 .katex').waitFor()

    await step('1 分段函数渲染为三段（不是源码）', async () => {
      const c = page.locator('#c1')
      assert.ok((await c.locator('.katex').count()) >= 1, '未渲染 KaTeX')
      assert.ok((await c.locator('.katex-display').count()) >= 1, '非 display 模式')
      assert.ok(!(await c.innerText()).includes('\\begin{cases}'), '仍显示源码')
      const rows = await c.locator('.katex-display mtable mtr').count()
      assert.ok(rows >= 3, `分段行数仅 ${rows}`)
      await c.screenshot({ path: `${OUT}/D_case1_cases.png` })
      return `katex=1 display=1 分段行=${rows}`
    })

    await step('2 分数正常渲染', async () => {
      const c = page.locator('#c2')
      assert.ok((await c.locator('.frac-line').count()) >= 1, '未找到分数线')
      await c.screenshot({ path: `${OUT}/D_case2_frac.png` })
      return `分数线=${await c.locator('.frac-line').count()}`
    })

    await step('3 中英混排无乱码', async () => {
      const c = page.locator('#c3')
      const text = (await c.innerText()).replace(/\s+/g, '')
      assert.ok(text.includes('已知函数') && text.includes('当'), '中文丢失')
      assert.ok((await c.locator('.katex').count()) >= 2, '公式段未渲染')
      assert.ok(!text.includes('\uFFFD'), '出现乱码')
      await c.screenshot({ path: `${OUT}/D_case3_mixed.png` })
      return `katex段=${await c.locator('.katex').count()}`
    })

    await step('4 纯文本一个字不变', async () => {
      const c = page.locator('#c4')
      const original = '已知 x² ≥ 0，√x 有意义。'
      assert.strictEqual((await c.locator('.math-text').innerText()).trim(), original, '纯文本被改写')
      assert.strictEqual(await c.locator('.katex').count(), 0, '不应渲染 KaTeX')
      await c.screenshot({ path: `${OUT}/D_case4_plain.png` })
      return `原样保留="${original}"`
    })

    await step('5 非法 LaTeX 降级且不报错', async () => {
      const c = page.locator('#c5')
      assert.strictEqual((await c.locator('.math-text').innerText()).trim(), '\\frac{1', '未降级为原文')
      assert.strictEqual(await c.locator('.katex').count(), 0, '非法公式不应产生 KaTeX')
      assert.strictEqual(consoleErrors.length, 0, 'console 报错: ' + consoleErrors.join(' | '))
      await c.screenshot({ path: `${OUT}/D_case5_invalid.png` })
      return '降级为纯文本，console 错误 0'
    })

    await step('6 375px 公式不溢出、可横向滚动', async () => {
      await page.setViewportSize({ width: 375, height: 812 })
      await page.waitForTimeout(150)
      const m = await page.evaluate(() => {
        const root = document.querySelector('#c6 .math-text--display')
        const el = root.querySelector('.katex-display')
        return {
          docScroll: document.documentElement.scrollWidth,
          elScroll: el.scrollWidth, elClient: el.clientWidth,
          overflowX: getComputedStyle(el).overflowX,
          rootOverflowX: getComputedStyle(root).overflowX,
          katex: document.querySelectorAll('#c6 .katex').length,
        }
      })
      assert.ok(m.katex >= 1, '公式未渲染')
      assert.ok(m.docScroll <= 375, `页面横向溢出 ${m.docScroll}`)
      assert.strictEqual(m.overflowX, 'auto', '容器不可横向滚动')
      assert.ok(m.elScroll > m.elClient, '未触发内部滚动')
      await page.locator('#c6').screenshot({ path: `${OUT}/D_case6_mobile375.png` })
      return `docScroll=${m.docScroll} 容器=${m.elClient}/${m.elScroll} overflowX=${m.overflowX}`
    })

    fs.writeFileSync(`${OUT}/D_component_results.json`, JSON.stringify(results, null, 2))
    fs.writeFileSync(`${OUT}/D_component_console.log`, consoleErrors.join('\n') || '(无 console 错误)')
  } finally {
    await browser.close()
    removeTempPage()
  }
  const failed = results.filter(r => !r.pass).length
  console.log('TOTAL', results.length, 'FAILED', failed)
  process.exit(failed ? 1 : 0)
})().catch(e => { removeTempPage(); console.error('FATAL', e); process.exit(2) })
