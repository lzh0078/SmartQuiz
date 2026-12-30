/**
 * 6.9.18 公式归一化纯函数单测（Node 内置 node:test，无新增依赖）。
 *
 * 运行：cd frontend && node --test tests/mathNormalize.test.mjs
 * 覆盖任务书 §2.3 的 7 个回归样例 + 合法 LaTeX 不被破坏 + 纯文本不回归 + 断词边界。
 */

import test from 'node:test'
import assert from 'node:assert/strict'
import katex from 'katex'
import {
  normalizePseudoLatex,
  hasMathMark,
  splitDollarMath,
  splitEnvBlocks,
  NORMALIZE_RULES,
} from '../src/utils/mathNormalize.js'

function render(src) {
  return katex.renderToString(normalizePseudoLatex(src), {
    throwOnError: true,
    strict: false,
    trust: false,
  })
}

// 根号渲染必须带被开方式：KaTeX 0.19 的根号节点带 class="mord sqrt"，且无 katex-error
function assertSqrtWithRadicand(src, radicandChars) {
  const html = render(src)
  assert.equal(html.includes('katex-error'), false, `${src} 不应渲染出错`)
  assert.match(html, /class="mord sqrt"/, `${src} 应产生真正的根号节点`)
  for (const ch of radicandChars) {
    assert.ok(
      html.replace(/<[^>]+>/g, '').includes(ch),
      `${src} 的根号内应含被开方式字符「${ch}」`,
    )
  }
}

// 1. √(1+x²) → 带被开方式的根号（不是孤立字形）
test('§2.3-1 √(1+x²) 渲染为带被开方式的根号', () => {
  assert.equal(normalizePseudoLatex('√(1+x²)'), '\\sqrt{1+x^{2}}')
  assertSqrtWithRadicand('√(1+x²)', ['1', '+', 'x', '2'])
})

// 2. 1/(3x−1) + ⁴√(x+5) → 分式 + 四次根
test('§2.3-2 四次根 ⁴√(x+5) 渲染带指数与被开方式', () => {
  assert.equal(
    normalizePseudoLatex('1/(3x−1) + ⁴√(x+5)'),
    '1/(3x−1) + \\sqrt[4]{x+5}',
  )
  assertSqrtWithRadicand('⁴√(x+5)', ['x', '+', '5'])
  const html = render('1/(3x−1) + ⁴√(x+5)')
  assert.ok(html.includes('4'), '四次根应显示根指数 4')
})

// 3. ∫_0^3 dx/√(2x+1) → 定积分，上下限 0、3
test('§2.3-3 定积分上下限与根号', () => {
  assert.equal(
    normalizePseudoLatex('∫_0^3 dx/√(2x+1)'),
    '\\int_{0}^{3} dx/\\sqrt{2x+1}',
  )
  const html = render('∫_0^3 dx/√(2x+1)')
  assert.equal(html.includes('katex-error'), false)
  assertSqrtWithRadicand('∫_0^3 dx/√(2x+1)', ['2', 'x', '+', '1'])
})

// 4. lim_(x→0,y→0) (√(1+xy)−1)/(xy) → 极限 + 分式 + 根号
test('§2.3-4 极限 + 分式 + 根号', () => {
  const out = normalizePseudoLatex('lim_(x→0,y→0) (√(1+xy)−1)/(xy)')
  assert.equal(out, '\\lim_{x\\to{}0,y\\to{}0} (\\sqrt{1+xy}−1)/(xy)')
  assert.equal(render('lim_(x→0,y→0) (√(1+xy)−1)/(xy)').includes('katex-error'), false)
  assertSqrtWithRadicand('√(1+xy)', ['1', '+', 'x', 'y'])
})

// 5. e^(x²)+C → e 的 x² 次方
test('§2.3-5 e^(x²)+C 指数带花括号', () => {
  assert.equal(normalizePseudoLatex('e^(x²)+C'), 'e^{x^{2}}+C')
  assert.equal(render('e^(x²)+C').includes('katex-error'), false)
})

// 6. x→0⁺ → 上标 +
test('§2.3-6 x→0⁺ 箭头与上标正号', () => {
  assert.equal(normalizePseudoLatex('x→0⁺'), 'x\\to{}0^{+}')
  assert.equal(render('x→0⁺').includes('katex-error'), false)
})

// 7. 已知函数 f(x)=√x 在定义域内单调递增 → 中文原样 + 根号正确
test('§2.3-7 中文原样 + 根号带上 x', () => {
  const src = '已知函数 f(x)=√x 在定义域内单调递增'
  const out = normalizePseudoLatex(src)
  assert.equal(out, '已知函数 f(x)=\\sqrt{x} 在定义域内单调递增')
  assert.ok(out.includes('已知函数'), '中文必须原样保留')
  assert.ok(out.includes('单调递增'), '中文必须原样保留')
  assertSqrtWithRadicand('f(x)=√x', ['x'])
})

// 8. 已是合法 LaTeX 不再被处理
test('合法 LaTeX \\sqrt{1+x} 原样保留', () => {
  assert.equal(normalizePseudoLatex('\\sqrt{1+x}'), '\\sqrt{1+x}')
  assert.equal(normalizePseudoLatex('\\sqrt[4]{x+5}'), '\\sqrt[4]{x+5}')
  assert.equal(normalizePseudoLatex('\\int_{0}^{3}'), '\\int_{0}^{3}')
})

// 9. 纯文本（无数学标记）不被标记为数学
test('无数学标记的纯文本 hasMathMark=false 且不改', () => {
  const plain = '2. for(表达式1;;表达式3)可理解为（ ）'
  assert.equal(hasMathMark(plain), false)
  assert.equal(normalizePseudoLatex(plain), plain)
})

// 10. 断词边界：± / ∞ / → 不与相邻字母拼成错误宏
test('裸命令断词后渲染合法', () => {
  assert.equal(normalizePseudoLatex('a±b'), 'a\\pm{}b')
  assert.equal(normalizePseudoLatex('x→∞'), 'x\\to{}\\infty{}')
  assert.equal(render('a±b').includes('katex-error'), false)
  assert.equal(render('x→∞').includes('katex-error'), false)
})

// 11. 规则表顺序：n 次根优先于单字符根，16 条规则齐全有序（含裸 lim、下标补全、填空空格线、max/min 正体）
test('规则表 16 条且顺序正确，n 次根先于单字符根（含裸 lim 与下标补全）', () => {
  assert.equal(NORMALIZE_RULES.length, 16)
  assert.deepEqual(
    NORMALIZE_RULES.map((r) => r.id),
    [1, 2, 3, 4, 5, 6, 61, 7, 8, 9, 10, 11, 12, 13, 15, 16],
  )
  assert.equal(normalizePseudoLatex('⁴√(x+5)'), '\\sqrt[4]{x+5}')
})

// 12. 非法输入不抛错、降级可用
test('归一化对 null/undefined/空串安全', () => {
  assert.equal(normalizePseudoLatex(null), '')
  assert.equal(normalizePseudoLatex(undefined), '')
  assert.equal(normalizePseudoLatex(''), '')
})

// ========== 6.9.19 裸 lim 回归（真实题库写法）==========
test('裸 lim（无括号无下划线）转成 \\lim{}', () => {
  const out = normalizePseudoLatex('lim f(x)/g(x)=1')
  assert.match(out, /\\lim\{\}/)
  assert.doesNotMatch(out, /(^|[^\\A-Za-z])lim(?![A-Za-z])/)
})

test('lim(参数) 不当下标：lim(2x)/(3x²+mx)', () => {
  const out = normalizePseudoLatex('lim(2x)/(3x²+mx)=1')
  assert.ok(out.startsWith('\\lim{}('), '应为 \\lim{} 后接原括号，实际：' + out)
  assert.doesNotMatch(out, /\\lim_\{2x\}/)
})

test('lim(趋近条件) 仍作下标：lim(x→∞)', () => {
  const out = normalizePseudoLatex('lim(x→∞)f(x)=3')
  assert.ok(out.startsWith('\\lim_{x'), '应以 \\lim_{x 开头：' + out)
  assert.ok(out.includes('\\to{}'), '应含 \\to{}：' + out)
  assert.ok(out.includes('\\infty{}'), '应含 \\infty{}：' + out)
})

test('多个 lim 同时处理', () => {
  const out = normalizePseudoLatex('lim(x→0⁻)f(x)=lim(x→0⁻)(x−1)')
  assert.equal((out.match(/\\lim_\{/g) || []).length, 2)
})

test('limit 不被误当成 lim', () => {
  assert.equal(normalizePseudoLatex('limit=1'), 'limit=1')
  assert.equal(hasMathMark('limit=1'), false)
  assert.equal(hasMathMark('lim f(x)=1'), true)
})
// ========== 6.9.21 下标补全 + 函数式识别 ==========
test('F(x2)-F(x1) 补成下标，与答案的 F(x_2) 写法统一', () => {
  assert.equal(normalizePseudoLatex('F(x2)-F(x1)'), 'F(x_{2})-F(x_{1})')
})

test('f(2x) 这类参数不是下标，不能被误改', () => {
  assert.equal(normalizePseudoLatex('f(2x)=3'), 'f(2x)=3')
})

test('F(x)=... 这类无下划线无命令的写法也要判定为数学', () => {
  assert.equal(hasMathMark('F(x)=...'), true)
  assert.equal(hasMathMark('F(x_2)-F(x_1)'), true)
  assert.equal(hasMathMark('这是普通中文说明'), false)
})
// ========== 6.9.55 反馈修复：$ 定界符 + max/min 正体 ==========
test('规则 16：max/min 在括号前转正体，已带反斜杠或单词内不误改', () => {
  assert.equal(normalizePseudoLatex('∫_0^2 max(2−x,x)dx'), '\\int_{0}^{2} \\max(2−x,x)dx')
  assert.equal(normalizePseudoLatex('min(a,b)'), '\\min(a,b)')
  assert.equal(normalizePseudoLatex('\\max(a,b)'), '\\max(a,b)')
  assert.equal(normalizePseudoLatex('maximum(3)'), 'maximum(3)')
  const html = render('∫_0^2 max(2−x,x)dx = ________')
  assert.equal(html.includes('katex-error'), false)
})

test('hasMathMark 识别成对 $...$ 但不把 C 代码里的 $ 串当公式', () => {
  assert.equal(hasMathMark('$X$'), true)
  assert.equal(hasMathMark('$P(X=10)=0.5$'), true)
  assert.equal(hasMathMark('分布列为 $P(X=9)=0.2$'), true)
  assert.equal(hasMathMark('单个 $ 符号'), false)
  assert.equal(hasMathMark('char *s="$$$$a$bcde$$$$"'), false)
  assert.equal(hasMathMark('$$$$$a$bcde'), false)
})

test('splitDollarMath：单个/多个行内公式与中文混排', () => {
  const t1 = splitDollarMath('某射手 $X$ 的期望 $E(X)=9$')
  assert.deepEqual(t1.map((t) => t.type), ['text', 'math', 'text', 'math'])
  assert.equal(t1[1].value, 'X')
  assert.equal(t1[3].value, 'E(X)=9')
  const t2 = splitDollarMath('$x$, $y$')
  assert.equal(t2.filter((t) => t.type === 'math').length, 2)
})

test('splitDollarMath：未闭合/跨行/成串 $ 保持原文', () => {
  const c1 = '只有 $X 没闭合'
  assert.deepEqual(splitDollarMath(c1), [{ type: 'text', value: c1 }])
  const c2 = '第一行 $x\n第二行 y$'
  assert.deepEqual(splitDollarMath(c2), [{ type: 'text', value: c2 }])
  const c3 = 'char *s="$$$$a$bcde$$$$",s1[20];'
  assert.deepEqual(splitDollarMath(c3), [{ type: 'text', value: c3 }])
  const c4 = "while((c=getchar())!='$')"
  assert.deepEqual(splitDollarMath(c4), [{ type: 'text', value: c4 }])
})

test('真实反馈题 2635/2691 的 $...$ 片段经归一化后全部可渲染', () => {
  const q2635 = '某射手射击环数为随机变量 $X$，分布列为 $P(X=10)=0.5$，$P(X=9)=0.2$，$P(X=8)=0.1$，$P(X=7)=0.2$，则其命中环数的数学期望 $E(X)$=______。'
  const tokens = splitDollarMath(q2635)
  const maths = tokens.filter((t) => t.type === 'math')
  assert.equal(maths.length, 6)
  for (const token of maths) assert.equal(render(token.value).includes('katex-error'), false)
  const q2691 = '设非齐次线性方程组 $\\begin{cases}-x_1-4x_2+x_3=1\\\\kx_2-3x_3=3\\\\x_1+3x_2+(k+1)x_3=0\\end{cases}$，$k$ 取何值时'
  const m2 = splitDollarMath(q2691).filter((t) => t.type === 'math')
  assert.equal(m2.length, 2)
  for (const token of m2) {
    const html = render(token.value)
    assert.equal(html.includes('katex-error'), false)
    assert.match(html, /class="katex"/)
  }
})


test('splitEnvBlocks：环境块整体切出，块内中文不拆段（6.9.65 题 2330/2326）', () => {
  const q2330 = '设随机变量 X 的概率密度为 f(x)=\\begin{cases}\\frac{1}{2\\sqrt{x}},&1<x<4\\\\0,&其他\\end{cases}，求：(1) P(X>2)；(2) X 的数学期望 E(X)。'
  const t1 = splitEnvBlocks(q2330)
  assert.deepEqual(t1.map((t) => t.type), ['text', 'env', 'text'])
  assert.ok(t1[1].value.startsWith('\\begin{cases}'))
  assert.ok(t1[1].value.includes('其他'))
  assert.ok(t1[1].value.endsWith('\\end{cases}'))
  assert.ok(t1[0].value.endsWith('f(x)='))
  assert.ok(t1[2].value.startsWith('，求'))
  const html1 = render(t1[1].value)
  assert.equal(html1.includes('katex-error'), false)
  assert.match(html1, /class="katex"/)

  const q2326 = '已知随机变量 X 的概率密度函数为 f(x)=\\begin{cases}kx^2,&0\\leq x<1\\\\2-x,&1\\leq x<2\\\\0,&其他\\end{cases}。(1) 求常数 k；'
  const t2 = splitEnvBlocks(q2326)
  assert.deepEqual(t2.map((t) => t.type), ['text', 'env', 'text'])
  const html2 = render(t2[1].value)
  assert.equal(html2.includes('katex-error'), false)
})

test('splitEnvBlocks：未闭合环境保持文本 / 多环境块分别切出', () => {
  const open = 'f(x)=\\begin{cases}a,&x>0'
  assert.deepEqual(splitEnvBlocks(open), [{ type: 'text', value: open }])
  const two = '\\begin{cases}1,&a\\\\0,&b\\end{cases} 与 \\begin{matrix}1&2\\end{matrix}'
  const t = splitEnvBlocks(two)
  assert.deepEqual(t.map((x) => x.type), ['env', 'text', 'env'])
  assert.equal(t[2].value, '\\begin{matrix}1&2\\end{matrix}')
})
