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
// 6.9.67：卡片布局改为等高网格 + 图标层级；「我的作答」主副文案拆分，避免长数字折行。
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
    <template v-else>
      <div class="stat-grid">
        <el-card shadow="hover" class="stat-card">
          <div class="stat-card-head">
            <span class="stat-icon stat-icon-blue"><el-icon><Document /></el-icon></span>
            <span class="stat-label">题目总数</span>
          </div>
          <div class="stat-value">{{ cards.questionsText }}</div>
          <div class="stat-description">题库全部题目</div>
        </el-card>

        <el-card shadow="hover" class="stat-card">
          <div class="stat-card-head">
            <span class="stat-icon stat-icon-teal"><el-icon><Collection /></el-icon></span>
            <span class="stat-label">学科数量</span>
          </div>
          <div class="stat-value">{{ cards.subjectsText }}</div>
          <div class="stat-description">已建学科</div>
        </el-card>

        <el-card shadow="hover" class="stat-card">
          <div class="stat-card-head">
            <span class="stat-icon stat-icon-orange"><el-icon><EditPen /></el-icon></span>
            <span class="stat-label">我的作答</span>
          </div>
          <div class="stat-value">{{ cards.mineText }}</div>
          <div class="stat-description">{{ cards.mineSub }}</div>
        </el-card>

        <el-card
          shadow="hover"
          class="stat-card clickable-card"
          role="link"
          tabindex="0"
          :aria-label="`今日试卷：${cards.today.main}，${cards.today.sub}，进入每日试卷`"
          @click="$router.push('/daily-paper')"
          @keydown.enter.prevent="$router.push('/daily-paper')"
          @keydown.space.prevent="$router.push('/daily-paper')"
        >
          <div class="stat-card-head">
            <span class="stat-icon stat-icon-purple"><el-icon><Tickets /></el-icon></span>
            <span class="stat-label">今日试卷</span>
            <el-icon class="stat-go"><ArrowRight /></el-icon>
          </div>
          <div class="stat-value">{{ cards.today.main }}</div>
          <div class="stat-description">{{ cards.today.sub }}</div>
        </el-card>
      </div>

      <el-card class="welcome-card" shadow="never">
        <div class="welcome-copy">
          <h3>开始今天的练习</h3>
          <p>
            每日试卷在 00:05 自动生成，答案在生成后 30 分钟解锁。
            进入「每日试卷」可查看今日题目与作答记录。
          </p>
        </div>
        <div class="welcome-actions">
          <el-button type="primary" @click="$router.push('/daily-paper')">
            去每日试卷
          </el-button>
          <el-button plain @click="$router.push('/practice')">
            专项练习
          </el-button>
          <el-button plain @click="$router.push('/stats')">
            学习统计
          </el-button>
          <el-button plain @click="$router.push('/wrong-book')">
            错题本
          </el-button>
        </div>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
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

/* 6.9.67：四卡片自适应等高网格（4 → 2 → 1 列由 auto-fit 完成，不新增媒体查询断点） */
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 20px;
  align-items: stretch;
}

.stat-card {
  height: 100%;
  border-radius: 12px;
  border-color: #ebeef5;
}

.stat-card :deep(.el-card__body) {
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: 18px 20px;
}

.stat-card-head {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.stat-icon {
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 9px;
  font-size: 17px;
}

.stat-icon-blue {
  background: #ecf5ff;
  color: #409eff;
}

.stat-icon-teal {
  background: #e6f7f7;
  color: #13a8a8;
}

.stat-icon-orange {
  background: #fdf6ec;
  color: #e6a23c;
}

.stat-icon-purple {
  background: #f3efff;
  color: #7c4dff;
}

.stat-label {
  color: #606266;
  font-size: 14px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stat-go {
  margin-left: auto;
  color: #c0c4cc;
  font-size: 15px;
  transition: transform 0.18s ease, color 0.18s ease;
}

.stat-value {
  margin: 14px 0 6px;
  color: #303133;
  font-size: clamp(22px, 2vw, 27px);
  font-weight: 650;
  line-height: 1.3;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.stat-description {
  margin-top: auto;
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
}

.clickable-card {
  cursor: pointer;
  transition: border-color 0.18s ease, box-shadow 0.18s ease, transform 0.18s ease;
}

.clickable-card:hover {
  border-color: #b3d8ff;
  transform: translateY(-2px);
}

.clickable-card:hover .stat-go {
  color: #409eff;
  transform: translateX(2px);
}

.clickable-card:focus-visible {
  outline: 2px solid #409eff;
  outline-offset: 2px;
}

.welcome-card {
  margin-top: 24px;
  border-radius: 12px;
  border-color: #ebeef5;
  background: linear-gradient(135deg, #f5f9ff 0%, #ffffff 55%);
}

.welcome-card :deep(.el-card__body) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}

.welcome-copy {
  flex: 1 1 320px;
  min-width: 0;
}

.welcome-copy h3 {
  margin: 0 0 8px;
  font-size: 16px;
  color: #303133;
}

.welcome-copy p {
  margin: 0;
  color: #606266;
  font-size: 14px;
  line-height: 1.8;
}

.welcome-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.welcome-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

@media (max-width: 768px) {
  .page-header {
    flex-direction: column;
  }

  .stat-grid {
    gap: 12px;
  }

  .stat-card :deep(.el-card__body) {
    padding: 14px 16px;
  }

  .stat-value {
    font-size: 22px;
  }

  .welcome-actions {
    width: 100%;
  }

  .welcome-actions :deep(.el-button) {
    flex: 1 1 calc(50% - 4px);
  }
}
</style>
