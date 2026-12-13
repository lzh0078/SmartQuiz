/**
 * 用真实题库片段验证「裸 lim」修复效果：
 *  ① 归一化后是否还残留未转换的裸 lim
 *  ② 纯公式片段能否被 KaTeX 正常渲染（无异常）
 */
import fs from 'node:fs'
import katex from 'katex'
import { hasMathMark, normalizePseudoLatex } from '../src/utils/mathNormalize.js'

const CJK = /[\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\uAC00-\uD7AF\u3000-\u303F\uFF01-\uFF60\uFFE0-\uFFE6]/
const SAMPLES = new URL('../../_work/review/lim_samples.json', import.meta.url)
const samples = JSON.parse(fs.readFileSync(SAMPLES, 'utf-8'))

let residualBare = 0
let renderOk = 0
let renderFail = 0
let skipped = 0
const fails = []
const residualSamples = []

for (const s of samples) {
  const src = s.text
  if (!hasMathMark(src)) {
    skipped += 1
    continue
  }
  const out = normalizePseudoLatex(src)

  // 残留裸 lim：lim 前面不是反斜杠、后面不是字母
  const bare = /(^|[^\\A-Za-z])lim(?![A-Za-z])/
  if (bare.test(out)) {
    residualBare += 1
    if (residualSamples.length < 5) residualSamples.push({ id: s.id, out: out.slice(0, 120) })
  }

  // 纯公式片段才做 KaTeX 渲染检查（混排由组件切段后逐段渲染）
  if (CJK.test(out)) {
    continue
  }
  try {
    katex.renderToString(out, { displayMode: true, throwOnError: true, strict: false, trust: false })
    renderOk += 1
  } catch (e) {
    renderFail += 1
    if (fails.length < 6) fails.push({ id: s.id, msg: e.message.slice(0, 90), out: out.slice(0, 110) })
  }
}

console.log('=== 真实片段回归（样本 %d 条）===' % samples.length)
console.log('  未进入渲染（无数学标记）=', skipped)
console.log('  归一化后仍残留裸 lim =', residualBare)
console.log('  纯公式渲染成功 =', renderOk, ' 失败 =', renderFail)
if (residualSamples.length) {
  console.log('  --- 残留样例 ---')
  for (const r of residualSamples) console.log('    id=%s %s', r.id, r.out)
}
if (fails.length) {
  console.log('  --- 渲染失败样例 ---')
  for (const f of fails) console.log('    id=%s %s\n      %s', f.id, f.msg, f.out)
}

// 单独验证几个典型写法
console.log()
console.log('=== 典型写法对照 ===')
for (const t of [
  'lim(2x)/(3x²+mx)=lim 2/(3x+m)=2/m=1',
  '设 lim(x→∞)f(x)=3, lim f(x)/g(x)=1',
  'lim(x→0⁻)f(x)=lim(x→0⁻)(x−1)=−1',
  'lim n·sin(2/n)=lim n·(2/n)=2',
]) {
  console.log('  原：', t)
  console.log('  新：', normalizePseudoLatex(t))
}
