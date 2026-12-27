/**
 * 6.9.62 题库管理页服务端分页/筛选的纯函数工具。
 */

/**
 * 把页面筛选状态组装成 GET /api/questions/ 的查询参数。
 * 空值不传；keyword 映射为后端 search。
 */
export function buildQuestionListParams(filters = {}, page = 1, pageSize = 10) {
  const params = {
    page: Math.max(1, Number(page) || 1),
    page_size: Math.max(1, Number(pageSize) || 10),
  }
  const keyword = String(filters.keyword ?? '').trim()
  if (keyword) params.search = keyword
  const subject = filters.subject
  if (subject !== null && subject !== undefined && subject !== '') {
    params.subject = subject
  }
  const kp = filters.knowledgePoint
  if (kp !== null && kp !== undefined && kp !== '') {
    params.knowledge_point = kp
  }
  if (filters.questionType) params.question_type = filters.questionType
  const difficulty = filters.difficulty
  if (difficulty) params.difficulty = difficulty
  return params
}

/**
 * 归一化列表响应：
 *  - 分页结构 {count, results} -> {items, total}
 *  - 旧裸数组（兼容/降级）-> {items, total: items.length}
 */
export function normalizeQuestionPage(payload) {
  if (Array.isArray(payload)) {
    return { items: payload, total: payload.length }
  }
  const items = Array.isArray(payload?.results) ? payload.results : []
  const count = Number(payload?.count)
  return { items, total: Number.isFinite(count) ? count : items.length }
}

/**
 * 删除当前页最后一条后是否需要回退上一页（避免停留在空页）。
 */
export function nextPageAfterDelete(currentPage, remainingOnPage) {
  const page = Math.max(1, Number(currentPage) || 1)
  return remainingOnPage <= 0 && page > 1 ? page - 1 : page
}
