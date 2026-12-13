import request from './request'

/**
 * 6.9.25 网页导入 API（仅管理员）。
 * 上传文件在浏览器 FormData 中构建；后端全程内存解析，不落临时文件。
 */
function postForm(url, formData) {
  // request 实例默认 Content-Type: application/json；此处必须清掉，
  // 让浏览器自动设置 multipart/form-data 的 boundary。
  return request.post(url, formData, { headers: { 'Content-Type': undefined } })
}

function buildForm(file, subjectId) {
  const form = new FormData()
  form.append('file', file)
  form.append('subject', String(subjectId))
  return form
}

/** 只校验不写库：返回 total / ok / duplicate / invalid / errors / sample。 */
export function previewImport(file, subjectId) {
  return postForm('/imports/preview/', buildForm(file, subjectId))
}

/** 正式导入：confirm=true 必填，返回 success / duplicate / failed / batch_id。 */
export function applyImport(file, subjectId) {
  const form = buildForm(file, subjectId)
  form.append('confirm', 'true')
  return postForm('/imports/', form)
}

/** 批次列表（分页）。 */
export function listImports(params = {}) {
  return request.get('/imports/', { params })
}

/** 批次详情（含逐行失败原因）。 */
export function getImportBatch(id) {
  return request.get(`/imports/${id}/`)
}
