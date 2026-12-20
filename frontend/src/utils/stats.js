/**
 * 学习统计前端纯函数（6.9.53，无 Vue/DOM 依赖，供 node:test 直接测试）。
 */

import { formatBeijingTime } from './wrongBook.js'

function round2(value) {
  return Math.round(value * 100) / 100
}

/** 正确率数值 → 展示文本；无样本（null/undefined/非数字）展示「—」。 */
export function formatPercent(value) {
  if (value === null || value === undefined || value === '' || Number.isNaN(Number(value))) {
    return '—'
  }
  const num = Math.round(Number(value) * 10) / 10
  return `${num}%`
}

/** 正确率分级：<60 薄弱、<80 一般、其余 较稳；无样本为 none。 */
export function accuracyLevel(accuracy) {
  if (accuracy === null || accuracy === undefined || Number.isNaN(Number(accuracy))) {
    return 'none'
  }
  const num = Number(accuracy)
  if (num < 60) return 'weak'
  if (num < 80) return 'medium'
  return 'good'
}

export const ACCURACY_LEVEL_LABELS = {
  none: '暂无',
  weak: '薄弱',
  medium: '一般',
  good: '较稳',
}

export function accuracyLabel(accuracy) {
  return ACCURACY_LEVEL_LABELS[accuracyLevel(accuracy)] || '暂无'
}

/** 单日趋势点的提示文案（SVG <title> 与页面说明共用）。 */
export function trendPointHint(point) {
  const label = (point && point.label) || (point && point.date) || ''
  if (!point || !point.hasData) return `${label} 无作答`
  const accuracy = point.accuracy !== null && point.accuracy !== undefined ? point.accuracy : 0
  return `${label} 作答 ${point.answered} 题，答对 ${point.correct} 题，正确率 ${formatPercent(accuracy)}`
}

/** 把后端趋势数组归一化（补默认值、accuracy 非数字视为 null）。 */
export function normalizeTrend(trend) {
  return (trend || []).map((item) => ({
    date: (item && item.date) || '',
    label: (item && item.label) || (item && item.date ? String(item.date).slice(5) : ''),
    answered: (item && Number(item.answered)) || 0,
    correct: (item && Number(item.correct)) || 0,
    accuracy:
      item && typeof item.accuracy === 'number' && !Number.isNaN(item.accuracy)
        ? item.accuracy
        : null,
  }))
}

/**
 * 依据趋势数据计算 SVG 折线图几何（坐标即像素，容器宽度自适应时不缩放、不变形）。
 *
 * - x 轴按日期等距分布，无作答日 accuracy=null 不画点（折线跨过空档）；
 * - y 轴 0-100%，网格 0/25/50/75/100；
 * - 横轴标签最多 5 个（含首尾），避免手机端重叠。
 */
export function buildTrendChart(trend, options = {}) {
  const width = options.width || 640
  const height = options.height || 220
  const padX = options.padX !== undefined ? options.padX : 34
  const padTop = options.padTop !== undefined ? options.padTop : 14
  const padBottom = options.padBottom !== undefined ? options.padBottom : 26
  const items = normalizeTrend(trend)
  const n = items.length
  const innerW = Math.max(1, width - padX * 2)
  const baselineY = height - padBottom
  const innerH = Math.max(1, baselineY - padTop)
  const step = n > 1 ? innerW / (n - 1) : 0

  const points = items.map((item, index) => {
    const accuracy = item.accuracy
    const x = n > 1 ? padX + index * step : width / 2
    const y = accuracy === null ? null : padTop + innerH * (1 - accuracy / 100)
    return {
      index,
      x: round2(x),
      y: y === null ? null : round2(y),
      accuracy,
      answered: item.answered,
      correct: item.correct,
      date: item.date,
      label: item.label,
      hasData: accuracy !== null,
    }
  })

  const active = points.filter((point) => point.hasData)
  const polyline = active.map((point) => `${point.x},${point.y}`).join(' ')

  let areaPath = ''
  if (active.length > 1) {
    const first = active[0]
    const last = active[active.length - 1]
    areaPath =
      `M ${first.x} ${round2(baselineY)} ` +
      active.map((point) => `L ${point.x} ${point.y}`).join(' ') +
      ` L ${last.x} ${round2(baselineY)} Z`
  } else if (active.length === 1) {
    const only = active[0]
    areaPath =
      `M ${round2(only.x - 1)} ${round2(baselineY)} ` +
      `L ${only.x} ${only.y} ` +
      `L ${round2(only.x + 1)} ${round2(baselineY)} Z`
  }

  const gridLines = [0, 25, 50, 75, 100].map((value) => ({
    value,
    y: round2(padTop + innerH * (1 - value / 100)),
  }))

  const labelIndexes = []
  if (n <= 5) {
    for (let i = 0; i < n; i += 1) labelIndexes.push(i)
  } else {
    for (let i = 0; i < 5; i += 1) {
      labelIndexes.push(Math.round((i * (n - 1)) / 4))
    }
  }
  const uniqueIndexes = [...new Set(labelIndexes)]
  const xLabels = uniqueIndexes.map((index) => ({
    index,
    x: points[index].x,
    y: round2(baselineY + 17),
    label: points[index].label,
    anchor:
      n === 1 || index === 0
        ? 'start'
        : index === n - 1
          ? 'end'
          : 'middle',
  }))

  return {
    width,
    height,
    padX,
    padTop,
    padBottom,
    baselineY,
    points,
    active,
    polyline,
    areaPath,
    gridLines,
    xLabels,
    hasData: active.length > 0,
  }
}

/** 薄弱知识点行归一化：补默认文案、正确率文案、分级、最近答错时间。 */
export function normalizeWeakPoints(list) {
  return (list || []).map((item) => {
    const accuracy =
      typeof item.accuracy === 'number' && !Number.isNaN(item.accuracy)
        ? item.accuracy
        : null
    return {
      ...item,
      knowledge_point_id:
        item.knowledge_point_id === undefined ? null : item.knowledge_point_id,
      knowledge_point_name: item.knowledge_point_name || '未分类知识点',
      subject_name: item.subject_name || '未分类',
      accuracy,
      accuracyText: formatPercent(accuracy),
      level: accuracyLevel(accuracy),
      levelLabel: accuracyLabel(accuracy),
      last_wrong_label: formatBeijingTime(item.last_wrong_at),
    }
  })
}

/** 进度条宽度（0-100%，空值按 0 处理，避免 null 拼出非法宽度）。 */
export function barWidth(percent) {
  const num = Number(percent)
  if (!Number.isFinite(num) || num <= 0) return '0%'
  if (num >= 100) return '100%'
  return `${Math.round(num * 10) / 10}%`
}
