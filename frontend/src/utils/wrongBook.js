/**
 * 错题本前端纯函数（无 Vue/DOM 依赖，供 node:test 直接测试）。
 */

/**
 * ISO 时间 → 北京时间 "YYYY-MM-DD HH:mm"。
 * 固定 Asia/Shanghai，不依赖设备/浏览器本地时区（6.9.37）。
 */
export function formatBeijingTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(d)
  const pick = (type) => parts.find((p) => p.type === type)?.value || ''
  return `${pick('year')}-${pick('month')}-${pick('day')} ${pick('hour')}:${pick('minute')}`
}

/**
 * 把后端 summary.groups 归一化为展示用分组，补默认文案并识别未分类组。
 * 不修改原数组。
 */
export function normalizeGroups(groups) {
  return (groups || []).map((g) => ({
    ...g,
    knowledge_point_name: g.knowledge_point_name || '未分类知识点',
    subject_name: g.subject_name || '未分类',
    last_wrong_at_label: formatBeijingTime(g.last_wrong_at),
  }))
}

/**
 * 从聚合分组里挑出第一个有未掌握题的分组 id；没有则返回 null。
 * 供「开始重练」默认筛选使用。
 */
export function firstActiveKnowledgePointId(groups) {
  const found = (groups || []).find((g) => g.unmastered > 0)
  return found ? found.knowledge_point_id : null
}

/**
 * 构造重练请求参数：知识点 id 可空（空表示全部），limit 默认 10。
 * 对非法 limit 做防御，回退到 10。
 */
export function buildRetestPayload(knowledgePointId, limit = 10) {
  const payload = {}
  const kp = Number(knowledgePointId)
  if (Number.isInteger(kp) && kp > 0) payload.knowledge_point_id = kp
  const n = Number(limit)
  payload.limit = Number.isInteger(n) && n >= 1 && n <= 50 ? n : 10
  return payload
}

/**
 * 用后端返回的 paper 构造答题页路由 location：
 * 通过 query.paper=<id> 让现有答题页按 ID 加载同一份卷，
 * query.from=retest 仅用于展示来源标记，不改答题逻辑。
 */
export function retestPaperRoute(paper, knowledgePointId = null) {
  const query = { paper: String(paper && paper.id), from: 'retest' }
  if (knowledgePointId) query.kp = String(knowledgePointId)
  return { path: '/daily-paper', query }
}

/**
 * 根据路由 query 判断是否重练卷展示态。
 */
export function isRetestRoute(query) {
  return !!(query && query.from === 'retest' && query.paper)
}
