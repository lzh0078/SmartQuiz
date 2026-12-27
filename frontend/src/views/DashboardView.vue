<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { getDashboardSummary } from '../api/dashboard'
import { getSubjects } from '../api/subject'
import { buildDashboardCards } from '../utils/dashboard'
import ViewSkeleton from '../components/ViewSkeleton.vue'

// 6.9.61：首页四卡片改为单次 GET /api/dashboard/summary/ 聚合。
// 旧版进入/刷新时先拉全量题目列表（2695 题、约 0.86 MB）只为取 length，
// 再取试卷列表后逐卷串行请求最多 30 次答案接口，登录后首次进入与点「刷新」
// 要等数秒；现在一次只读聚合请求返回同样口径的数字。
const state = ref('loading')
const summary = ref(null)
const anonSubjectCount = ref(null)
const now = ref(Date.now())
let timer = null

const cards = computed(() =>
  buildDashboardCards(summary.value, now.value, state.value, anonSubjectCount.value),
)

async function loadSummary() {
  state.value = 'loading'
  try {
    summary.value = await getDashboardSummary()
    state.value = 'ok'
  } catch (e) {
    const status = e?.response?.status
    if (status === 401 || status === 403) {
      // 首页不要求登录：匿名访客保持「学科数量」可见（/api/subjects/ 读开放），
      // 其余卡片按未登录降级。
      state.value = 'anon'
      try {
        const list = await getSubjects()
        anonSubjectCount.value = Array.isArray(list) ? list.length : null
      } catch (err) {
        anonSubjectCount.value = null
      }
    } else {
      state.value = 'error'
      console.warn('首页：汇总加载失败', e?.message || e)
    }
  }
  now.value = Date.now()
  scheduleTick()
}

// 仅在「今日已出卷且未解锁」时按秒刷新倒计时；其余情况停掉定时器，避免空转
function scheduleTick() {
  const t = summary.value?.today
  const unlockAt = t?.answer_unlock_at ? new Date(t.answer_unlock_at).getTime() : null
  const locked =
    state.value === 'ok' && !!t?.has_paper && !!unlockAt && unlockAt > Date.now()
  if (locked && !timer) {
    timer = setInterval(() => {
      now.value = Date.now()
    }, 1000)
  } else if (!locked && timer) {
    clearInterval(timer)
    timer = null
  }
}

onMounted(loadSummary)

onUnmounted(() => {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
})

async function refreshAll() {
  await loadSummary()
}
</script>

<template>
  <div class="dashboard-page">
    <div class="page-header">
      <div>
        <h2>首页</h2>
        <p>欢迎使用 SmartQuiz 智能刷题系统</p>
      </div>
      <el-button :loading="state === 'loading'" @click="refreshAll">
        刷新
      </el-button>
    </div>

    <ViewSkeleton v-if="state === 'loading' && !summary" :rows="4" />
    <el-row v-else :gutter="20">
      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover">
          <div class="stat-label">题目总数</div>
          <div class="stat-value">{{ cards.questionsText }}</div>
          <div class="stat-description">题库全部题目</div>
        </el-card>
      </el-col>

      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover">
          <div class="stat-label">学科数量</div>
          <div class="stat-value">{{ cards.subjectsText }}</div>
          <div class="stat-description">已建学科</div>
        </el-card>
      </el-col>

      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover">
          <div class="stat-label">我的作答</div>
          <div class="stat-value">{{ cards.mineText }}</div>
          <div class="stat-description">{{ cards.mineSub }}</div>
        </el-card>
      </el-col>

      <el-col :xs="24" :sm="12" :lg="6">
        <el-card shadow="hover" class="clickable-card" @click="$router.push('/daily-paper')">
          <div class="stat-label">今日试卷</div>
          <div class="stat-value">{{ cards.today.main }}</div>
          <div class="stat-description">{{ cards.today.sub }}</div>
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
