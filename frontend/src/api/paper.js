import request from './request'

/**
 * 获取生成状态与题库可用量（支持 ?date=YYYY-MM-DD）
 * 6.9.62：第二个参数 { brief: true } 走轻量模式（每日试卷页使用）：
 * 顶层字段不变，subjects 仅含是否已出卷，不做逐学科整卷预演。
 */
export function getPaperStatus(date, { brief = false } = {}) {
  const params = {}
  if (date) params.date = date
  if (brief) params.brief = 1
  return request.get('/papers/status/', { params })
}

/**
 * 获取今日试卷（不存在返回 404）
 * 6.9.12：subject 可选；不传保留旧结构并新增 papers 数组，传入则返回该学科单卷。
 */
export function getTodayPaper(subjectId) {
  return request.get('/papers/today/', subjectId ? { params: { subject: subjectId } } : {})
}

/**
 * 历史试卷列表
 */
export function getPapers() {
  return request.get('/papers/')
}

/**
 * 试卷详情（按 ID）
 */
export function getPaper(id) {
  return request.get(`/papers/${id}/`)
}

/**
 * 触发生成试卷（幂等；写操作需登录 + CSRF）。
 * date 可选，默认服务端 Asia/Shanghai 当日。
 * subject 可选，不传则按学科遍历全部生成。
 */
export function generatePaper(date, subject) {
  const payload = {}
  if (date) payload.date = date
  if (subject) payload.subject = subject
  return request.post('/papers/generate/', payload)
}

/**
 * 答案/解析读取（登录后可用，受 30 分钟服务端解锁保护）。
 * 未解锁返回 409 + code=ANSWER_LOCKED + remaining_seconds。
 */
export function getPaperAnswers(id) {
  return request.get(`/papers/${id}/answers/`)
}

/**
 * 提交作答（登录后可用）。只保存与判分，不返回对错；解锁后由答案接口展示。
 */
export function submitPaperAnswers(id, answers) {
  return request.post(`/papers/${id}/submit/`, { answers })
}

/**
 * 6.9.56 试卷提交反馈报告（完成情况 + 对错/正确率 + 需要补习的知识点）。
 * 未解锁时仅返回完成情况（result/tutoring 为 null）。
 */
export function getPaperReport(id) {
  return request.get(`/papers/${id}/report/`)
}
