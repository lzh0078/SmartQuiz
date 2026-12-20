/**
 * 6.9.52 专项练习：纯函数工具（可单测，不依赖 Vue/DOM）。
 *
 * 约定与每日卷一致：
 *  - 单选/判断：{ "A": true }；多选：{ "A": true, "C": true }；
 *  - 填空/解答：{ self_correct: true/false }（自评，无需填答案文本）。
 */

export const PRACTICE_MAX_LIMIT = 50

export const QUESTION_TYPE_OPTIONS = [
  { value: 'single', label: '单选题' },
  { value: 'multiple', label: '多选题' },
  { value: 'judgment', label: '判断题' },
  { value: 'fill', label: '填空题' },
  { value: 'short_answer', label: '解答题' },
]

const TYPE_LABELS = Object.fromEntries(QUESTION_TYPE_OPTIONS.map((o) => [o.value, o.label]))

export function questionTypeLabel(value) {
  return TYPE_LABELS[value] || value || '未知题型'
}

export function difficultyText(value) {
  return { 1: '简单', 2: '中等', 3: '困难' }[Number(value)] || ''
}

/** 填空/解答题为自评题型 */
export function isSelfJudgedType(type) {
  return type === 'fill' || type === 'short_answer'
}

/**
 * 把当前题的选择/自评组装成提交给后端的 answer 对象；未作答返回 null。
 * @param {string} type 题型
 * @param {{ selected?: string|string[], selfCorrect?: boolean|null }} state
 */
export function buildAnswerPayload(type, state = {}) {
  const { selected, selfCorrect } = state
  if (type === 'single' || type === 'judgment') {
    if (!selected || typeof selected !== 'string') return null
    return { [selected]: true }
  }
  if (type === 'multiple') {
    if (!Array.isArray(selected) || !selected.length) return null
    const answer = {}
    for (const key of selected) {
      if (typeof key === 'string' && key) answer[key] = true
    }
    return Object.keys(answer).length ? answer : null
  }
  if (isSelfJudgedType(type)) {
    if (typeof selfCorrect !== 'boolean') return null
    return { self_correct: selfCorrect }
  }
  return null
}

/** 标准答案/用户答案转展示文本（仅答案值本身，选项形如 "A、C"，不附加前缀） */
export function formatAnswerText(answer) {
  if (answer === null || answer === undefined) return '（无）'
  if (Array.isArray(answer)) return answer.join('、') || '（无）'
  if (typeof answer !== 'object') return String(answer)
  if (typeof answer.self_correct === 'boolean') return answer.self_correct ? '自评：正确' : '自评：错误'
  const labels = Object.keys(answer).filter((k) => answer[k] === true).sort()
  if (labels.length) return labels.join('、')
  if (typeof answer.text === 'string' && answer.text.trim()) return answer.text
  return JSON.stringify(answer)
}

/**
 * 从已保存作答恢复选择状态（用于刷新/恢复进度）。
 * 返回 { selected, selfCorrect }。
 */
export function restoreSelection(type, userAnswer) {
  if (!userAnswer || typeof userAnswer !== 'object') {
    return { selected: type === 'multiple' ? [] : '', selfCorrect: null }
  }
  if (type === 'multiple') {
    return {
      selected: Object.keys(userAnswer).filter((k) => userAnswer[k] === true).sort(),
      selfCorrect: null,
    }
  }
  if (type === 'single' || type === 'judgment') {
    return {
      selected: Object.keys(userAnswer).find((k) => userAnswer[k] === true) || '',
      selfCorrect: null,
    }
  }
  if (isSelfJudgedType(type)) {
    const value = userAnswer.self_correct
    return { selected: '', selfCorrect: typeof value === 'boolean' ? value : null }
  }
  return { selected: '', selfCorrect: null }
}

/** 清洗筛选条件，构造 /practice/questions/ 查询参数 */
export function buildCandidateQuery(filters = {}, page = 1, pageSize = 10) {
  const query = { page, page_size: pageSize }
  if (filters.subject) query.subject = filters.subject
  if (filters.knowledgePoint) query.knowledge_point = filters.knowledgePoint
  if (filters.questionType) query.question_type = filters.questionType
  if (filters.difficulty) query.difficulty = filters.difficulty
  const search = (filters.search || '').trim()
  if (search) query.search = search
  return query
}

/** 构造「条件抽题」组卷请求体；与自选题目互斥 */
export function buildFilterPracticePayload(filters = {}, limit = 10) {
  const payload = { limit }
  if (filters.subject) payload.subject = filters.subject
  if (filters.knowledgePoint) payload.knowledge_point_ids = [filters.knowledgePoint]
  if (filters.questionType) payload.question_types = [filters.questionType]
  if (filters.difficulty) payload.difficulty = filters.difficulty
  const search = (filters.search || '').trim()
  if (search) payload.search = search
  return payload
}

/** 构造「自选题目」组卷请求体 */
export function buildManualPracticePayload(questionIds = []) {
  const ids = []
  for (const raw of questionIds) {
    const num = Number(raw)
    if (Number.isInteger(num) && num > 0 && !ids.includes(num)) ids.push(num)
  }
  return { question_ids: ids }
}

/** 校验题量输入，返回规范化后的整数或 null */
export function normalizeLimit(value) {
  const num = Number(value)
  if (!Number.isInteger(num) || num < 1 || num > PRACTICE_MAX_LIMIT) return null
  return num
}

/** 练习记录状态文案 */
export function practiceRecordStatus(row = {}) {
  const total = Number(row.question_count) || 0
  const answered = Number(row.answered_count) || 0
  if (!total) return { text: '空卷', type: 'info' }
  if (answered === 0) return { text: '未开始', type: 'info' }
  if (answered < total) return { text: `进行中 ${answered}/${total}`, type: 'warning' }
  return { text: '已完成', type: 'success' }
}
