import request from './request'

/**
 * 获取学科列表
 */
export function getSubjects() {
  return request.get('/subjects/')
}

/**
 * 新增学科
 */
export function createSubject(data) {
  return request.post('/subjects/', data)
}

/**
 * 更新学科（局部更新）
 */
export function updateSubject(id, data) {
  return request.patch(`/subjects/${id}/`, data)
}

/**
 * 删除学科
 */
export function deleteSubject(id) {
  return request.delete(`/subjects/${id}/`)
}
