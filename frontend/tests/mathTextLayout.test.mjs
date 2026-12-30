/**
 * 6.9.58 题干/选项/解析保留换行与缩进（C 语言多行程序代码不被折叠成一行）。
 * 运行：cd frontend && node --test tests/mathTextLayout.test.mjs
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(resolve(here, rel), 'utf8')

const mathText = read('../src/components/MathText.vue')
const daily = read('../src/views/DailyPaperView.vue')
const practice = read('../src/views/PracticeRunView.vue')
const wrongBook = read('../src/views/WrongBookView.vue')
const reportDialog = read('../src/components/PaperReportDialog.vue')

function styleBlock(src, selector) {
  const m = src.match(new RegExp(selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\{([\\s\\S]*?)\\}'))
  return m ? m[1] : ''
}

test('MathText 文本容器保留换行与缩进（white-space: pre-wrap）', () => {
  const block = styleBlock(mathText, '.math-text')
  assert.match(block, /white-space:\s*pre-wrap/)
  // 纯文本分支（无数学标记）与分段文本插值都在 .math-text 内，自然继承 pre-wrap
  assert.match(mathText, /<!-- 无数学标记：原样输出，一个字符都不改 -->[\s\S]*?<template v-else>\{\{ plainText \}\}<\/template>/)
  assert.match(mathText, /<span v-else>\{\{ seg\.value \}\}<\/span>/)
})

test('KaTeX 渲染段（math-seg）重置空白处理，公式排版不受 pre-wrap 影响', () => {
  const block = styleBlock(mathText, '.math-seg')
  assert.match(block, /white-space:\s*normal/)
  assert.match(mathText, /v-if="seg\.type === 'html'" class="math-seg" v-html="seg\.value"/)
})

test('题目/选项/答案/解析全链路走 MathText（每日卷、练习页、错题本、反馈报告）', () => {
  assert.match(daily, /<div class="exam-q-stem"><MathText :text="item\.snapshot\.content" \/><\/div>/)
  assert.match(daily, /<div class="mobile-card-content"><MathText :text="row\.snapshot\.content" \/><\/div>/)
  assert.match(daily, /<div class="dialog-stem"><MathText :text="detailItem\.snapshot\.content" \/><\/div>/)
  assert.match(daily, /<MathText :text="opt\.content" inline \/>/)
  assert.match(daily, /<MathText :text="cleanExplanation\(/)
  assert.match(daily, /\|\| '（无）'" inline \/>/)
  assert.match(practice, /<div class="wrong-stem"><MathText :text="entry\.content" \/><\/div>/)
  assert.match(wrongBook, /<div class="item-stem"><MathText :text="item\.content" \/><\/div>/)
  assert.match(reportDialog, /<MathText v-if="row\.submitted" :text="formatAnswerText\(row\.user_answer\)" inline \/>/)
  assert.match(reportDialog, /<MathText :text="formatAnswerText\(row\.answer\)" inline \/>/)
})


test('MathText 混排切段保护 \\begin{...}...\\end{...} 环境块（6.9.65 题 2330）', () => {
  assert.match(mathText, /import \{[^}]*splitEnvBlocks[^}]*\} from '\.\.\/utils\/mathNormalize'/)
  assert.match(mathText, /const tokens = splitEnvBlocks\(source\)/)
  assert.match(mathText, /if \(piece\.type === 'env'\) \{[\s\S]*?renderMath\(piece\.value, false\)/)
  // 环境块前紧跟的非 CJK 片段并入同一公式
  assert.match(mathText, /prev\.type === 'text' && !CJK_RE\.test\(prev\.value\)/)
})
