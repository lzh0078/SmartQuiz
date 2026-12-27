import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildQuestionListParams,
  normalizeQuestionPage,
  nextPageAfterDelete,
} from '../src/utils/questionBank.js'

test('空筛选只带分页参数', () => {
  assert.deepEqual(buildQuestionListParams({}, 2, 20), { page: 2, page_size: 20 })
})

test('筛选参数映射：keyword -> search，空值不传', () => {
  const params = buildQuestionListParams(
    {
      keyword: '  积分计算 ',
      subject: 2,
      knowledgePoint: 8,
      questionType: 'single',
      difficulty: 0,
    },
    1,
    10,
  )
  assert.deepEqual(params, {
    page: 1,
    page_size: 10,
    search: '积分计算',
    subject: 2,
    knowledge_point: 8,
    question_type: 'single',
  })
  // difficulty 为 0 / null / '' 视为未选，不传
  assert.ok(!('difficulty' in buildQuestionListParams({ difficulty: 0 }, 1, 10)))
  assert.ok(!('difficulty' in buildQuestionListParams({ difficulty: null }, 1, 10)))
  assert.equal(buildQuestionListParams({ difficulty: 3 }, 1, 10).difficulty, 3)
})

test('非法页码/页大小回退默认（page=1，page_size=10）', () => {
  assert.deepEqual(buildQuestionListParams({}, 0, 0), { page: 1, page_size: 10 })
  assert.deepEqual(buildQuestionListParams({}, 'abc', null), { page: 1, page_size: 10 })
})

test('normalizeQuestionPage：分页结构与旧裸数组', () => {
  const page = normalizeQuestionPage({ count: 2695, results: [{ id: 1 }] })
  assert.deepEqual(page, { items: [{ id: 1 }], total: 2695 })

  const legacy = normalizeQuestionPage([{ id: 1 }, { id: 2 }])
  assert.equal(legacy.items.length, 2)
  assert.equal(legacy.total, 2)

  const bad = normalizeQuestionPage(null)
  assert.deepEqual(bad, { items: [], total: 0 })

  const noCount = normalizeQuestionPage({ results: [{ id: 3 }] })
  assert.equal(noCount.total, 1)
})

test('删除后页回退：仅当当前页删空且不在第一页', () => {
  assert.equal(nextPageAfterDelete(1, 0), 1)
  assert.equal(nextPageAfterDelete(3, 0), 2)
  assert.equal(nextPageAfterDelete(3, 2), 3)
})
