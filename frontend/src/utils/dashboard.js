/**
 * 首页卡片展示层纯函数（6.9.61，无 Vue/DOM 依赖，供 node:test 直接测试）。
 *
 * 输入为 GET /api/dashboard/summary/ 的返回（或 loading / anon / error 状态），
 * 输出四张卡片的文案；只做格式化，不做任何请求或数据推断。
 */

export const DASHBOARD_STATES = {
  LOADING: 'loading',
  ANON: 'anon',
  ERROR: 'error',
  OK: 'ok',
}

function safeNumber(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num : 0
}

/** 今日试卷卡片：未出卷 / 锁定倒计时 / 已解锁 三态文案。 */
export function formatTodayCard(today, now = Date.now()) {
  const data = today || {}
  if (!data.has_paper) {
    return {
      main: '今日未出卷',
      sub: data.can_generate ? '题库已满足生成条件' : '题库不足，暂不可生成',
    }
  }
  const count = safeNumber(data.question_count)
  const subjectCount = safeNumber(data.subject_count)
  const main = subjectCount ? `已出卷 ${subjectCount} 个学科` : '已出卷（历史）'
  const unlockAt = data.answer_unlock_at ? new Date(data.answer_unlock_at).getTime() : null
  if (!unlockAt || Number.isNaN(unlockAt)) {
    return { main, sub: `今日 ${count} 题` }
  }
  const diff = unlockAt - now
  if (diff > 0) {
    const min = Math.floor(diff / 60000)
    const sec = Math.floor((diff % 60000) / 1000)
    return { main, sub: `锁定中 · 还剩 ${min} 分 ${sec} 秒` }
  }
  return { main, sub: `已解锁 · 今日 ${count} 题` }
}

/** 首页四张卡片文案（题干数量、学科数量、我的作答、今日试卷）。 */
export function buildDashboardCards(payload, now = Date.now(), state = DASHBOARD_STATES.OK, anonSubjectCount = null) {
  if (state === DASHBOARD_STATES.LOADING) {
    return {
      questionsText: '—',
      subjectsText: '—',
      mineText: '—',
      mineSub: '统计作答记录',
      today: { main: '—', sub: '加载中' },
    }
  }
  if (state === DASHBOARD_STATES.ERROR) {
    return {
      questionsText: '加载失败',
      subjectsText: '加载失败',
      mineText: '加载失败',
      mineSub: '统计作答记录',
      today: { main: '加载失败', sub: '稍后刷新重试' },
    }
  }
  if (state === DASHBOARD_STATES.ANON) {
    return {
      questionsText: '—',
      subjectsText: typeof anonSubjectCount === 'number' ? `${anonSubjectCount} 个` : '—',
      mineText: '—',
      mineSub: '登录后显示',
      today: { main: '—', sub: '登录后显示' },
    }
  }

  const counts = (payload && payload.counts) || {}
  const mine = (payload && payload.mine) || {}
  const answered = safeNumber(mine.answered)
  const correct = safeNumber(mine.correct)
  const rate = answered ? Math.round((correct / answered) * 100) : 0
  return {
    questionsText: `${safeNumber(counts.questions)} 道`,
    subjectsText: `${safeNumber(counts.subjects)} 个`,
    // 6.9.67：长文案拆成「主指标 + 副说明」，卡片大数字不再被迫折行
    mineText: answered ? `已答 ${answered} 题` : '暂无作答',
    mineSub: answered ? `正确率 ${rate}% · 其中 ${correct} 题正确` : '答完今日试卷后显示',
    mineAccuracy: answered ? rate : null,
    today: formatTodayCard(payload && payload.today, now),
  }
}
