import test from 'node:test'
import assert from 'node:assert/strict'
import {
  formatPercent,
  accuracyLevel,
  accuracyLabel,
  trendPointHint,
  normalizeTrend,
  buildTrendChart,
  normalizeWeakPoints,
  barWidth,
} from '../src/utils/stats.js'

test('formatPercent 空值与数值格式', () => {
  assert.equal(formatPercent(null), '—')
  assert.equal(formatPercent(undefined), '—')
  assert.equal(formatPercent(''), '—')
  assert.equal(formatPercent('abc'), '—')
  assert.equal(formatPercent(0), '0%')
  assert.equal(formatPercent(100), '100%')
  assert.equal(formatPercent(33.3333), '33.3%')
  assert.equal(formatPercent(66.666), '66.7%')
})

test('accuracyLevel 分级边界', () => {
  assert.equal(accuracyLevel(null), 'none')
  assert.equal(accuracyLevel(undefined), 'none')
  assert.equal(accuracyLevel(0), 'weak')
  assert.equal(accuracyLevel(59.9), 'weak')
  assert.equal(accuracyLevel(60), 'medium')
  assert.equal(accuracyLevel(79.9), 'medium')
  assert.equal(accuracyLevel(80), 'good')
  assert.equal(accuracyLevel(100), 'good')
  assert.equal(accuracyLabel(null), '暂无')
  assert.equal(accuracyLabel(30), '薄弱')
  assert.equal(accuracyLabel(70), '一般')
  assert.equal(accuracyLabel(90), '较稳')
})

test('trendPointHint 有数据与无作答', () => {
  assert.equal(
    trendPointHint({ label: '12-20', hasData: true, answered: 3, correct: 2, accuracy: 66.7 }),
    '12-20 作答 3 题，答对 2 题，正确率 66.7%',
  )
  assert.equal(trendPointHint({ label: '12-19', hasData: false, answered: 0 }), '12-19 无作答')
  assert.equal(trendPointHint(null), ' 无作答')
})

test('normalizeTrend 补默认值且不改原数组', () => {
  const input = [{ date: '2026-12-20', answered: 2 }, null]
  const out = normalizeTrend(input)
  assert.equal(out[0].label, '12-20')
  assert.equal(out[0].correct, 0)
  assert.equal(out[0].accuracy, null)
  assert.deepEqual(out[1], { date: '', label: '', answered: 0, correct: 0, accuracy: null })
  assert.equal('label' in input[0], false)
  assert.deepEqual(normalizeTrend(null), [])
})

test('buildTrendChart 空数据：无折线无面积但仍有网格', () => {
  const chart = buildTrendChart([])
  assert.equal(chart.hasData, false)
  assert.equal(chart.polyline, '')
  assert.equal(chart.areaPath, '')
  assert.equal(chart.points.length, 0)
  assert.equal(chart.gridLines.length, 5)
  assert.equal(chart.gridLines[0].value, 0)
  assert.equal(chart.gridLines[0].y, chart.baselineY)
  assert.equal(chart.gridLines[4].y, 14)
})

test('buildTrendChart 等距 x 轴、跳过无作答日、网格与坐标范围', () => {
  const trend = [
    { date: '2026-12-18', label: '12-18', answered: 0, correct: 0, accuracy: null },
    { date: '2026-12-19', label: '12-19', answered: 2, correct: 1, accuracy: 50 },
    { date: '2026-12-20', label: '12-20', answered: 4, correct: 4, accuracy: 100 },
  ]
  const chart = buildTrendChart(trend, { width: 640, height: 220, padX: 34, padTop: 14, padBottom: 26 })
  assert.equal(chart.hasData, true)
  assert.equal(chart.points.length, 3)
  assert.equal(chart.points[0].hasData, false)
  assert.equal(chart.points[0].y, null)
  // x：padX=34，innerW=572，step=286 → 34, 320, 606
  assert.equal(chart.points[0].x, 34)
  assert.equal(chart.points[1].x, 320)
  assert.equal(chart.points[2].x, 606)
  // y：baselineY=194，innerH=180；50% → 14+90=104；100% → 14
  assert.equal(chart.baselineY, 194)
  assert.equal(chart.points[1].y, 104)
  assert.equal(chart.points[2].y, 14)
  assert.equal(chart.active.length, 2)
  assert.equal(chart.polyline, '320,104 606,14')
  assert.equal(chart.areaPath, 'M 320 194 L 320 104 L 606 14 L 606 194 Z')
  assert.equal(chart.gridLines[2].value, 50)
  assert.equal(chart.gridLines[2].y, 104)
})

test('buildTrendChart 单点面积可见、单点居中', () => {
  const chart = buildTrendChart(
    [{ date: '2026-12-20', label: '12-20', answered: 1, correct: 1, accuracy: 100 }],
    { width: 400, height: 220 },
  )
  assert.equal(chart.points.length, 1)
  assert.equal(chart.points[0].x, 200)
  assert.equal(chart.active.length, 1)
  assert.equal(chart.polyline, '200,14')
  assert.ok(chart.areaPath.startsWith('M 199 194 L 200 14 L 201 194 Z'))
  assert.equal(chart.xLabels.length, 1)
  assert.equal(chart.xLabels[0].anchor, 'start')
})

test('buildTrendChart 横轴标签最多 5 个且含首尾，首尾对齐防溢出', () => {
  const trend = Array.from({ length: 14 }, (_, i) => ({
    date: `2026-12-${String(i + 1).padStart(2, '0')}`,
    label: `12-${String(i + 1).padStart(2, '0')}`,
    answered: 1,
    correct: 1,
    accuracy: 100,
  }))
  const chart = buildTrendChart(trend)
  assert.equal(chart.xLabels.length, 5)
  assert.deepEqual(
    chart.xLabels.map((item) => item.index),
    [0, 3, 7, 10, 13],
  )
  assert.equal(chart.xLabels[0].anchor, 'start')
  assert.equal(chart.xLabels[4].anchor, 'end')
  assert.equal(chart.xLabels[2].anchor, 'middle')
  assert.ok(chart.xLabels.every((item) => item.y === chart.baselineY + 17))
})

test('buildTrendChart 零正确率画在基线上', () => {
  const chart = buildTrendChart(
    [
      { date: '2026-12-19', label: '12-19', answered: 2, correct: 0, accuracy: 0 },
      { date: '2026-12-20', label: '12-20', answered: 2, correct: 1, accuracy: 50 },
    ],
  )
  assert.equal(chart.points[0].y, chart.baselineY)
  assert.equal(chart.active.length, 2)
})

test('normalizeWeakPoints 默认文案与时间格式化', () => {
  const input = [
    { knowledge_point_id: 5, knowledge_point_name: '', subject_name: '', accuracy: 33.3, last_wrong_at: '2026-12-18T12:42:11Z' },
    { knowledge_point_id: null, knowledge_point_name: '未分类知识点', subject_name: null, accuracy: null, last_wrong_at: null },
  ]
  const out = normalizeWeakPoints(input)
  assert.equal(out[0].knowledge_point_name, '未分类知识点')
  assert.equal(out[0].subject_name, '未分类')
  assert.equal(out[0].accuracyText, '33.3%')
  assert.equal(out[0].level, 'weak')
  assert.equal(out[0].levelLabel, '薄弱')
  assert.equal(out[0].last_wrong_label, '2026-12-18 20:42')
  assert.equal(out[1].knowledge_point_id, null)
  assert.equal(out[1].accuracy, null)
  assert.equal(out[1].level, 'none')
  assert.equal(out[1].last_wrong_label, '—')
  assert.equal(input[0].knowledge_point_name, '')
  assert.deepEqual(normalizeWeakPoints(null), [])
})

test('barWidth 防御空值与越界', () => {
  assert.equal(barWidth(null), '0%')
  assert.equal(barWidth(undefined), '0%')
  assert.equal(barWidth(-5), '0%')
  assert.equal(barWidth(0), '0%')
  assert.equal(barWidth(50), '50%')
  assert.equal(barWidth(33.33), '33.3%')
  assert.equal(barWidth(120), '100%')
})
