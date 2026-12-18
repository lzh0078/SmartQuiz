import test from 'node:test'
import assert from 'node:assert/strict'
import {
  normalizeGroups,
  formatBeijingTime,
  firstActiveKnowledgePointId,
  buildRetestPayload,
  retestPaperRoute,
  isRetestRoute,
} from '../src/utils/wrongBook.js'

test('normalizeGroups 补默认文案且不改原数组', () => {
  const input = [
    { knowledge_point_id: 3, knowledge_point_name: '', subject_name: '', unmastered: 1, last_wrong_at: null },
  ]
  const out = normalizeGroups(input)
  assert.equal(out[0].knowledge_point_name, '未分类知识点')
  assert.equal(out[0].subject_name, '未分类')
  assert.equal(out[0].last_wrong_at_label, '—')
  assert.equal(input[0].knowledge_point_name, '') // 原数组未改
})

test('normalizeGroups 保留已有字段并把时间格式化为北京时间', () => {
  const out = normalizeGroups([{ knowledge_point_id: 1, knowledge_point_name: '导数', subject_name: '数学', last_wrong_at: '2026-12-18T12:42:11.252418Z' }])
  assert.equal(out[0].knowledge_point_name, '导数')
  assert.equal(out[0].last_wrong_at_label, '2026-12-18 20:42')
})

test('formatBeijingTime 固定 Asia/Shanghai，不受设备时区影响', () => {
  assert.equal(formatBeijingTime('2026-12-18T12:42:11Z'), '2026-12-18 20:42')
  assert.equal(formatBeijingTime('2026-12-18T16:00:00Z'), '2026-12-19 00:00')
  assert.equal(formatBeijingTime(null), '—')
  assert.equal(formatBeijingTime('不是时间'), '不是时间')
})

test('firstActiveKnowledgePointId 取第一个有未掌握题的知识点', () => {
  const groups = [
    { knowledge_point_id: 1, unmastered: 0 },
    { knowledge_point_id: 5, unmastered: 3 },
    { knowledge_point_id: 7, unmastered: 1 },
  ]
  assert.equal(firstActiveKnowledgePointId(groups), 5)
})

test('firstActiveKnowledgePointId 未分类组 id=null 可被选取', () => {
  assert.equal(firstActiveKnowledgePointId([{ knowledge_point_id: null, unmastered: 2 }]), null)
})

test('firstActiveKnowledgePointId 无未掌握题返回 null', () => {
  assert.equal(firstActiveKnowledgePointId([{ knowledge_point_id: 1, unmastered: 0 }]), null)
  assert.equal(firstActiveKnowledgePointId([]), null)
})

test('buildRetestPayload 正常构造', () => {
  assert.deepEqual(buildRetestPayload(5, 10), { knowledge_point_id: 5, limit: 10 })
})

test('buildRetestPayload 知识点为空则省略', () => {
  assert.deepEqual(buildRetestPayload(null, 8), { limit: 8 })
})

test('buildRetestPayload 非法 limit 回退 10', () => {
  assert.equal(buildRetestPayload(1, 999).limit, 10)
  assert.equal(buildRetestPayload(1, 0).limit, 10)
  assert.equal(buildRetestPayload(1, 'abc').limit, 10)
})

test('retestPaperRoute 生成按 ID 加载的路由', () => {
  const loc = retestPaperRoute({ id: 42 }, 5)
  assert.equal(loc.path, '/daily-paper')
  assert.equal(loc.query.paper, '42')
  assert.equal(loc.query.from, 'retest')
  assert.equal(loc.query.kp, '5')
})

test('retestPaperRoute 无知识点时不带 kp', () => {
  const loc = retestPaperRoute({ id: 7 }, null)
  assert.equal(loc.query.kp, undefined)
})

test('isRetestRoute 识别重练态', () => {
  assert.equal(isRetestRoute({ from: 'retest', paper: '42' }), true)
  assert.equal(isRetestRoute({ from: 'daily', paper: '42' }), false)
  assert.equal(isRetestRoute({ from: 'retest' }), false)
})
