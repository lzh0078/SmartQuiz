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

// 6.9.68：Hero 眉题日期同样由 now 派生（不硬编码日期），无有效值时退化为站点名
const WEEKDAYS = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六']

const heroDate = computed(() => {
  const ts = Number(now.value)
  if (!ts) return 'SMARTQUIZ · 每日'
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return 'SMARTQUIZ · 每日'
  return `今日 · ${d.getMonth() + 1}月${d.getDate()}日 ${WEEKDAYS[d.getDay()]}`
})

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
    <!-- 6.9.68：墨蓝星轨 · 书灯一点 —— 夜读底色 Hero，星轨为纯装饰（aria-hidden） -->
    <section class="hero-panel" aria-labelledby="hero-title">
      <svg class="hero-orbit" viewBox="0 0 320 220" fill="none" aria-hidden="true" focusable="false">
        <circle cx="250" cy="-30" r="210" stroke="rgba(255,255,255,0.14)" stroke-width="1" />
        <circle cx="250" cy="-30" r="150" stroke="rgba(255,255,255,0.14)" stroke-width="1" />
        <circle cx="127" cy="56" r="2.6" fill="#f0c674" />
        <circle cx="53" cy="42" r="2" fill="#f0c674" fill-opacity="0.8" />
        <circle cx="250" cy="120" r="1.8" fill="#f0c674" fill-opacity="0.7" />
        <path d="M196 27v14M189 34h14" stroke="rgba(240,198,116,0.5)" stroke-width="1" stroke-linecap="round" />
      </svg>
      <div class="hero-copy">
        <p class="hero-eyebrow">{{ heroDate }}</p>
        <h2 id="hero-title" class="hero-title">把题海，<em>读成星图</em></h2>
        <p class="hero-sub">每天几页题、几道错题、一点微光——今天，也从一题开始。</p>
      </div>
      <div class="hero-actions">
        <el-button class="hero-cta" @click="$router.push('/daily-paper')">
          去每日试卷
        </el-button>
        <el-button class="hero-refresh" :loading="state === 'loading'" @click="refreshAll">
          刷新
        </el-button>
      </div>
    </section>

    <ViewSkeleton v-if="state === 'loading' && !summary" :rows="4" />
    <template v-else>
      <div class="stat-grid">
        <el-card shadow="hover" class="stat-card stat-card-blue">
          <div class="stat-card-head">
            <span class="stat-icon stat-icon-blue"><el-icon><Document /></el-icon></span>
            <span class="stat-label">题目总数</span>
          </div>
          <div class="stat-value">{{ cards.questionsText }}</div>
          <div class="stat-description">题库全部题目</div>
        </el-card>

        <el-card shadow="hover" class="stat-card stat-card-teal">
          <div class="stat-card-head">
            <span class="stat-icon stat-icon-teal"><el-icon><Collection /></el-icon></span>
            <span class="stat-label">学科数量</span>
          </div>
          <div class="stat-value">{{ cards.subjectsText }}</div>
          <div class="stat-description">已建学科</div>
        </el-card>

        <el-card shadow="hover" class="stat-card stat-card-amber">
          <div class="stat-card-head">
            <span class="stat-icon stat-icon-orange"><el-icon><EditPen /></el-icon></span>
            <span class="stat-label">我的作答</span>
          </div>
          <div class="stat-value">{{ cards.mineText }}</div>
          <div class="stat-description">{{ cards.mineSub }}</div>
        </el-card>

        <el-card
          shadow="hover"
          class="stat-card clickable-card stat-card-violet"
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
          <h3>今日书桌</h3>
          <p>
            每日试卷在 00:05 自动生成，答案在生成后 30 分钟解锁。
            进入「每日试卷」查看今日题目与作答记录。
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
/* 6.9.68：墨蓝星轨 · 书灯一点 —— 深墨蓝夜读 Hero + 暖金书灯 + 细线星轨 + 纸感卡片 */
.dashboard-page {
  /* 为四卡网格提供容器查询上下文（禁止新增其它 @media 宽度断点） */
  container-type: inline-size;
  --ink: #263445;
  --ink-soft: #4e5b6b;
  --ink-mute: #6b7787;
  --paper: #fffefb;
  --paper-line: rgba(38, 52, 69, 0.08);
  --gold: #f0c674;
  --ease-out: cubic-bezier(0.22, 0.61, 0.36, 1);
}

.hero-panel {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 16px 24px;
  min-height: 176px;
  margin-bottom: 24px;
  padding: 28px 34px;
  border-radius: 18px;
  overflow: hidden;
  color: #f7f4ec;
  background-color: #1b2735;
  background-image:
    radial-gradient(360px 220px at 84% 10%, rgba(240, 198, 116, 0.2), transparent 70%),
    linear-gradient(135deg, #1b2735 0%, #263445 48%, #33475e 100%);
  box-shadow: 0 18px 40px -32px rgba(27, 39, 53, 0.85);
}

/* 24px 细网格 + 径向遮罩，让网格只在光晕附近若隐若现 */
.hero-panel::before {
  content: '';
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(255, 255, 255, 0.05) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255, 255, 255, 0.05) 1px, transparent 1px);
  background-size: 24px 24px;
  -webkit-mask-image: radial-gradient(130% 120% at 24% 44%, #000 0%, rgba(0, 0, 0, 0.35) 62%, transparent 88%);
  mask-image: radial-gradient(130% 120% at 24% 44%, #000 0%, rgba(0, 0, 0, 0.35) 62%, transparent 88%);
  pointer-events: none;
}

/* 装饰星轨：纯装饰层，不吃鼠标事件、不进无障碍树 */
.hero-orbit {
  position: absolute;
  top: -10px;
  right: -6px;
  width: 320px;
  height: 220px;
  z-index: 0;
  pointer-events: none;
}

.hero-copy {
  position: relative;
  z-index: 1;
  flex: 1 1 340px;
  min-width: 0;
}

.hero-eyebrow {
  margin: 0 0 10px;
  color: #f0c674;
  font-size: 12px;
  letter-spacing: 0.16em;
  font-variant-numeric: tabular-nums;
}

.hero-title {
  margin: 0;
  color: #f7f4ec;
  font-family: 'Songti SC', 'STSong', 'Source Han Serif SC', SimSun, Georgia, serif;
  font-size: clamp(28px, 3vw, 38px);
  font-weight: 600;
  line-height: 1.25;
}

.hero-title em {
  color: #f0c674;
  font-style: italic;
}

.hero-sub {
  margin: 12px 0 0;
  color: #a9b8c8;
  font-size: 14px;
  line-height: 1.75;
  /* 窄屏两行时取长度均衡的断行，避免末行只剩一两个孤字（不支持的浏览器自动忽略） */
  text-wrap: balance;
}

.hero-actions {
  position: relative;
  z-index: 1;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.hero-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.hero-cta {
  --el-button-text-color: #1b2735;
  --el-button-bg-color: #f0c674;
  --el-button-border-color: #f0c674;
  --el-button-hover-text-color: #1b2735;
  --el-button-hover-bg-color: #f7d68f;
  --el-button-hover-border-color: #f7d68f;
  --el-button-active-text-color: #1b2735;
  --el-button-active-bg-color: #e3b660;
  --el-button-active-border-color: #e3b660;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.hero-refresh {
  --el-button-text-color: #e7eef6;
  --el-button-bg-color: rgba(244, 240, 232, 0.06);
  --el-button-border-color: rgba(244, 240, 232, 0.28);
  --el-button-hover-text-color: #f7f4ec;
  --el-button-hover-bg-color: rgba(244, 240, 232, 0.14);
  --el-button-hover-border-color: rgba(240, 198, 116, 0.6);
  --el-button-active-text-color: #f7f4ec;
  --el-button-active-bg-color: rgba(244, 240, 232, 0.2);
  --el-button-active-border-color: rgba(240, 198, 116, 0.7);
}

.hero-refresh:focus-visible,
.hero-cta:focus-visible {
  outline: 2px solid #f0c674;
  outline-offset: 2px;
}

/* 四卡片等高网格：基础 2 列，内容宽 ≥1000px 时容器查询放开 4 列，≤768px 单列 */
.stat-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
  align-items: stretch;
}

@container (min-width: 1000px) {
  .stat-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

.stat-card {
  position: relative;
  height: 100%;
  border-radius: 16px;
  border: 1px solid var(--paper-line);
  background: var(--paper);
  box-shadow: 0 1px 2px rgba(38, 52, 69, 0.05), 0 14px 28px -22px rgba(38, 52, 69, 0.45);
  transition: box-shadow 220ms var(--ease-out), border-color 220ms var(--ease-out);
  overflow: hidden;
}

.stat-card :deep(.el-card__body) {
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: 18px 20px;
}

/* 顶部 2px 渐隐色条，hover 时向右延伸 */
.stat-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 20px;
  width: 48px;
  height: 2px;
  border-radius: 0 0 2px 2px;
  background: linear-gradient(90deg, var(--tone, #4a7fb5), rgba(38, 52, 69, 0));
  transition: width 220ms var(--ease-out);
  pointer-events: none;
}

.stat-card:hover::before {
  width: 72px;
}

/* 右上角序号水印（纯装饰，Georgia 斜体） */
.stat-card::after {
  position: absolute;
  top: 8px;
  right: 16px;
  font-family: Georgia, 'Songti SC', serif;
  font-style: italic;
  font-size: 56px;
  line-height: 1;
  color: rgba(38, 52, 69, 0.07);
  pointer-events: none;
  user-select: none;
}

.stat-grid .stat-card:nth-child(1)::after {
  content: '01';
}

.stat-grid .stat-card:nth-child(2)::after {
  content: '02';
}

.stat-grid .stat-card:nth-child(3)::after {
  content: '03';
}

.stat-grid .stat-card:nth-child(4)::after {
  content: '04';
}

.stat-card-blue {
  --tone: #4a7fb5;
  --tone-ink: #2f5d8a;
  --tone-soft: #edf3f9;
}

.stat-card-teal {
  --tone: #3aa79c;
  --tone-ink: #1f8a80;
  --tone-soft: #e7f5f3;
}

.stat-card-amber {
  --tone: #d9a34a;
  --tone-ink: #b8791f;
  --tone-soft: #fbf4e6;
}

.stat-card-violet {
  --tone: #8b77d6;
  --tone-ink: #6a54b8;
  --tone-soft: #f1eefb;
}

.stat-card:hover {
  box-shadow: 0 2px 4px rgba(38, 52, 69, 0.06), 0 20px 32px -24px rgba(38, 52, 69, 0.5);
}

.stat-card-head {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.stat-icon {
  width: 36px;
  height: 36px;
  flex: 0 0 36px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 11px;
  font-size: 18px;
}

.stat-icon-blue {
  background: #edf3f9;
  color: #2f5d8a;
  box-shadow: 0 6px 14px -8px #4a7fb5;
}

.stat-icon-teal {
  background: #e7f5f3;
  color: #1f8a80;
  box-shadow: 0 6px 14px -8px #3aa79c;
}

.stat-icon-orange {
  background: #fbf4e6;
  color: #b8791f;
  box-shadow: 0 6px 14px -8px #d9a34a;
}

.stat-icon-purple {
  background: #f1eefb;
  color: #6a54b8;
  box-shadow: 0 6px 14px -8px #8b77d6;
}

.stat-label {
  color: var(--ink-soft);
  font-size: 13px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stat-go {
  margin-left: auto;
  color: #c2ccd8;
  font-size: 15px;
  transition: transform 220ms var(--ease-out), color 220ms var(--ease-out);
}

.stat-value {
  margin: 14px 0 6px;
  color: var(--ink);
  font-family: 'Songti SC', 'STSong', 'Source Han Serif SC', SimSun, Georgia, serif;
  font-size: clamp(24px, 2vw, 27px);
  font-weight: 600;
  line-height: 1.35;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.stat-description {
  margin-top: auto;
  color: var(--ink-mute);
  font-size: 12px;
  line-height: 1.5;
}

.clickable-card {
  cursor: pointer;
  transition: border-color 220ms var(--ease-out), box-shadow 220ms var(--ease-out), transform 220ms var(--ease-out);
}

.clickable-card:hover {
  border-color: rgba(64, 158, 255, 0.35);
  transform: translateY(-3px);
  box-shadow: 0 4px 10px rgba(38, 52, 69, 0.08), 0 26px 40px -22px rgba(38, 52, 69, 0.55);
}

.clickable-card:hover .stat-go {
  color: #409eff;
  transform: translateX(3px);
}

.clickable-card:focus-visible {
  outline: 2px solid #409eff;
  outline-offset: 2px;
}

.welcome-card {
  position: relative;
  margin-top: 22px;
  border-radius: 16px;
  border: 1px solid var(--paper-line);
  background-color: #ffffff;
  background-image: radial-gradient(240px 140px at 92% 80%, rgba(240, 198, 116, 0.14), transparent 70%);
  overflow: hidden;
}

.welcome-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  bottom: 0;
  width: 3px;
  background: linear-gradient(180deg, #f0c674 0%, rgba(240, 198, 116, 0.25) 100%);
  pointer-events: none;
}

.welcome-card :deep(.el-card__body) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 22px 24px;
}

.welcome-copy {
  flex: 1 1 320px;
  min-width: 0;
}

.welcome-copy h3 {
  margin: 0 0 8px;
  color: var(--ink);
  font-family: 'Songti SC', 'STSong', 'Source Han Serif SC', SimSun, Georgia, serif;
  font-size: 18px;
  font-weight: 600;
  letter-spacing: 0.01em;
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
  .hero-panel {
    min-height: 0;
    margin-bottom: 18px;
    padding: 20px 18px;
    border-radius: 14px;
    gap: 14px;
  }

  .hero-orbit {
    display: none;
  }

  .hero-copy {
    flex: 1 1 100%;
  }

  .hero-title {
    font-size: 22px;
  }

  .hero-sub {
    font-size: 13px;
  }

  .hero-actions {
    width: 100%;
  }

  .hero-actions :deep(.el-button) {
    flex: 0 1 auto;
  }

  .stat-grid {
    grid-template-columns: 1fr;
    gap: 12px;
  }

  .stat-card {
    border-radius: 14px;
  }

  .stat-card::before {
    left: 16px;
  }

  .stat-card::after {
    font-size: 44px;
  }

  .stat-card :deep(.el-card__body) {
    padding: 14px 16px;
  }

  .stat-icon {
    width: 32px;
    height: 32px;
    flex-basis: 32px;
    font-size: 16px;
  }

  .stat-value {
    font-size: 21px;
  }

  .welcome-card {
    margin-top: 16px;
  }

  .welcome-card :deep(.el-card__body) {
    padding: 18px;
  }

  .welcome-actions {
    width: 100%;
  }

  .welcome-actions :deep(.el-button) {
    flex: 1 1 calc(50% - 4px);
  }
}

/* 降级动效：关闭位移与宽度过渡，保留颜色/描边/阴影反馈 */
@media (prefers-reduced-motion: reduce) {
  .stat-card,
  .clickable-card,
  .stat-card::before,
  .stat-go,
  .hero-cta,
  .hero-refresh {
    transition-property: color, background-color, border-color, box-shadow;
    transition-duration: 120ms;
  }

  .clickable-card:hover {
    transform: none;
  }

  .clickable-card:hover .stat-go {
    transform: none;
  }
}
</style>
