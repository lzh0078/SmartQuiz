import request from './request'

/**
 * 错题本：按知识点聚合（当前登录用户）。
 */
export function getWrongBookSummary() {
  return request.get('/wrong-book/summary/')
}

/**
 * 错题详情（分页，只读）。
 * @param {{ knowledge_point_id?: number, include_mastered?: boolean, page?: number, page_size?: number }} params
 */
export function getWrongBookItems(params = {}) {
  const normalized = {}
  if (params.knowledge_point_id) normalized.knowledge_point_id = params.knowledge_point_id
  if (params.include_mastered) normalized.include_mastered = 1
  if (params.page) normalized.page = params.page
  if (params.page_size) normalized.page_size = params.page_size
  return request.get('/wrong-book/items/', { params: normalized })
}

/**
 * 从错题池生成重练卷（幂等：当天同筛选条件已有未提交卷则复用）。
 * 返回 paper，前端据此跳转现有答题页。
 */
export function generateRetestPaper(payload = {}) {
  const body = {}
  if (payload.knowledge_point_id) body.knowledge_point_id = payload.knowledge_point_id
  if (payload.limit) body.limit = payload.limit
  return request.post('/wrong-book/retest/', body)
}
