/**
 * 6.9.21 展示层文本处理单测（node:test，无新增依赖）。
 * 运行：cd frontend && node tests/textClean.test.mjs
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { cleanExplanation, formatTime, shortHash } from '../src/utils/textClean.js'

test('纯来源备注 → 清空', () => {
  assert.equal(cleanExplanation('答案见数学答案册 P175“刷要点”。'), '')
  assert.equal(cleanExplanation('答案见答案册 P155。'), '')
  assert.equal(cleanExplanation('P301答案册原图 (PDF p127)'), '')
})

test('来源前缀剥离，正文保留', () => {
  assert.equal(
    cleanExplanation('答案册P182刷提高单选7【解析】B：√x→0时 tan√x~√x'),
    '√x→0时 tan√x~√x',
  )
  assert.equal(cleanExplanation('答案文件解析：略。'), '略')
})

test('QC 备注整行剥离，正文不受影响', () => {
  const src = '答案不唯一，参考答案 (x+y)/5/x/y。\n\n【OCR/答案复核提示】【存疑】题干数学式排版不完整，建议核对原书'
  assert.equal(cleanExplanation(src), '答案不唯一，参考答案 (x+y)/5/x/y')
})

test('正文里的 (PDF pN) 被移除', () => {
  assert.equal(cleanExplanation('由定义可得 F(x)（PDF p127）'), '由定义可得 F(x)')
})

test('正常解析不被改动（只去首尾空白）', () => {
  assert.equal(cleanExplanation('  数组名即数组首地址。  '), '数组名即数组首地址。')
  assert.equal(cleanExplanation(''), '')
  assert.equal(cleanExplanation(null), '')
})

test('formatTime 输出 YYYY-MM-DD HH:mm', () => {
  assert.match(formatTime('2026-12-07T15:41:02.123456Z'), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/)
  assert.equal(formatTime(null), '（无）')
  assert.equal(formatTime('不是时间'), '不是时间')
})

test('shortHash 只留头尾', () => {
  assert.equal(shortHash('bb3ce15b8300ae76bba3'), 'bb3ce15b83…bba3')
  assert.equal(shortHash('short'), 'short')
  assert.equal(shortHash(''), '')
})
