import test from 'node:test'
import assert from 'node:assert/strict'

import {
  answerStatusLabel,
  answerStatusTone,
  formatBatchNearDuplicates,
  formatPreviewNearDuplicates,
} from '../src/utils/nearDuplicate.js'

test('formatPreviewNearDuplicates: bank match maps to readable row', () => {
  const rows = formatPreviewNearDuplicates([
    {
      line: 3,
      content: '计算定积分 ∫_0^1 x^3 dx 的值是多少',
      question_id: 123,
      similarity: 0.9321,
      content_identical: false,
      answer_status: 'near',
      match_content: '计算定积分 ∫_0^1 x^2 dx 的值是多少',
      origin: 'bank',
      match_line: null,
    },
  ])
  assert.equal(rows.length, 1)
  assert.equal(rows[0].line, 3)
  assert.equal(rows[0].target, '#123')
  assert.equal(rows[0].similarityText, '0.932')
  assert.equal(rows[0].identical, false)
  assert.equal(rows[0].answerLabel, '答案表述不同')
  assert.equal(rows[0].answerTone, 'warning')
  assert.match(rows[0].matchContent, /x\^2/)
})

test('formatPreviewNearDuplicates: batch origin points to line and truncates long text', () => {
  const longText = '长'.repeat(80)
  const rows = formatPreviewNearDuplicates([
    {
      line: 5,
      content: longText,
      question_id: 'line:2',
      similarity: 1,
      content_identical: true,
      answer_status: 'same',
      match_content: longText,
      origin: 'batch',
      match_line: 2,
    },
  ])
  assert.equal(rows[0].target, '本批第 2 行')
  assert.equal(rows[0].identical, true)
  assert.equal(rows[0].answerTone, 'success')
  assert.equal(rows[0].content.length, 60)
  assert.ok(rows[0].content.endsWith('…'))
})

test('formatPreviewNearDuplicates: missing fields degrade safely', () => {
  const rows = formatPreviewNearDuplicates([
    null,
    { line: null, similarity: 'bad', answer_status: 'weird' },
  ])
  assert.equal(rows.length, 2)
  assert.equal(rows[0].line, '-')
  assert.equal(rows[0].target, '-')
  assert.equal(rows[0].similarityText, '-')
  assert.equal(rows[0].similarity, 0)
  assert.equal(rows[0].answerLabel, '答案待核对')
  assert.equal(rows[1].answerLabel, '答案待核对')
  assert.deepEqual(formatPreviewNearDuplicates(null), [])
  assert.deepEqual(formatPreviewNearDuplicates(undefined), [])
})

test('answer status helpers cover known and unknown values', () => {
  assert.equal(answerStatusLabel('same'), '答案一致')
  assert.equal(answerStatusLabel('diff'), '答案差异较大')
  assert.equal(answerStatusTone('same'), 'success')
  assert.equal(answerStatusTone('diff'), 'danger')
  assert.equal(answerStatusTone('near'), 'warning')
  assert.equal(answerStatusTone('other'), 'warning')
})

test('formatBatchNearDuplicates: flattens report items and skips failed rows', () => {
  const rows = formatBatchNearDuplicates([
    { line_no: 1, status: 'failed', snippet: '坏行' },
    {
      line_no: 2,
      status: 'success',
      original_content: '新题内容',
      near_duplicates: [
        {
          question_id: 77,
          similarity: 0.97,
          content_identical: false,
          answer_status: 'diff',
          content: '旧题内容',
          origin: 'bank',
        },
        {
          question_id: 'line:1',
          similarity: 0.95,
          content_identical: false,
          answer_status: 'same',
          content: '同批题内容',
          origin: 'batch',
          line_no: 1,
        },
      ],
    },
    null,
    { line_no: 3, status: 'success', original_content: '无近似题', near_duplicates: [] },
  ])
  assert.equal(rows.length, 2)
  assert.equal(rows[0].line, 2)
  assert.equal(rows[0].target, '#77')
  assert.equal(rows[0].matchContent, '旧题内容')
  assert.equal(rows[0].answerTone, 'danger')
  assert.equal(rows[1].target, '本批第 1 行')
  assert.equal(rows[1].answerTone, 'success')
  assert.deepEqual(formatBatchNearDuplicates(null), [])
})
