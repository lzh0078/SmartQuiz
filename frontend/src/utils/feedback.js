/**
 * 6.9.42 / 6.9.43 前端纯逻辑：反馈工作流展示、规则草稿校验与差异摘要。
 * 不依赖 Vue/DOM，便于用 node --test 直接做单元测试。
 */

export const WORKFLOW_OPTIONS = [
  { value: 'pending', label: '待处理', tagType: 'warning' },
  { value: 'processing', label: '处理中', tagType: 'primary' },
  { value: 'resolved', label: '已解决', tagType: 'success' },
  { value: 'rejected', label: '已驳回', tagType: 'info' },
]

export const REASON_OPTIONS = [
  { value: 'stem', label: '题目内容错误（题干）' },
  { value: 'option', label: '选项内容错误' },
  { value: 'answer', label: '题目答案错误' },
  { value: 'explanation', label: '解析错误' },
  { value: 'image', label: '题目图片或公式错误' },
  { value: 'other', label: '题目其他问题' },
  { value: 'suggestion', label: '其他建议' },
]

export const QUESTION_TYPE_META = [
  { key: 'single', label: '单选题' },
  { key: 'multiple', label: '多选题' },
  { key: 'judgment', label: '判断题' },
  { key: 'fill', label: '填空题' },
  { key: 'short_answer', label: '简答题' },
]

export const DIFFICULTY_META = [
  { key: '1', label: '简单' },
  { key: '2', label: '中等' },
  { key: '3', label: '困难' },
]

export const MAX_TOTAL_QUESTIONS = 500
export const MAX_TEXT_LENGTH = 1000

const WORKFLOW_ALIASES = {
  pending: 'pending',
  new: 'pending',
  processing: 'processing',
  resolved: 'resolved',
  fixed: 'resolved',
  rejected: 'rejected',
  ignored: 'rejected',
}

export function normalizeWorkflow(status) {
  if (!status) return 'pending'
  return WORKFLOW_ALIASES[String(status).toLowerCase()] || String(status)
}

export function statusMeta(status) {
  const workflow = normalizeWorkflow(status)
  return (
    WORKFLOW_OPTIONS.find((item) => item.value === workflow) || {
      value: workflow,
      label: status || '未知状态',
      tagType: 'info',
    }
  )
}

export function reasonLabel(value) {
  const found = REASON_OPTIONS.find((item) => item.value === value)
  return found ? found.label : value || '—'
}

export function questionTypeLabel(value) {
  const found = QUESTION_TYPE_META.find((item) => item.key === value)
  return found ? found.label : value || '—'
}

export function difficultyLabel(value) {
  const found = DIFFICULTY_META.find((item) => item.key === String(value))
  return found ? found.label : value === null || value === undefined ? '—' : `${value}`
}

export function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const p = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())} ${p(date.getHours())}:${p(date.getMinutes())}`
}

export function reportFormFromDetail(detail) {
  return {
    status: normalizeWorkflow(detail?.workflow_status || detail?.status),
    admin_reply: detail?.admin_reply || '',
    internal_note: detail?.internal_note || '',
  }
}

export function buildReportPatchPayload(form) {
  return {
    status: normalizeWorkflow(form?.status),
    admin_reply: String(form?.admin_reply || '').trim(),
    internal_note: String(form?.internal_note || '').trim(),
  }
}

export function validateReportForm(form) {
  const errors = []
  if (!WORKFLOW_OPTIONS.some((item) => item.value === normalizeWorkflow(form?.status))) {
    errors.push('请选择处理状态')
  }
  if (String(form?.admin_reply || '').trim().length > MAX_TEXT_LENGTH) {
    errors.push(`公开处理意见不能超过 ${MAX_TEXT_LENGTH} 个字符`)
  }
  if (String(form?.internal_note || '').trim().length > MAX_TEXT_LENGTH) {
    errors.push(`内部备注不能超过 ${MAX_TEXT_LENGTH} 个字符`)
  }
  return errors
}

/** 与后端规则校验保持同一口径，用于表单实时提示（最终以后端为准）。 */
export function toNonNegativeInt(value) {
  if (value === '' || value === null || value === undefined) return 0
  if (typeof value === 'string') {
    const text = value.trim()
    if (!/^\d+$/.test(text)) return NaN
    return Number(text)
  }
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 0) return NaN
  return value
}

export function createEmptyRuleDraft(subjectId = '') {
  return {
    subject: subjectId === null || subjectId === undefined ? '' : String(subjectId),
    name: '默认出卷规则',
    total_questions: 20,
    type_counts: { single: 0, multiple: 0, judgment: 0, fill: 0, short_answer: 0 },
    difficulty_counts: { '1': 0, '2': 0, '3': 0 },
    is_enabled: true,
    effective_from: '',
    effective_until: '',
    note: '',
    change_note: '',
    version: null,
  }
}

export function ruleDraftFromRule(rule) {
  const draft = createEmptyRuleDraft(rule?.subject_id ?? '')
  if (!rule) return draft
  draft.name = rule.name || '默认出卷规则'
  draft.total_questions = Number(rule.total_questions ?? 0)
  for (const item of QUESTION_TYPE_META) {
    draft.type_counts[item.key] = Number(rule.type_counts?.[item.key] ?? 0)
  }
  for (const item of DIFFICULTY_META) {
    draft.difficulty_counts[item.key] = Number(rule.difficulty_counts?.[item.key] ?? 0)
  }
  draft.is_enabled = rule.is_enabled !== false
  draft.effective_from = rule.effective_from || ''
  draft.effective_until = rule.effective_until || ''
  draft.note = rule.note || ''
  draft.change_note = ''
  draft.version = rule.version ?? null
  return draft
}

export function countTotals(draft) {
  let typeTotal = 0
  let typeInvalid = false
  for (const item of QUESTION_TYPE_META) {
    const value = toNonNegativeInt(draft?.type_counts?.[item.key])
    if (Number.isNaN(value)) {
      typeInvalid = true
    } else {
      typeTotal += value
    }
  }
  let difficultyTotal = 0
  let difficultyInvalid = false
  for (const item of DIFFICULTY_META) {
    const value = toNonNegativeInt(draft?.difficulty_counts?.[item.key])
    if (Number.isNaN(value)) {
      difficultyInvalid = true
    } else {
      difficultyTotal += value
    }
  }
  return {
    typeTotal,
    typeInvalid,
    difficultyTotal,
    difficultyInvalid,
    total: toNonNegativeInt(draft?.total_questions),
  }
}

export function validateRuleDraft(draft) {
  const errors = {}
  const name = String(draft?.name || '').trim()
  if (!name) {
    errors.name = '请输入规则名称'
  } else if (name.length > 100) {
    errors.name = '规则名称不能超过 100 个字符'
  }

  const total = toNonNegativeInt(draft?.total_questions)
  if (Number.isNaN(total) || total < 1) {
    errors.total_questions = '每日总题数必须为正整数'
  } else if (total > MAX_TOTAL_QUESTIONS) {
    errors.total_questions = `每日总题数不能超过 ${MAX_TOTAL_QUESTIONS} 题`
  }

  if (!String(draft?.subject ?? '').toString().trim()) {
    errors.subject = '请选择学科'
  }

  const totals = countTotals(draft)
  if (totals.typeInvalid) {
    errors.type_counts = '题型数量必须为非负整数'
  } else if (!errors.total_questions && totals.typeTotal !== total) {
    errors.type_counts = `题型数量合计 ${totals.typeTotal} 与每日总题数 ${total} 不一致`
  }
  if (totals.difficultyInvalid) {
    errors.difficulty_counts = '难度数量必须为非负整数'
  } else if (!errors.total_questions && totals.difficultyTotal !== total) {
    errors.difficulty_counts = `难度数量合计 ${totals.difficultyTotal} 与每日总题数 ${total} 不一致`
  }

  if (draft?.effective_from && draft?.effective_until) {
    const from = new Date(draft.effective_from)
    const until = new Date(draft.effective_until)
    if (!Number.isNaN(from.getTime()) && !Number.isNaN(until.getTime()) && until <= from) {
      errors.effective_until = '失效时间必须晚于生效时间'
    }
  }

  if (String(draft?.note || '').trim().length > 500) {
    errors.note = '规则备注不能超过 500 个字符'
  }
  if (String(draft?.change_note || '').trim().length > 500) {
    errors.change_note = '修改说明不能超过 500 个字符'
  }
  return errors
}

export function buildRulePayload(draft, { includeVersion = true } = {}) {
  const payload = {
    subject: Number(draft.subject),
    name: String(draft.name || '').trim(),
    total_questions: toNonNegativeInt(draft.total_questions),
    type_counts: {},
    difficulty_counts: {},
    is_enabled: Boolean(draft.is_enabled),
    effective_from: draft.effective_from || null,
    effective_until: draft.effective_until || null,
    note: String(draft.note || '').trim(),
    change_note: String(draft.change_note || '').trim(),
  }
  for (const item of QUESTION_TYPE_META) {
    payload.type_counts[item.key] = toNonNegativeInt(draft.type_counts?.[item.key])
  }
  for (const item of DIFFICULTY_META) {
    payload.difficulty_counts[item.key] = toNonNegativeInt(draft.difficulty_counts?.[item.key])
  }
  if (includeVersion && draft.version !== null && draft.version !== undefined) {
    payload.version = Number(draft.version)
  }
  return payload
}

/** 从 axios 错误响应里提取 { field: message }，供表单逐字段展示。 */
export function extractFieldErrors(error) {
  const data = error?.response?.data
  if (!data || typeof data !== 'object') return {}
  const result = {}
  for (const [key, value] of Object.entries(data)) {
    if (key === 'code' || key === 'detail' || key === 'errors') continue
    if (Array.isArray(value)) {
      result[key] = value.join('；')
    } else if (typeof value === 'string') {
      result[key] = value
    }
  }
  return result
}

export function extractErrorDetail(error, fallback = '操作失败') {
  const data = error?.response?.data
  if (!data) {
    return error?.request ? `${fallback}：连接失败，请检查网络` : `${fallback}：${error?.message || '未知错误'}`
  }
  if (typeof data === 'string') return `${fallback}：${data}`
  if (data.detail) return `${fallback}：${data.detail}`
  const fields = extractFieldErrors(error)
  const first = Object.values(fields)[0]
  if (first) return `${fallback}：${first}`
  if (data.code) return `${fallback}：${data.code}`
  return `${fallback}：HTTP ${error?.response?.status || '未知'}`
}

export function previewTypeRows(preview) {
  return QUESTION_TYPE_META.map((meta) => {
    const item = preview?.by_type?.[meta.key] || {}
    return {
      key: meta.key,
      label: item.label || meta.label,
      target: Number(item.target ?? 0),
      available: Number(item.available ?? 0),
      used_excluded: Number(item.used_excluded ?? 0),
      selected: Number(item.selected ?? 0),
      missing: Number(item.missing ?? 0),
    }
  })
}

export function previewDifficultyRows(preview) {
  return DIFFICULTY_META.map((meta) => {
    const item = preview?.by_difficulty?.[meta.key] || {}
    return {
      key: meta.key,
      label: item.label || meta.label,
      target: Number(item.target ?? 0),
      available: Number(item.available ?? 0),
      used_excluded: Number(item.used_excluded ?? 0),
      selected: Number(item.selected ?? 0),
      missing: Number(item.missing ?? 0),
    }
  })
}

function sameValue(a, b) {
  const left = a === null || a === undefined ? '' : String(a)
  const right = b === null || b === undefined ? '' : String(b)
  return left === right
}

/** 规则修改前后快照 → 中文差异条目（历史回溯用）。 */
export function summarizeRuleChange(before, after) {
  const prev = before && typeof before === 'object' ? before : {}
  const next = after && typeof after === 'object' ? after : {}
  const changes = []
  if (!sameValue(prev.name, next.name)) {
    changes.push(`规则名称：${prev.name || '—'} → ${next.name || '—'}`)
  }
  if (!sameValue(prev.total_questions, next.total_questions)) {
    changes.push(`每日总题数：${prev.total_questions ?? '—'} → ${next.total_questions ?? '—'}`)
  }
  for (const item of QUESTION_TYPE_META) {
    const a = Number(prev.type_counts?.[item.key] ?? 0)
    const b = Number(next.type_counts?.[item.key] ?? 0)
    if (a !== b) changes.push(`${item.label}：${a} → ${b}`)
  }
  for (const item of DIFFICULTY_META) {
    const a = Number(prev.difficulty_counts?.[item.key] ?? 0)
    const b = Number(next.difficulty_counts?.[item.key] ?? 0)
    if (a !== b) changes.push(`${item.label}难度：${a} → ${b}`)
  }
  if (Boolean(prev.is_enabled) !== Boolean(next.is_enabled)) {
    changes.push(`启用状态：${prev.is_enabled ? '启用' : '停用'} → ${next.is_enabled ? '启用' : '停用'}`)
  }
  if (!sameValue(prev.effective_from, next.effective_from)) {
    changes.push(`生效时间：${formatDateTime(prev.effective_from)} → ${formatDateTime(next.effective_from)}`)
  }
  if (!sameValue(prev.effective_until, next.effective_until)) {
    changes.push(`失效时间：${formatDateTime(prev.effective_until)} → ${formatDateTime(next.effective_until)}`)
  }
  if (!sameValue(prev.note, next.note)) {
    changes.push(`规则备注：${prev.note || '（空）'} → ${next.note || '（空）'}`)
  }
  return changes
}
