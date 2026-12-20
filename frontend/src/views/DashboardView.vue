<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { getPaperAnswers, getPaper, getPaperStatus, getPapers, getTodayPaper } from '../api/paper'
import { getSubjects } from '../api/subject'
import { getQuestions } from '../api/question'
import { useAuth } from '../stores/auth'

const { isAuthenticated } = useAuth()

// 四张卡片各自独立状态：loading / ok / error，任一失败只影响自己，不影响整页
const stats = ref({
  questions: { state: 'loading', value: null },
  subjects: { state: 'loading', value: null },
  mine: { state: 'loading' },
  today: { state: 'loading' },
})

const now = ref(Date.now())
let timer = null

async function loadCounts() {
  try {
    const list = await getQuestions()
    stats.value.questions = { state: 'ok', value: Array.isArray(list) ? list.length : 0 }
  } catch (e) {
    // 6.9.6 起 /api/questions/ 需要登录；首页本身不要求登录，匿名按"未登录"降级
    const status = e?.response?.status
    stats.value.questions = (status === 401 || status === 403)
      ? { state: 'anon' }
      : { state: 'error' }
    if (status !== 401 && status !== 403) {
      console.warn('首页：题目总数加载失败', e?.message || e)
    }
  }

  try {
    const list = await getSubjects()
    stats.value.subjects = { state: 'ok', value: Array.isArray(list) ? list.length : 0 }
  } catch (e) {
    stats.value.subjects = { state: 'error' }
    console.warn('首页：学科数量加载失败', e?.message || e)
  }
}

/**
 * 「我的作答」：没有现成统计接口，用现有接口聚合。
 * /papers/ 取最近 30 份 → 逐卷 /papers/{id}/answers/：
 *   409 ANSWER_LOCKED（未解锁）或其它错误 → 跳过该卷，不影响其余卷。
 * 以服务端返回的 submitted / is_correct 为准，不在前端推断判分。
 */
async function loadMine() {
  if (!isAuthenticated.value) {
    stats.value.mine = { state: 'anon' }
    return
  }
  try {
    const papers = await getPapers()
    const recent = (Array.isArray(papers) ? papers : []).slice(0, 30)
    let answered = 0
    let correct = 0
    let readable = 0
    for (const p of recent) {
      try {
        const res = await getPaperAnswers(p.id)
        readable += 1
        const items = (res && res.items) || []
        for (const it of items) {
          if (it.submitted) {
            answered += 1
            if (it.is_correct) correct += 1
          }
        }
      } catch {
        // 409=未解锁 / 其他：跳过该卷
      }
    }
    stats.value.mine = { state: 'ok', answered, correct, readable }
  } catch (e) {
    stats.value.mine = { state: 'error' }
    console.warn('首页：我的作答加载失败', e?.message || e)
  }
}

async function loadToday() {
  try {
    const status = await getPaperStatus()
    // 6.9.12：按学科出卷后，以 status.subjects 中已有卷的学科为准
    const subjectPapers = (status?.subjects || []).filter(s => s.paper_id)
    const hasPaper = !!(status && status.has_paper) || subjectPapers.length > 0
    const canGenerate = !!(status && status.can_generate)
    if (!hasPaper) {
      stats.value.today = { state: 'ok', hasPaper: false, canGenerate, subjectCount: 0 }
      return
    }
    // 默认取第一个已出卷学科（与每日试卷页默认 tab 一致）
    const paper = subjectPapers.length
      ? await getPaper(subjectPapers[0].paper_id)
      : await getTodayPaper()
    const unlockAt = paper && paper.answer_unlock_at
      ? new Date(paper.answer_unlock_at).getTime()
      : null
    stats.value.today = {
      state: 'ok',
      hasPaper: true,
      subjectCount: subjectPapers.length,
      count: paper?.question_count ?? (paper?.items?.length || 0),
      unlockAt,
    }
  } catch (e) {
    // F1 起 /papers/today/ 需要登录；首页本身不要求登录，匿名访客按"未登录"降级而非报错
    const status = e?.response?.status
    stats.value.today = (status === 401 || status === 403)
      ? { state: 'anon' }
      : { state: 'error' }
    if (status !== 401 && status !== 403) {
      console.warn('首页：今日试卷加载失败', e?.message || e)
    }
  }
}

// —— 展示层 ——

function countText(card, unit) {
  if (card.state === 'loading') return '—'
  if (card.state === 'anon') return '—'
  if (card.state === 'error') return '加载失败'
  return `${card.value} ${unit}`
}

const questionsText = computed(() => countText(stats.value.questions, '道'))
const subjectsText = computed(() => countText(stats.value.subjects, '个'))

const mineText = computed(() => {
  const m = stats.value.mine
  if (m.state === 'loading') return '—'
  if (m.state === 'anon') return '—'
  if (m.state === 'error') return '加载失败'
  if (!m.answered) return '暂无作答'
  const rate = Math.round((m.correct / m.answered) * 100)
  return `已答 ${m.answered} 题 · 正确率 ${rate}%`
})

const mineSub = computed(() => {
  const m = stats.value.mine
  if (m.state === 'ok' && m.answered) return `其中 ${m.correct} 题正确`
  if (m.state === 'ok') return '答完今日试卷后显示'
  if (m.state === 'anon') return '登录后显示'
  return '统计作答记录'
})

const todayView = computed(() => {
  const t = stats.value.today
  if (t.state === 'loading') return { main: '—', sub: '加载中' }
  if (t.state === 'anon') return { main: '—', sub: '登录后显示' }
  if (t.state === 'error') return { main: '加载失败', sub: '稍后刷新重试' }
  if (!t.hasPaper) {
    return {
      main: '今日未出卷',
      sub: t.canGenerate ? '题库已满足生成条件' : '题库不足，暂不可生成',
    }
  }
  if (!t.unlockAt) {
    return {
      main: t.subjectCount ? `已出卷 ${t.subjectCount} 个学科` : '已出卷（历史）',
      sub: `今日 ${t.count} 题`,
    }
  }
  const diff = t.unlockAt - now.value
  const main = t.subjectCount ? `已出卷 ${t.subjectCount} 个学科` : '已出卷（历史）'
  if (diff > 0) {
    const min = Math.floor(diff / 60000)
    const sec = Math.floor((diff % 60000) / 1000)
    return { main, sub: `锁定中 · 还剩 ${min} 分 ${sec} 秒` }
  }
  return { main, sub: `已解锁 · 今日 ${t.count} 题` }
})

function scheduleTick() {
  const t = stats.value.today
  // 仅在“今日已出卷且未解锁”时按秒刷新；其余情况停掉定时器，避免空转
  const locked = t.state === 'ok' && t.hasPaper && t.unlockAt && t.unlockAt > Date.now()
  if (locked && !timer) {
    timer = setInterval(() => { now.value = Date.now() }, 1000)
  } else if (!locked && timer) {
    clearInterval(timer)
    timer = null
  }
}

onMounted(async () => {
  await Promise.all([loadCounts(), loadMine(), loadToday()])
  now.value = Date.now()
  scheduleTick()
})

onUnmounted(() => {
  if (timer) { clearInterval(timer); timer = null }
})

async function refreshAll() {
  stats.value = {
    questions: { state: 'loading', value: null },
    subjects: { state: 'loading', value: null },
    mine: { state: 'loading' },
    today: { state: 'loading' },
  }
  await Promise.all([loadCounts(), loadMine(), loadToday()])
  now.value = Date.now()
  scheduleTick()
}
</script>

<template>
  <div class="dashboard-page">
    <div class="page-header">
      <div>
        <h2>首页</h2>
        <p>欢迎使用 SmartQuiz 智能刷题系统</p>
      </div>
      <el-button :loading="stats.questions.state === 'loading'" @click="refreshAll">
        刷新
      </el-button>
    </div>

    <el-row :gutter="20">
      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover">
          <div class="stat-label">题目总数</div>
          <div class="stat-value">{{ questionsText }}</div>
          <div class="stat-description">题库全部题目</div>
        </el-card>
      </el-col>

      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover">
          <div class="stat-label">学科数量</div>
          <div class="stat-value">{{ subjectsText }}</div>
          <div class="stat-description">已建学科</div>
        </el-card>
      </el-col>

      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover">
          <div class="stat-label">我的作答</div>
          <div class="stat-value">{{ mineText }}</div>
          <div class="stat-description">{{ mineSub }}</div>
        </el-card>
      </el-col>

      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover" class="clickable-card" @click="$router.push('/daily-paper')">
          <div class="stat-label">今日试卷</div>
          <div class="stat-value">{{ todayView.main }}</div>
          <div class="stat-description">{{ todayView.sub }}</div>
        </el-card>
      </el-col>
    </el-row>

    <el-card class="welcome-card" shadow="never">
      <h3>开始今天的练习</h3>
      <p>
        每日试卷在 00:05 自动生成，答案在生成后 30 分钟解锁。
        进入「每日试卷」可查看今日题目与作答记录。
      </p>
      <el-button type="primary" @click="$router.push('/daily-paper')">
        去每日试卷
      </el-button>
      <el-button plain @click="$router.push('/practice')">
        专项练习
      </el-button>
      <el-button plain @click="$router.push('/stats')">
        学习统计
      </el-button>
    </el-card>
  </div>
</template>

<style scoped>
.clickable-card {
  cursor: pointer;
}

.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 24px;
}

.page-header h2 {
  margin: 0 0 8px;
  font-size: 22px;
  color: #303133;
}

.page-header p {
  margin: 0;
  color: #909399;
  font-size: 14px;
}

.stat-label {
  color: #606266;
  font-size: 14px;
}

.stat-value {
  margin: 16px 0 8px;
  color: #409eff;
  font-size: 25px;
  font-weight: 600;
  word-break: break-all;
}

.stat-description {
  color: #a8abb2;
  font-size: 12px;
}

.welcome-card {
  margin-top: 24px;
}

.welcome-card h3 {
  margin: 0 0 12px;
}

.welcome-card p {
  margin: 0 0 16px;
  color: #606266;
  line-height: 1.8;
}

@media (max-width: 768px) {
  .page-header {
    flex-direction: column;
  }

  .stat-value {
    font-size: 22px;
  }

  .el-col {
    margin-bottom: 12px;
  }
}
</style>
