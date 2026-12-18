import request from './request'

/**
 * 6.9.42 管理员：反馈列表。
 * 带 page/page_size 返回 { count, page, page_size, total_pages, results, summary }；
 * 支持 status / reason_type / subject / question_id / user / date_from / date_to 过滤。
 */
export function getQuestionReports(params) {
  return request.get('/question-reports/', { params })
}

/** 6.9.42 管理员：反馈数量统计（按除状态外的过滤条件）。 */
export function getQuestionReportSummary(params) {
  return request.get('/question-reports/summary/', { params })
}

/** 6.9.42 管理员：反馈详情（含题目快照与全部处理历史/内部备注）。 */
export function getQuestionReportDetail(id) {
  return request.get(`/question-reports/${id}/`)
}

/** 6.9.42 管理员：处理反馈（status / admin_reply / internal_note）。 */
export function updateQuestionReport(id, data) {
  return request.patch(`/question-reports/${id}/`, data)
}

/** 6.9.42 普通用户：我的反馈列表（仅本人，分页）。 */
export function getMyQuestionReports(params) {
  return request.get('/my/question-reports/', { params })
}

/** 6.9.42 普通用户：我的反馈详情（仅本人；他人反馈 404）。 */
export function getMyQuestionReportDetail(id) {
  return request.get(`/my/question-reports/${id}/`)
}
