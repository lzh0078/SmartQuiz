/**
 * 6.9.30 任务 A：填空空格线归一化回归（Node 内置 node:test，无新增依赖）。
 *
 * 运行：cd frontend && node --test tests/blankLine.test.mjs
 * 覆盖任务书 §1.3 的 6 项基础回归，以及题号 208/188/189/190/192 的真实题干渲染。
 * 真实文本来自生产库导出 _work/review/lim_samples.json（含生产库 id 与原文），不硬编码编造。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import katex from 'katex'
import { hasMathMark, normalizePseudoLatex, NORMALIZE_RULES } from '../src/utils/mathNormalize.js'

function render(src) {
  return katex.renderToString(normalizePseudoLatex(src), {
    throwOnError: true,
    strict: false,
    trust: false,
  })
}

// 模拟 MathText.vue 的切段渲染：按 CJK 边界切段，仅对含数学标记的非中文段渲染。
const CJK_CLASS = '\\u3040-\\u30FF\\u3400-\\u4DBF\\u4E00-\\u9FFF\\uF900-\\uFAFF\\uAC00-\\uD7AF\\u3000-\\u303F\\uFF01-\\uFF60\\uFFE0-\\uFFE6'
const CJK_RE = new RegExp('[' + CJK_CLASS + ']', 'u')
const CJK_RUN_RE = new RegExp('([' + CJK_CLASS + ']+)', 'u')
function renderSegments(src) {
  const source = String(src)
  if (!hasMathMark(source)) return ''
  const pieces = source.split(CJK_RUN_RE).filter((p) => p.length > 0)
  let html = ''
  for (const piece of pieces) {
    if (CJK_RE.test(piece) || !hasMathMark(piece)) continue
    html += katex.renderToString(normalizePseudoLatex(piece), {
      displayMode: false, throwOnError: true, strict: false, trust: false,
    })
  }
  return html
}

// ---- §1.3 六项基础回归 ----
test('§1.3-1 lim(...)=________ 归一化含 underline 且 KaTeX 渲染成功', () => {
  const src = 'lim(x→0) x²·arctan(1/x) =________'
  const out = normalizePseudoLatex(src)
  assert.match(out, /\\underline\{\\hspace\{2\.5em\}\}/)
  const html = render(src)
  assert.equal(html.includes('katex-error'), false)
  assert.match(html, /class="katex"/)
})

test('§1.3-2 则 lim g(x)=________ 渲染成功', () => {
  const html = renderSegments('则 lim g(x)=________')
  assert.match(html, /class="katex"/)
  assert.equal(html.includes('katex-error'), false)
})

test('§1.3-3 x_{1}+x_{2} 合法下标不被改动', () => {
  assert.equal(normalizePseudoLatex('x_{1}+x_{2}'), 'x_{1}+x_{2}')
})

test('§1.3-4 a_1+a_2 合法下标不被改动', () => {
  assert.equal(normalizePseudoLatex('a_1+a_2'), 'a_1+a_2')
})

test('§1.3-5 全角 ＿＿＿ 连续 3+ 转成 underline', () => {
  const out = normalizePseudoLatex('设＿＿＿为常数')
  assert.match(out, /\\underline\{\\hspace\{2\.5em\}\}/)
  assert.equal(out.includes('＿'), false)
})

test('§1.3-6 单个下划线 _ 不处理', () => {
  assert.equal(normalizePseudoLatex('a_b'), 'a_b')
  assert.equal(normalizePseudoLatex('_'), '_')
})

test('§1.3-7 两个连续下划线 __ 不处理，三个才处理', () => {
  assert.equal(normalizePseudoLatex('a__b'), 'a__b')
  assert.match(normalizePseudoLatex('a___b'), /\\underline/)
})

// ---- 真实题干：题号 208/188/189/190/192 ----
const SAMPLES = new URL('../../_work/review/lim_samples.json', import.meta.url)
const samples = JSON.parse(fs.readFileSync(SAMPLES, 'utf-8'))
const REAL_IDS = [208, 188, 189, 190, 192]

for (const qid of REAL_IDS) {
  test(`真实题号 ${qid} 题干渲染成功（.katex 存在且无 katex-error）`, () => {
    const records = samples.filter((s) => s.id === qid)
    assert.ok(records.length > 0, `题号 ${qid} 应有生产库导出记录`)
    // content 优先；188 生产导出仅有 explanation，取其真实文本（含真实公式）。
    const rec = records.find((s) => s.field === 'content') || records[0]
    const html = renderSegments(rec.text)
    assert.match(html, /class="katex"/, `题号 ${qid} 应渲染出 .katex；原文：${rec.text}`)
    assert.equal(html.includes('katex-error'), false, `题号 ${qid} 不应有 katex-error；原文：${rec.text}`)
  })
}

// 规则顺序：规则 15（填空线）在末尾区域（6.9.55 在其后追加 max/min 规则 16），且不影响已生成的下标。
test('规则 15 位于规则表末尾区域，且不误伤前面生成的下标', () => {
  assert.deepEqual(NORMALIZE_RULES.slice(-2).map((r) => r.id), [15, 16])
  const out = normalizePseudoLatex('F(x2)-F(x1) 则 lim g(x)=________')
  assert.match(out, /F\(x_\{2\}\)-F\(x_\{1\}\)/)
  assert.match(out, /\\underline\{\\hspace\{2\.5em\}\}/)
})
