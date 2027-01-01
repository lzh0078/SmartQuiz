import test from 'node:test'
import assert from 'node:assert/strict'
import { buildDashboardCards, formatTodayCard } from '../src/utils/dashboard.js'

const okPayload = {
  counts: { questions: 2695, subjects: 2 },
  mine: { papers_considered: 30, readable: 30, answered: 12, correct: 9 },
  today: {
    has_paper: true,
    can_generate: true,
    subject_count: 2,
    paper_id: 45,
    question_count: 49,
    answer_unlock_at: '2026-12-26T18:00:00+08:00',
  },
}

test('ok 状态四卡片文案与正确率四舍五入', () => {
  const now = new Date('2026-12-26T17:50:00+08:00').getTime()
  const cards = buildDashboardCards(okPayload, now, 'ok')
  assert.equal(cards.questionsText, '2695 道')
  assert.equal(cards.subjectsText, '2 个')
  assert.equal(cards.mineText, '已答 12 题')
  assert.equal(cards.mineSub, '正确率 75% · 其中 9 题正确')
  assert.equal(cards.mineAccuracy, 75)
  assert.equal(cards.today.main, '已出卷 2 个学科')
  assert.equal(cards.today.sub, '锁定中 · 还剩 10 分 0 秒')
})

test('我的作答为 0 时的空态文案', () => {
  const payload = {
    counts: { questions: 2695, subjects: 2 },
    mine: { papers_considered: 0, readable: 0, answered: 0, correct: 0 },
    today: { has_paper: false, can_generate: false, subject_count: 0 },
  }
  const cards = buildDashboardCards(payload, Date.now(), 'ok')
  assert.equal(cards.mineText, '暂无作答')
  assert.equal(cards.mineSub, '答完今日试卷后显示')
  assert.equal(cards.mineAccuracy, null)
  assert.equal(cards.today.main, '今日未出卷')
  assert.equal(cards.today.sub, '题库不足，暂不可生成')
})

test('今日未出卷时可出卷提示', () => {
  const cards = buildDashboardCards(
    { counts: {}, mine: {}, today: { has_paper: false, can_generate: true } },
    0,
    'ok',
  )
  assert.equal(cards.today.main, '今日未出卷')
  assert.equal(cards.today.sub, '题库已满足生成条件')
})

test('formatTodayCard 解锁后、无解锁时间、历史无学科卷', () => {
  const now = new Date('2026-12-26T18:05:00+08:00').getTime()
  const unlocked = formatTodayCard(okPayload.today, now)
  assert.equal(unlocked.main, '已出卷 2 个学科')
  assert.equal(unlocked.sub, '已解锁 · 今日 49 题')

  const noUnlock = formatTodayCard(
    { has_paper: true, subject_count: 0, question_count: 20, answer_unlock_at: null },
    now,
  )
  assert.equal(noUnlock.main, '已出卷（历史）')
  assert.equal(noUnlock.sub, '今日 20 题')

  const zeroUnlock = formatTodayCard(
    { has_paper: true, subject_count: 1, question_count: 19, answer_unlock_at: 'not-a-date' },
    now,
  )
  assert.equal(zeroUnlock.main, '已出卷 1 个学科')
  assert.equal(zeroUnlock.sub, '今日 19 题')
})

test('我的作答主副文案：答对 0 题时正确率仍为 0%', () => {
  const cards = buildDashboardCards(
    { counts: { questions: 2, subjects: 1 }, mine: { answered: 3, correct: 0 }, today: { has_paper: false } },
    0,
    'ok',
  )
  assert.equal(cards.mineText, '已答 3 题')
  assert.equal(cards.mineSub, '正确率 0% · 其中 0 题正确')
  assert.equal(cards.mineAccuracy, 0)
})

test('loading / error / anon 状态降级', () => {
  const loading = buildDashboardCards(null, 0, 'loading')
  assert.equal(loading.questionsText, '—')
  assert.equal(loading.today.sub, '加载中')

  const error = buildDashboardCards(null, 0, 'error')
  assert.equal(error.questionsText, '加载失败')
  assert.equal(error.mineText, '加载失败')
  assert.equal(error.today.sub, '稍后刷新重试')

  const anon = buildDashboardCards(null, 0, 'anon', 2)
  assert.equal(anon.questionsText, '—')
  assert.equal(anon.subjectsText, '2 个')
  assert.equal(anon.mineSub, '登录后显示')
  assert.equal(anon.today.sub, '登录后显示')

  const anonNoSubjects = buildDashboardCards(null, 0, 'anon', null)
  assert.equal(anonNoSubjects.subjectsText, '—')
})

test('入参缺失不抛错、不修改入参', () => {
  const snapshot = JSON.stringify(okPayload)
  const cards = buildDashboardCards({}, 0, 'ok')
  assert.equal(cards.questionsText, '0 道')
  assert.equal(cards.today.main, '今日未出卷')
  buildDashboardCards(okPayload, 0, 'ok')
  assert.equal(JSON.stringify(okPayload), snapshot)
})
