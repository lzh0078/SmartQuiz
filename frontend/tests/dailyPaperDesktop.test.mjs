/**
 * 6.9.47 桌面端每日试卷：整卷平铺作答 + 只显示题干 + 整卷一次提交（源码级回归断言）。
 * 运行：cd frontend && node --test tests/dailyPaperDesktop.test.mjs
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const daily = readFileSync(resolve(here, '../src/views/DailyPaperView.vue'), 'utf8')
const mathText = readFileSync(resolve(here, '../src/components/MathText.vue'), 'utf8')

test('桌面端整卷平铺：存在 exam-sheet，不再渲染旧桌面表格/元信息', () => {
  assert.match(daily, /class="paper-sheet"/)
  assert.match(daily, /class="exam-sheet"/)
  assert.match(daily, /class="exam-q-stem"/)
  assert.doesNotMatch(daily, /paper-desktop-table/)
  assert.doesNotMatch(daily, /class="difficulty-tags"/)
  assert.doesNotMatch(daily, /class="paper-meta"/)
})

test('题干字号放大且移动端分支保留', () => {
  assert.match(daily, /\.exam-q-stem\s*\{[\s\S]*?font-size:\s*18px/)
  assert.match(daily, /\.exam-options \.option-row\s*\{[\s\S]*?font-size:\s*17px/)
  assert.match(daily, /v-if="!isNarrow"/)
  assert.match(daily, /class="mobile-paper-card"/)
})

test('整卷一次提交：提交按钮为「提交试卷」，提交后进入已提交状态', () => {
  assert.match(daily, />\s*提交试卷\s*<\/el-button>/)
  assert.match(daily, /paperSubmitted/)
  assert.match(daily, /提交试卷'/)
  // 不再有逐题提交按钮文案
  assert.doesNotMatch(daily, /提交本题作答/)
})

test('提交前收集整卷所有已作答题目并一次性调用提交接口', () => {
  assert.match(daily, /const res = await submitPaperAnswers\(currentPaper\.value\.id, payload\)/)
  assert.match(daily, /collectAnswers\(\)/)
  assert.match(daily, /ElMessageBox\.confirm/)
})

test('纯公式在 inline 场景按行内渲染（选项不与 radio 错位）', () => {
  assert.match(mathText, /renderMath\(source, !props\.inline\)/)
})

test('手机端题目也只显示题干：卡片与答题弹窗不含难度/题型/知识点', () => {
  // 手机端卡片：仅题号 + 题干，不再有难度标签 / 题型文字
  assert.doesNotMatch(daily, /class="mobile-card-type"/)
  assert.doesNotMatch(daily, /difficultyTagType/)
  assert.match(daily, /class="mobile-card-no">\{\{ row\.order \+ 1 \}\}\./)
  assert.match(daily, /class="mobile-card-content"><MathText :text="row\.snapshot\.content"/)
  // 手机端答题弹窗：题干块替代 el-descriptions 元信息
  assert.match(daily, /class="dialog-stem"/)
  assert.doesNotMatch(daily, /label="难度"/)
  assert.doesNotMatch(daily, /label="题型"/)
  assert.doesNotMatch(daily, /label="知识点"/)
  assert.match(daily, /\.dialog-stem\s*\{[\s\S]*?font-size:\s*16px/)
})
