import request from './request'

/**
 * 获取知识点列表
 * @param {number|string} subjectId 学科 ID，可选
 */
export function getKnowledgePoints(subjectId) {
  return request.get('/knowledge-points/', {
    params: subjectId ? { subject: subjectId } : {},
  })
}

/**
 * 新增知识点
 */
export function createKnowledgePoint(data) {
  return request.post('/knowledge-points/', data)
}

/**
 * 更新知识点（局部更新）
 */
export function updateKnowledgePoint(id, data) {
  return request.patch(`/knowledge-points/${id}/`, data)
}

/**
 * 删除知识点
 */
export function deleteKnowledgePoint(id) {
  return request.delete(`/knowledge-points/${id}/`)
}
