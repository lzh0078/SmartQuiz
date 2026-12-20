/**
 * 6.9.54 近似题提示的纯函数（导入校验结果 / 批次明细共用）。
 *
 * 后端只做提示、不拦截导入；这里把 near_duplicates 映射成表格行，
 * 字段缺失时给可读占位，不把对象直接渲染到界面。
 */

export const ANSWER_STATUS_LABELS = {
  same: '答案一致',
  near: '答案表述不同',
  diff: '答案差异较大',
}

export function answerStatusLabel(status) {
  return ANSWER_STATUS_LABELS[status] || '答案待核对'
}

export function answerStatusTone(status) {
  if (status === 'same') return 'success'
  if (status === 'diff') return 'danger'
  return 'warning'
}

function clip(text, length = 60) {
  const value = String(text ?? '').replace(/\s+/g, ' ').trim()
  return value.length > length ? `${value.slice(0, length - 1)}…` : value
}

function formatSimilarity(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num.toFixed(3) : '-'
}

function formatTarget(match) {
  const m = match && typeof match === 'object' ? match : {}
  const line = m.line_no ?? m.match_line
  if (m.origin === 'batch' && line !== null && line !== undefined && line !== '') {
    return `本批第 ${line} 行`
  }
  const id = m.question_id ?? m.questionId
  return id !== null && id !== undefined && id !== '' ? `#${id}` : '-'
}

function toRow(line, content, match) {
  const m = match && typeof match === 'object' ? match : {}
  return {
    line: line ?? '-',
    content: clip(content),
    target: formatTarget(m),
    matchContent: clip(m.match_content ?? m.content),
    similarity: Number(m.similarity) || 0,
    similarityText: formatSimilarity(m.similarity),
    identical: Boolean(m.content_identical ?? m.identical),
    answerLabel: answerStatusLabel(m.answer_status),
    answerTone: answerStatusTone(m.answer_status),
  }
}

/** 校验结果：preview.near_duplicates（每条对应 导入行 × 一条相似题）。 */
export function formatPreviewNearDuplicates(rows) {
  if (!Array.isArray(rows)) return []
  return rows.map((row) => {
    const item = row && typeof row === 'object' ? row : {}
    return toRow(item.line, item.content, item)
  })
}

/** 批次明细：report.items[].near_duplicates 展平成表格行。 */
export function formatBatchNearDuplicates(items) {
  if (!Array.isArray(items)) return []
  const rows = []
  for (const item of items) {
    if (!item || typeof item !== 'object') continue
    for (const match of item.near_duplicates || []) {
      rows.push(toRow(item.line_no, item.original_content ?? item.snippet, match))
    }
  }
  return rows
}
