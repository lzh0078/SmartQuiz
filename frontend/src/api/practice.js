import request from './request'

/**
 * 6.9.52 专项练习：可选题列表（已发布+审核通过，已脱敏），支持筛选分页。
 * params: { subject?, knowledge_point?, question_type?, difficulty?, search?, page?, page_size? }
 */
export function getPracticeQuestions(params = {}) {
  const query = {}
  for (const key of ['subject', 'knowledge_point', 'question_type', 'difficulty', 'search', 'page', 'page_size']) {
    if (params[key] !== undefined && params[key] !== null && params[key] !== '') query[key] = params[key]
  }
  return request.get('/practice/questions/', { params: query })
}

/**
 * 我的练习记录（含已答/正确题数）。
 */
export function getPracticePapers(params = {}) {
  const query = {}
  if (params.limit) query.limit = params.limit
  return request.get('/practice/papers/', { params: query })
}

/**
 * 生成专项练习卷：条件抽题或自选题目（question_ids）。
 * payload: { subject?, knowledge_point_ids?, question_types?, difficulty?, limit?, question_ids?, search? }
 */
export function createPracticePaper(payload = {}) {
  return request.post('/practice/papers/', payload)
}

/**
 * 逐题提交并即时判分（练习卷专属）：返回 is_correct / correct_answer / explanation。
 */
export function gradePracticeAnswer(paperId, questionId, answer) {
  return request.post(`/practice/papers/${paperId}/grade/`, {
    question_id: questionId,
    answer,
  })
}
