import request from './request'

/**
 * 学习统计总览（当前登录用户，只读）。
 * @param {{ days?: number, weak_limit?: number }} params
 */
export function getLearningStats(params = {}) {
  const query = {}
  if (params.days) query.days = params.days
  if (params.weak_limit) query.weak_limit = params.weak_limit
  return request.get('/stats/overview/', { params: query })
}
