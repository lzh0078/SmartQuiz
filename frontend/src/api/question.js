import request from './request'

/**
 * 获取题目列表（后端返回裸数组，无服务端分页/过滤）
 */
export function getQuestions() {
  return request.get('/questions/')
}

/**
 * 获取题目详情（含 options、knowledge_points）
 */
export function getQuestion(id) {
  return request.get(`/questions/${id}/`)
}

/**
 * 新增题目（题干/选项/答案/知识点一次性嵌套写入）
 */
export function createQuestion(data) {
  return request.post('/questions/', data)
}

/**
 * 更新题目（PATCH：options 传则整体替换，不传则保留）
 */
export function updateQuestion(id, data) {
  return request.patch(`/questions/${id}/`, data)
}

/**
 * 删除题目
 */
export function deleteQuestion(id) {
  return request.delete(`/questions/${id}/`)
}

/**
 * 6.9.18：提交题目报错（登录用户，只记录不改题目）
 */
export function reportQuestion(id, data) {
  return request.post(`/questions/${id}/report/`, data)
}

/**
 * 6.9.18：报错列表（管理员），支持 { status, subject, reason_type }
 */
export function getQuestionReports(params) {
  return request.get('/question-reports/', { params })
}

/**
 * 6.9.18：处理报错（管理员），改 status
 */
export function updateQuestionReport(id, data) {
  return request.patch(`/question-reports/${id}/`, data)
}
