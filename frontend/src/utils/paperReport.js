/**
 * 6.9.56 试卷反馈报告前端纯函数（无 Vue/DOM 依赖，供 node:test 直接测试）。
 */

import { formatPercent } from './stats.js'

export const REPORT_RESULT_LABELS = {
  correct: '正确',
  wrong: '错误',
  unanswered: '未作答',
}

export function resultLabel(result) {
  return REPORT_RESULT_LABELS[result] || '未作答'
}

export function resultTagType(result) {
  if (result === 'correct') return 'success'
  if (result === 'wrong') return 'danger'
  return 'info'
}

/** 需要补习知识点的一条文案：「知识点：答错 N 题（第 x、y 题）」。 */
export function formatTutoringPoint(group) {
  const name = (group && group.knowledge_point_name) || '未分类知识点'
  const wrongCount = (group && Number(group.wrong_count)) || 0
  const numbers = (group && Array.isArray(group.question_numbers) ? group.question_numbers : []).filter(
    (n) => n !== null && n !== undefined,
  )
  const suffix = numbers.length ? `（第 ${numbers.join('、')} 题）` : ''
  return `${name}：答错 ${wrongCount} 题${suffix}`
}

/** 剩余秒数 → 解锁倒计时文案。 */
export function formatRemainingSeconds(seconds) {
  if (seconds === null || seconds === undefined) return '未设置解锁时间'
  const value = Number(seconds)
  if (!Number.isFinite(value)) return '未设置解锁时间'
  if (value <= 0) return '已到解锁时间'
  const total = Math.ceil(value)
  const minutes = Math.floor(total / 60)
  const sec = total % 60
  if (minutes <= 0) return `约 ${sec} 秒后解锁`
  return `约 ${minutes} 分 ${String(sec).padStart(2, '0')} 秒后解锁`
}

/** 报告顶部一句话摘要（完成情况 + 对错/正确率）。 */
export function buildReportSummary(report) {
  if (!report || !report.completion) return ''
  const c = report.completion
  const parts = [`已答 ${c.answered}/${c.total} 题`]
  if (c.unanswered > 0) parts.push(`未答 ${c.unanswered} 题`)
  if (report.result) {
    parts.push(`答对 ${report.result.correct} 题`, `答错 ${report.result.wrong} 题`)
    if (report.result.accuracy !== null && report.result.accuracy !== undefined) {
      parts.push(`正确率 ${formatPercent(report.result.accuracy)}`)
    }
  } else {
    parts.push('答案尚未解锁')
  }
  return parts.join('，')
}

/** 把 /papers/<id>/report/ 响应归一化为页面可直接渲染的结构。 */
export function normalizePaperReport(data) {
  const source = data || {}
  const completion = source.completion || {}
  const result = source.result || null
  const completionRate =
    typeof completion.completion_rate === 'number' && !Number.isNaN(completion.completion_rate)
      ? completion.completion_rate
      : null
  const unansweredItems = Array.isArray(completion.unanswered_items)
    ? completion.unanswered_items
    : []
  const normalized = {
    paperId: source.paper_id ?? null,
    paperDate: source.paper_date || '',
    subjectName: source.subject_name || '',
    sourceLabel: source.source_label || '',
    isUnlocked: !!source.is_unlocked,
    remainingSeconds:
      typeof source.remaining_seconds === 'number' ? source.remaining_seconds : null,
    completion: {
      total: Number(completion.total) || 0,
      answered: Number(completion.answered) || 0,
      unanswered: Number(completion.unanswered) || 0,
      completionRate,
      completionRateText: formatPercent(completionRate),
      unansweredNumbers: unansweredItems
        .map((item) => item && item.number)
        .filter((n) => n !== null && n !== undefined),
      submitted: !!completion.submitted,
    },
    result: null,
    tutoring: [],
  }
  if (result) {
    const accuracy =
      typeof result.accuracy === 'number' && !Number.isNaN(result.accuracy)
        ? result.accuracy
        : null
    normalized.result = {
      correct: Number(result.correct) || 0,
      wrong: Number(result.wrong) || 0,
      answered: Number(result.answered) || 0,
      accuracy,
      accuracyText: formatPercent(accuracy),
      items: (Array.isArray(result.items) ? result.items : []).map((row) => ({
        ...row,
        order: Number(row.order) || 0,
        number: row.number !== undefined ? row.number : (Number(row.order) || 0) + 1,
        resultLabel: resultLabel(row.result),
        tagType: resultTagType(row.result),
        knowledgePointNames: (Array.isArray(row.knowledge_points) ? row.knowledge_points : [])
          .map((kp) => (kp && kp.name) || '')
          .filter(Boolean),
      })),
    }
  }
  normalized.tutoring = (Array.isArray(source.tutoring) ? source.tutoring : []).map((group) => ({
    ...group,
    knowledge_point_name: (group && group.knowledge_point_name) || '未分类知识点',
    wrong_count: Number(group && group.wrong_count) || 0,
    question_numbers: Array.isArray(group && group.question_numbers) ? group.question_numbers : [],
    text: formatTutoringPoint(group),
  }))
  normalized.summary = buildReportSummary(normalized)
  return normalized
}
