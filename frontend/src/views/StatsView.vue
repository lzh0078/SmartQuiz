<template>
  <div class="stats-page">
    <div class="page-header">
      <h2 class="page-title">学习统计</h2>
      <div class="header-actions">
        <el-button plain @click="$router.push('/wrong-book')">错题本</el-button>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      class="error-alert"
    />

    <div v-loading="loading" class="stats-body">
      <!-- 总览卡片 -->
      <div class="stat-cards">
        <div class="stat-card">
          <div class="stat-label">累计作答</div>
          <div class="stat-value">{{ overview.total_answered || 0 }}</div>
          <div class="stat-desc">答对 {{ overview.correct_count || 0 }} 次 · 活跃 {{ overview.active_days || 0 }} 天</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">总体正确率</div>
          <div class="stat-value" :class="'level-' + accuracyLevel(overview.accuracy)">
            {{ formatPercent(overview.accuracy) }}
          </div>
          <div class="stat-desc">今日已答 {{ overview.today_answered || 0 }} 题</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">连续学习</div>
          <div class="stat-value">{{ overview.streak_days || 0 }} <span class="stat-unit">天</span></div>
          <div class="stat-desc">今日 {{ overview.today_answered ? '已作答' : '尚未作答' }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">错题掌握率</div>
          <div class="stat-value">{{ formatPercent(review.mastery_rate) }}</div>
          <div class="stat-desc">已掌握 {{ review.mastered || 0 }} / {{ review.total || 0 }} 道</div>
        </div>
      </div>

      <!-- 正确率趋势 -->
      <section class="panel trend-panel">
        <div class="panel-head">
          <div>
            <h3 class="panel-title">正确率趋势</h3>
            <div class="panel-sub">
              近 {{ range.days || days }} 天作答 {{ range.answered || 0 }} 次 · 正确率
              {{ formatPercent(range.accuracy) }}
            </div>
          </div>
          <el-radio-group v-model="days" size="small" @change="onDaysChange">
            <el-radio-button :value="7">7 天</el-radio-button>
            <el-radio-button :value="14">14 天</el-radio-button>
            <el-radio-button :value="30">30 天</el-radio-button>
          </el-radio-group>
        </div>

        <div ref="chartWrap" class="chart-wrap">
          <svg
            v-if="chart.hasData"
            :width="chart.width"
            :height="chart.height"
            :viewBox="`0 0 ${chart.width} ${chart.height}`"
            class="trend-svg"
            role="group"
            aria-label="每日正确率趋势图，可聚焦圆点并用回车查看当日详情"
          >
            <g>
              <template v-for="line in chart.gridLines" :key="line.value">
                <line
                  :x1="chart.padX"
                  :x2="chart.width - chart.padX"
                  :y1="line.y"
                  :y2="line.y"
                  class="grid-line"
                />
                <text
                  :x="chart.padX - 8"
                  :y="line.y + 4"
                  text-anchor="end"
                  class="grid-text"
                >
                  {{ line.value }}
                </text>
              </template>
            </g>
            <path v-if="chart.areaPath" :d="chart.areaPath" class="trend-area" />
            <polyline v-if="chart.active.length > 1" :points="chart.polyline" class="trend-line" />
            <g
              v-for="point in chart.active"
              :key="point.date"
              class="trend-point"
              role="button"
              tabindex="0"
              :aria-label="trendPointHint(point)"
              :aria-pressed="selectedPoint && selectedPoint.date === point.date ? 'true' : 'false'"
              @click="selectedPoint = point"
              @focus="selectedPoint = point"
              @keydown.enter.prevent="selectedPoint = point"
              @keydown.space.prevent="selectedPoint = point"
            >
              <circle
                :cx="point.x"
                :cy="point.y"
                :r="selectedPoint && selectedPoint.date === point.date ? 5 : 3.5"
                class="trend-dot"
              />
              <circle :cx="point.x" :cy="point.y" :r="11" class="trend-hit">
                <title>{{ trendPointHint(point) }}</title>
              </circle>
            </g>
            <g>
              <text
                v-for="label in chart.xLabels"
                :key="label.index"
                :x="label.x"
                :y="label.y"
                :text-anchor="label.anchor"
                class="axis-text"
              >
                {{ label.label }}
              </text>
            </g>
          </svg>
          <el-empty
            v-else
            :description="`近 ${range.days || days} 天还没有作答记录`"
            :image-size="60"
          />
        </div>
        <div v-if="chart.hasData" class="trend-caption" aria-live="polite">
          {{ selectedPoint ? trendPointHint(selectedPoint) : '点按、悬停或键盘聚焦圆点可查看当日作答详情' }}
        </div>
      </section>

      <div class="stats-grid">
        <!-- 薄弱知识点 -->
        <section class="panel weak-panel">
          <div class="panel-head">
            <div>
              <h3 class="panel-title">薄弱知识点</h3>
              <div class="panel-sub">按正确率从低到高排列，仅列出有答错记录的知识点</div>
            </div>
          </div>
          <div v-if="weakPoints.length" class="weak-list">
            <div
              v-for="row in weakPoints"
              :key="row.knowledge_point_id === null ? 'unclassified' : row.knowledge_point_id"
              class="weak-row"
            >
              <div class="weak-head">
                <span class="weak-name">{{ row.knowledge_point_name }}</span>
                <span class="weak-subject">{{ row.subject_name }}</span>
                <el-tag size="small" :type="levelTagType(row.level)">
                  {{ row.levelLabel }} · {{ row.accuracyText }}
                </el-tag>
                <el-button
                  class="weak-retest"
                  type="primary"
                  plain
                  size="small"
                  :loading="retesting === rowKey(row)"
                  @click="runRetest(row)"
                >
                  去重练
                </el-button>
              </div>
              <div class="progress-track">
                <div
                  class="progress-fill"
                  :class="'level-bg-' + row.level"
                  :style="{ width: barWidth(row.accuracy) }"
                />
              </div>
              <div class="weak-meta">
                <span>
                  作答 {{ row.answered }} 次 · 答错 {{ row.wrong }} 次 · 未掌握错题
                  {{ row.unmastered }} 道
                </span>
                <span>最近答错 {{ row.last_wrong_label }}</span>
              </div>
            </div>
          </div>
          <el-empty
            v-else
            description="暂无薄弱知识点——继续保持"
            :image-size="60"
          />
        </section>

        <!-- 错题重练进度 -->
        <section class="panel review-panel">
          <div class="panel-head">
            <div>
              <h3 class="panel-title">错题重练进度</h3>
              <div class="panel-sub">连续答对 {{ review.mastered_streak || 2 }} 次即标记为已掌握</div>
            </div>
          </div>

          <div class="review-numbers">
            <div class="review-num">
              <div class="review-num-value">{{ review.total || 0 }}</div>
              <div class="review-num-label">错题总数</div>
            </div>
            <div class="review-num">
              <div class="review-num-value danger-text">{{ review.unmastered || 0 }}</div>
              <div class="review-num-label">未掌握</div>
            </div>
            <div class="review-num">
              <div class="review-num-value success-text">{{ review.mastered || 0 }}</div>
              <div class="review-num-label">已掌握</div>
            </div>
            <div class="review-num">
              <div class="review-num-value">{{ formatPercent(review.mastery_rate) }}</div>
              <div class="review-num-label">掌握率</div>
            </div>
          </div>

          <div class="progress-track review-progress">
            <div
              class="progress-fill level-bg-good"
              :style="{ width: barWidth(review.mastery_rate) }"
            />
          </div>

          <ul class="review-list">
            <li>
              <span class="review-label">即将掌握</span>
              <span class="review-value">
                再答对 {{ Math.max((review.mastered_streak || 2) - 1, 1) }} 次即掌握：
                {{ review.almost_mastered || 0 }} 道
              </span>
            </li>
            <li>
              <span class="review-label">近 {{ review.recent_mastered_days || 7 }} 天新掌握</span>
              <span class="review-value">{{ review.recent_mastered || 0 }} 道</span>
            </li>
            <li>
              <span class="review-label">重练卷</span>
              <span class="review-value">
                已生成 {{ review.retest_paper_count || 0 }} 份 · 重练作答
                {{ review.retest_answered || 0 }} 次 · 正确率
                {{ formatPercent(review.retest_accuracy) }}
              </span>
            </li>
            <li>
              <span class="review-label">最近答错</span>
              <span class="review-value">{{ formatBeijingTime(review.last_wrong_at) }}</span>
            </li>
          </ul>

          <div class="review-actions">
            <el-button
              type="primary"
              :loading="retesting === 'all'"
              @click="runRetest(null)"
            >
              生成重练卷
            </el-button>
            <el-button plain @click="$router.push('/wrong-book')">去错题本</el-button>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getLearningStats } from '../api/stats'
import { generateRetestPaper } from '../api/wrongBook'
import { extractApiErrorMessage } from '../utils/apiError'
import { buildRetestPayload, retestPaperRoute, formatBeijingTime } from '../utils/wrongBook'
import {
  formatPercent,
  accuracyLevel,
  trendPointHint,
  normalizeTrend,
  buildTrendChart,
  normalizeWeakPoints,
  barWidth,
} from '../utils/stats'

const router = useRouter()

const loading = ref(false)
const errorMessage = ref('')
const days = ref(14)
const overview = ref({})
const range = ref({})
const trend = ref([])
const weakPoints = ref([])
const review = ref({})
const selectedPoint = ref(null)
const retesting = ref(null)

const chartWrap = ref(null)
const chartWidth = ref(640)

const chart = computed(() =>
  buildTrendChart(trend.value, {
    width: chartWidth.value,
    height: chartWidth.value < 480 ? 200 : 240,
    padX: chartWidth.value < 420 ? 28 : 36,
    padTop: 14,
    padBottom: 26,
  }),
)

function levelTagType(level) {
  if (level === 'weak') return 'danger'
  if (level === 'medium') return 'warning'
  if (level === 'good') return 'success'
  return 'info'
}

function rowKey(row) {
  return row && row.knowledge_point_id !== null && row.knowledge_point_id !== undefined
    ? String(row.knowledge_point_id)
    : 'unclassified'
}

function measure() {
  const el = chartWrap.value
  if (!el) return
  const width = Math.floor(el.clientWidth || 0)
  if (width > 0) chartWidth.value = Math.max(260, width)
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await getLearningStats({ days: days.value })
    overview.value = (data && data.overview) || {}
    range.value = (data && data.range) || {}
    trend.value = normalizeTrend(data && data.trend)
    weakPoints.value = normalizeWeakPoints(data && data.weak_points)
    review.value = (data && data.review_progress) || {}
    selectedPoint.value = null
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载学习统计失败')
    overview.value = {}
    range.value = {}
    trend.value = []
    weakPoints.value = []
    review.value = {}
  } finally {
    loading.value = false
  }
}

function onDaysChange() {
  load()
}

async function runRetest(row) {
  const key = row ? rowKey(row) : 'all'
  if (retesting.value) return
  retesting.value = key
  try {
    const kpId = row ? row.knowledge_point_id : null
    const data = await generateRetestPaper(buildRetestPayload(kpId, 10))
    const paper = data && data.paper
    if (!paper) throw new Error('重练卷生成失败')
    router.push(retestPaperRoute(paper, kpId))
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '生成重练卷失败'))
  } finally {
    retesting.value = null
  }
}

onMounted(() => {
  measure()
  window.addEventListener('resize', measure)
  load()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', measure)
})
</script>

<style scoped>
.stats-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.page-title {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
}
.header-actions {
  display: flex;
  gap: 8px;
}
.error-alert {
  margin-bottom: 4px;
}
.stats-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.stat-cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.stat-card {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 14px 16px;
  min-width: 0;
}
.stat-label {
  color: #909399;
  font-size: 13px;
}
.stat-value {
  font-size: 26px;
  font-weight: 600;
  color: #303133;
  line-height: 1.4;
  overflow-wrap: anywhere;
}
.stat-unit {
  font-size: 14px;
  font-weight: 400;
  color: #909399;
}
.stat-desc {
  color: #909399;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.level-weak {
  color: #f56c6c;
}
.level-medium {
  color: #e6a23c;
}
.level-good {
  color: #67c23a;
}
.panel {
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 16px;
  min-width: 0;
}
.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.panel-title {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}
.panel-sub {
  color: #909399;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.chart-wrap {
  width: 100%;
  min-height: 120px;
  display: flex;
  justify-content: center;
}
.trend-svg {
  display: block;
  max-width: 100%;
}
.grid-line {
  stroke: #ebeef5;
  stroke-width: 1;
}
.grid-text {
  fill: #a8abb2;
  font-size: 11px;
}
.axis-text {
  fill: #909399;
  font-size: 11px;
}
.trend-area {
  fill: rgba(64, 158, 255, 0.12);
}
.trend-line {
  fill: none;
  stroke: #409eff;
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
}
.trend-dot {
  fill: #409eff;
  stroke: #fff;
  stroke-width: 1.5;
}
.trend-hit {
  fill: transparent;
  cursor: pointer;
}
.trend-point {
  cursor: pointer;
}
.trend-point:focus {
  outline: none;
}
.trend-point:focus-visible .trend-dot {
  stroke: #409eff;
  stroke-width: 3;
}
.trend-point:focus-visible .trend-hit {
  stroke: rgba(64, 158, 255, 0.45);
  stroke-width: 2;
}
.trend-caption {
  margin-top: 6px;
  color: #606266;
  font-size: 12px;
  text-align: center;
  min-height: 18px;
}
.stats-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
  gap: 16px;
  align-items: start;
}
.weak-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.weak-row {
  border: 1px solid #f0f2f5;
  border-radius: 6px;
  padding: 10px 12px;
  min-width: 0;
}
.weak-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.weak-name {
  font-weight: 600;
  color: #303133;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.weak-subject {
  color: #909399;
  font-size: 12px;
}
.weak-retest {
  margin-left: auto;
}
.progress-track {
  height: 8px;
  border-radius: 4px;
  background: #f0f2f5;
  overflow: hidden;
  margin-bottom: 6px;
}
.progress-fill {
  height: 100%;
  border-radius: 4px;
  background: #409eff;
  transition: width 0.3s ease;
}
.level-bg-weak {
  background: #f56c6c;
}
.level-bg-medium {
  background: #e6a23c;
}
.level-bg-good {
  background: #67c23a;
}
.level-bg-none {
  background: #c0c4cc;
}
.weak-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  color: #909399;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.review-numbers {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}
.review-num {
  text-align: center;
  min-width: 0;
}
.review-num-value {
  font-size: 20px;
  font-weight: 600;
  color: #303133;
  overflow-wrap: anywhere;
}
.review-num-label {
  color: #909399;
  font-size: 12px;
}
.review-progress {
  height: 10px;
  margin-bottom: 14px;
}
.danger-text {
  color: #f56c6c;
}
.success-text {
  color: #67c23a;
}
.review-list {
  list-style: none;
  margin: 0 0 14px;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.review-list li {
  display: flex;
  gap: 10px;
  font-size: 13px;
  line-height: 1.5;
}
.review-label {
  flex-shrink: 0;
  color: #909399;
  width: 108px;
}
.review-value {
  flex: 1;
  min-width: 0;
  color: #606266;
  overflow-wrap: anywhere;
}
.review-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

@media (max-width: 768px) {
  .stats-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 768px) {
  .stat-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  .stat-card {
    padding: 12px;
  }
  .stat-value {
    font-size: 22px;
  }
  .panel {
    padding: 12px;
  }
  .review-numbers {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  .review-label {
    width: 96px;
  }
  .weak-retest {
    margin-left: 0;
  }
}
</style>
