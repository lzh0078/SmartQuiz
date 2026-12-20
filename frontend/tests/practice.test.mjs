import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildAnswerPayload,
  formatAnswerText,
  restoreSelection,
  buildCandidateQuery,
  buildFilterPracticePayload,
  buildManualPracticePayload,
  normalizeLimit,
  practiceRecordStatus,
} from '../src/utils/practice.js'

test('buildAnswerPayload 单选/多选/自评与未作答', () => {
  assert.deepEqual(buildAnswerPayload('single', { selected: 'A' }), { A: true })
  assert.equal(buildAnswerPayload('single', { selected: '' }), null)
  assert.deepEqual(buildAnswerPayload('judgment', { selected: 'B' }), { B: true })
  assert.deepEqual(buildAnswerPayload('multiple', { selected: ['C', 'A'] }), { C: true, A: true })
  assert.equal(buildAnswerPayload('multiple', { selected: [] }), null)
  assert.deepEqual(buildAnswerPayload('fill', { selfCorrect: true }), { self_correct: true })
  assert.deepEqual(buildAnswerPayload('short_answer', { selfCorrect: false }), { self_correct: false })
  assert.equal(buildAnswerPayload('fill', { selfCorrect: null }), null)
})

test('formatAnswerText 选项/文本/自评', () => {
  assert.equal(formatAnswerText({ C: true, A: true }), 'A、C')
  assert.equal(formatAnswerText({ B: true }), 'B')
  assert.equal(formatAnswerText({ text: 'x²+C' }), 'x²+C')
  assert.equal(formatAnswerText({ self_correct: false }), '自评：错误')
  assert.equal(formatAnswerText({ self_correct: true }), '自评：正确')
  assert.equal(formatAnswerText(null), '（无）')
  assert.equal(formatAnswerText({}), '{}')
})

test('restoreSelection 还原各题型状态', () => {
  assert.deepEqual(restoreSelection('single', { B: true }), { selected: 'B', selfCorrect: null })
  assert.deepEqual(restoreSelection('multiple', { C: true, A: true }), { selected: ['A', 'C'], selfCorrect: null })
  assert.deepEqual(restoreSelection('fill', { self_correct: true }), { selected: '', selfCorrect: true })
  assert.deepEqual(restoreSelection('multiple', null), { selected: [], selfCorrect: null })
  assert.deepEqual(restoreSelection('single', null), { selected: '', selfCorrect: null })
})

test('buildCandidateQuery 只带有效筛选并保留分页', () => {
  assert.deepEqual(buildCandidateQuery({}, 1, 10), { page: 1, page_size: 10 })
  assert.deepEqual(
    buildCandidateQuery(
      { subject: 2, knowledgePoint: 5, questionType: 'single', difficulty: 3, search: ' 积分 ' },
      2,
      20,
    ),
    { page: 2, page_size: 20, subject: 2, knowledge_point: 5, question_type: 'single', difficulty: 3, search: '积分' },
  )
})

test('buildFilterPracticePayload 使用数组字段名', () => {
  assert.deepEqual(buildFilterPracticePayload({ subject: 2, knowledgePoint: 5, questionType: 'fill', difficulty: 1, search: ' x ' }, 15), {
    limit: 15,
    subject: 2,
    knowledge_point_ids: [5],
    question_types: ['fill'],
    difficulty: 1,
    search: 'x',
  })
  assert.deepEqual(buildFilterPracticePayload({}, 10), { limit: 10 })
})

test('buildManualPracticePayload 去重保序并过滤非法值', () => {
  assert.deepEqual(buildManualPracticePayload([3, '5', 3, 'x', -1, 0, 7.5, 8]), { question_ids: [3, 5, 8] })
  assert.deepEqual(buildManualPracticePayload([]), { question_ids: [] })
})

test('normalizeLimit 范围校验', () => {
  assert.equal(normalizeLimit('10'), 10)
  assert.equal(normalizeLimit(0), null)
  assert.equal(normalizeLimit(51), null)
  assert.equal(normalizeLimit('abc'), null)
})

test('practiceRecordStatus 状态文案', () => {
  assert.equal(practiceRecordStatus({ question_count: 10, answered_count: 0 }).text, '未开始')
  assert.equal(practiceRecordStatus({ question_count: 10, answered_count: 4 }).text, '进行中 4/10')
  assert.equal(practiceRecordStatus({ question_count: 10, answered_count: 10 }).text, '已完成')
  assert.equal(practiceRecordStatus({}).text, '空卷')
})
