/**
 * 6.9.56 题目一键复制工具单测。
 * 运行：cd frontend && node --test tests/questionCopy.test.mjs
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { formatQuestionText, copyTextToClipboard } from '../src/utils/questionCopy.js'

test('formatQuestionText 试卷 item：题号 + 题干 + 按 sort_order 排序的选项', () => {
  const item = {
    order: 2,
    snapshot: {
      content: '设 $f(x)=x^2$，则 $f(2)=$（ ）',
      options: [
        { label: 'B', content: '4', sort_order: 2 },
        { label: 'A', content: '2', sort_order: 1 },
      ],
    },
  }
  const text = formatQuestionText(item)
  assert.equal(text, '3. 设 $f(x)=x^2$，则 $f(2)=$（ ）\nA. 2\nB. 4')
})

test('formatQuestionText 错题/题库顶层结构：无题号不强行编号、支持显式题号', () => {
  const item = {
    content: '求极限 lim(x→0) sinx/x',
    options: [{ label: 'A', content: '0' }, { label: 'B', content: '1' }],
  }
  assert.equal(formatQuestionText(item), '求极限 lim(x→0) sinx/x\nA. 0\nB. 1')
  assert.equal(
    formatQuestionText(item, { number: 5 }),
    '5. 求极限 lim(x→0) sinx/x\nA. 0\nB. 1',
  )
  // number=0 不应被当成空值忽略
  assert.ok(formatQuestionText(item, { number: 0 }).startsWith('0. '))
})

test('formatQuestionText 空值/空选项防御', () => {
  assert.equal(formatQuestionText(null), '')
  assert.equal(formatQuestionText({}), '')
  assert.equal(formatQuestionText({ snapshot: { content: '  ' } }), '')
  assert.equal(
    formatQuestionText({ snapshot: { content: '题干', options: [{ label: 'A', content: '' }, null] } }),
    '题干\nA. ',
  )
})

test('copyTextToClipboard 空文本返回 false，无 DOM 环境不抛错', async () => {
  assert.equal(await copyTextToClipboard(''), false)
  assert.equal(await copyTextToClipboard(null), false)
  const result = await copyTextToClipboard('测试文本')
  assert.equal(typeof result, 'boolean')
  assert.equal(result, false)
})
