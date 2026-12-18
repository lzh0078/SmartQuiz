import request from './request'

/** 6.9.43 管理员：每日出卷规则列表（可按学科过滤）。 */
export function getPaperRules(params) {
  return request.get('/paper-rules/', { params })
}

/** 6.9.43 管理员：单条出卷规则。 */
export function getPaperRule(id) {
  return request.get(`/paper-rules/${id}/`)
}

/** 6.9.43 管理员：创建出卷规则（每学科仅一条，重复返回 409 RULE_EXISTS）。 */
export function createPaperRule(data) {
  return request.post('/paper-rules/', data)
}

/** 6.9.43 管理员：修改出卷规则（可带 version 做乐观锁，冲突返回 409）。 */
export function updatePaperRule(id, data) {
  return request.patch(`/paper-rules/${id}/`, data)
}

/** 6.9.43 管理员：规则修改审计历史（倒序）。 */
export function getPaperRuleHistory(id) {
  return request.get(`/paper-rules/${id}/history/`)
}

/** 6.9.43 管理员：规则只读预览（可用题量/缺口/组合冲突提示，不写任何业务表）。 */
export function previewPaperRule(data) {
  return request.post('/paper-rules/preview/', data)
}
