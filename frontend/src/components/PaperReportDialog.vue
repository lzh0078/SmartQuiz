<template>
  <el-dialog
    :model-value="modelValue"
    title="试卷反馈报告"
    class="paper-report-dialog"
    width="min(760px, 94vw)"
    top="6vh"
    @update:model-value="$emit('update:modelValue', $event)"
    @closed="onClosed"
  >
    <div v-loading="loading" class="report-body">
      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        :closable="false"
        class="report-alert"
      />

      <template v-else-if="report">
        <div class="report-head">
          <div class="report-head-main">
            <span class="report-date">{{ report.paperDate || '—' }}</span>
            <span class="report-subject">{{ report.subjectName || '综合卷' }}</span>
            <el-tag v-if="report.sourceLabel" size="small" type="info">{{ report.sourceLabel }}</el-tag>
          </div>
          <div class="report-summary">{{ report.summary }}</div>
        </div>

        <div class="stat-grid">
          <div class="stat-card">
            <div class="stat-num">{{ report.completion.answered }}/{{ report.completion.total }}</div>
            <div class="stat-label">已答 / 总题数</div>
          </div>
          <div class="stat-card">
            <div class="stat-num">{{ report.completion.unanswered }}</div>
            <div class="stat-label">未作答</div>
          </div>
          <div class="stat-card">
            <div class="stat-num">{{ report.completion.completionRateText }}</div>
            <div class="stat-label">完成率</div>
          </div>
          <template v-if="report.result">
            <div class="stat-card is-ok">
              <div class="stat-num">{{ report.result.correct }}</div>
              <div class="stat-label">答对</div>
            </div>
            <div class="stat-card is-bad">
              <div class="stat-num">{{ report.result.wrong }}</div>
              <div class="stat-label">答错</div>
            </div>
            <div class="stat-card">
              <div class="stat-num">{{ report.result.accuracyText }}</div>
              <div class="stat-label">正确率</div>
            </div>
          </template>
        </div>

        <!-- 答案锁定中：只展示完成情况，不展示对错/补习分析 -->
        <div v-if="!report.isUnlocked" class="locked-box">
          <el-alert
            type="warning"
            show-icon
            :closable="false"
            title="答案尚未解锁"
            :description="`${remainingLabel}。完整对错与补习建议将在答案解锁后显示。`"
          />
          <el-button size="small" :loading="loading" @click="load">刷新报告</el-button>
        </div>

        <template v-else>
          <div class="section-title">需要补习的部分</div>
          <div v-if="report.tutoring.length" class="tutoring-list">
            <div v-for="group in report.tutoring" :key="String(group.knowledge_point_id)" class="tutoring-item">
              <div class="tutoring-main">
                <span class="tutoring-name">{{ group.knowledge_point_name }}</span>
                <span class="tutoring-count">答错 {{ group.wrong_count }} 题</span>
              </div>
              <div class="tutoring-sub">对应题号：第 {{ group.question_numbers.join('、') }} 题</div>
            </div>
          </div>
          <el-alert
            v-else-if="report.result && report.result.wrong === 0 && report.result.answered > 0"
            type="success"
            show-icon
            :closable="false"
            title="本次没有答错的题目，无需补习，继续保持！"
          />
          <el-alert
            v-else
            type="info"
            show-icon
            :closable="false"
            title="本次暂无需要补习的内容。"
          />

          <div v-if="report.completion.unansweredNumbers.length" class="unanswered-note">
            未作答题目：第 {{ report.completion.unansweredNumbers.join('、') }} 题
          </div>

          <div class="section-title">逐题明细</div>
          <el-table :data="report.result?.items || []" size="small" border class="report-table">
            <el-table-column label="题号" width="60" align="center">
              <template #default="{ row }">{{ row.number }}</template>
            </el-table-column>
            <el-table-column label="结果" width="78" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="row.tagType">{{ row.resultLabel }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="知识点" min-width="130">
              <template #default="{ row }">
                {{ row.knowledgePointNames.length ? row.knowledgePointNames.join('、') : '—' }}
              </template>
            </el-table-column>
            <el-table-column label="你的作答" min-width="110">
              <template #default="{ row }">
                <MathText v-if="row.submitted" :text="formatAnswerText(row.user_answer)" inline />
                <span v-else class="muted">—</span>
              </template>
            </el-table-column>
            <el-table-column label="正确答案" min-width="110">
              <template #default="{ row }">
                <MathText :text="formatAnswerText(row.answer)" inline />
              </template>
            </el-table-column>
          </el-table>

          <!-- 6.9.64：窄屏下表格 5 列最小宽度 488px 超出视口会被裁切，改用逐题卡片列表 -->
          <div v-if="report.result?.items?.length" class="report-items-mobile">
            <div
              v-for="row in report.result.items"
              :key="row.number"
              class="report-item-card"
            >
              <div class="report-item-head">
                <span class="report-item-no">第 {{ row.number }} 题</span>
                <el-tag size="small" :type="row.tagType">{{ row.resultLabel }}</el-tag>
              </div>
              <div class="report-item-row">
                <span class="report-item-label">知识点</span>
                <span class="report-item-value">
                  {{ row.knowledgePointNames.length ? row.knowledgePointNames.join('、') : '—' }}
                </span>
              </div>
              <div class="report-item-row">
                <span class="report-item-label">你的作答</span>
                <span class="report-item-value">
                  <MathText v-if="row.submitted" :text="formatAnswerText(row.user_answer)" inline />
                  <span v-else class="muted">—</span>
                </span>
              </div>
              <div class="report-item-row">
                <span class="report-item-label">正确答案</span>
                <span class="report-item-value">
                  <MathText :text="formatAnswerText(row.answer)" inline />
                </span>
              </div>
            </div>
          </div>
        </template>
      </template>
    </div>

    <template #footer>
      <div class="report-footer">
        <el-button @click="go('/wrong-book')">去错题本</el-button>
        <el-button @click="go('/stats')">查看学习统计</el-button>
        <el-button type="primary" @click="close">关闭</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import MathText from './MathText.vue'
import { getPaperReport } from '../api/paper'
import { extractApiErrorMessage } from '../utils/apiError'
import { formatAnswerText } from '../utils/practice'
import { formatRemainingSeconds, normalizePaperReport } from '../utils/paperReport'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  paperId: { type: [Number, String], default: null },
})
const emit = defineEmits(['update:modelValue'])

const router = useRouter()
const loading = ref(false)
const errorMessage = ref('')
const report = ref(null)
const nowTs = ref(Date.now())
const deadlineTs = ref(0)
let tickTimer = null

const remainingSeconds = computed(() => {
  if (!report.value || report.value.isUnlocked) return 0
  if (deadlineTs.value) return Math.max(0, Math.ceil((deadlineTs.value - nowTs.value) / 1000))
  return report.value.remainingSeconds
})

const remainingLabel = computed(() => {
  if (report.value?.isUnlocked) return '答案已解锁'
  const value = remainingSeconds.value
  if (typeof value === 'number' && value <= 0 && deadlineTs.value) {
    return '已到解锁时间，请点「刷新报告」'
  }
  return formatRemainingSeconds(value)
})

function stopTimer() {
  if (tickTimer) {
    clearInterval(tickTimer)
    tickTimer = null
  }
}

function startTimer() {
  stopTimer()
  nowTs.value = Date.now()
  tickTimer = setInterval(() => {
    nowTs.value = Date.now()
  }, 1000)
}

async function load() {
  if (!props.paperId) return
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await getPaperReport(props.paperId)
    report.value = normalizePaperReport(data)
    if (!report.value.isUnlocked && typeof report.value.remainingSeconds === 'number' && report.value.remainingSeconds > 0) {
      deadlineTs.value = Date.now() + report.value.remainingSeconds * 1000
      startTimer()
    } else {
      deadlineTs.value = 0
      stopTimer()
    }
  } catch (error) {
    report.value = null
    errorMessage.value = extractApiErrorMessage(error, '加载反馈报告失败')
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.modelValue, props.paperId],
  ([open]) => {
    if (open) load()
    else stopTimer()
  },
  { immediate: true },
)

function close() {
  emit('update:modelValue', false)
}

function onClosed() {
  stopTimer()
}

function go(path) {
  close()
  router.push(path)
}

onBeforeUnmount(stopTimer)
</script>

<style>
.paper-report-dialog.el-dialog {
  max-width: calc(100vw - 24px);
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  max-height: 92vh;
  overflow: hidden;
}
/* 6.9.64：4vh 外边距只在桌面端生效（窄屏由全局 mobile.css 全屏铺满，不再被 4vh 顶出底部按钮） */
@media (min-width: 769px) {
  .paper-report-dialog.el-dialog {
    margin: 4vh auto 0 !important;
  }
}
@media (max-width: 768px) {
  .paper-report-dialog.el-dialog {
    margin: 0 !important;
    max-height: 100dvh !important;
    border-radius: 0 !important;
  }
  .paper-report-dialog .el-dialog__footer {
    padding-bottom: calc(12px + env(safe-area-inset-bottom, 0px));
  }
}
.paper-report-dialog .el-dialog__body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 20px;
}
</style>

<style scoped>
.report-body {
  min-height: 120px;
}
.report-alert {
  margin-bottom: 12px;
}
.report-head {
  margin-bottom: 14px;
}
.report-head-main {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.report-date {
  font-size: 18px;
  font-weight: 600;
  color: #303133;
}
.report-subject {
  font-size: 16px;
  font-weight: 600;
  color: #409eff;
}
.report-summary {
  margin-top: 6px;
  font-size: 14px;
  line-height: 1.7;
  color: #606266;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 16px;
}
.stat-card {
  padding: 10px 6px;
  text-align: center;
  background: #f5f7fa;
  border-radius: 6px;
}
.stat-num {
  font-size: 18px;
  font-weight: 700;
  color: #303133;
  font-variant-numeric: tabular-nums;
}
.stat-card.is-ok .stat-num { color: #67c23a; }
.stat-card.is-bad .stat-num { color: #f56c6c; }
.stat-label {
  margin-top: 2px;
  font-size: 12px;
  color: #909399;
}
.locked-box {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.locked-box .el-alert {
  flex: 1 1 260px;
}
.section-title {
  margin: 18px 0 10px;
  padding-left: 8px;
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  border-left: 3px solid #409eff;
  line-height: 1.4;
}
.tutoring-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tutoring-item {
  padding: 10px 12px;
  background: #fdf6ec;
  border: 1px solid #faecd8;
  border-radius: 6px;
}
.tutoring-main {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.tutoring-name {
  font-size: 15px;
  font-weight: 600;
  color: #b88230;
}
.tutoring-count {
  font-size: 13px;
  color: #e6a23c;
  font-weight: 600;
}
.tutoring-sub {
  margin-top: 4px;
  font-size: 13px;
  color: #606266;
}
.unanswered-note {
  margin-top: 10px;
  font-size: 13px;
  color: #909399;
}
.report-table {
  width: 100%;
}
.report-items-mobile {
  display: none;
}
.muted {
  color: #c0c4cc;
}
.report-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
}
@media (max-width: 768px) {
  /* 6.9.64：逐题明细改卡片列表（替代 5 列最小宽 488px 的表格，避免横向裁切）；
     统计网格 3 列，footer 按钮等宽铺满并可换行，兼容底部安全区 */
  .stat-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .report-table {
    display: none;
  }
  .report-items-mobile {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .report-item-card {
    padding: 10px 12px;
    background: #fff;
    border: 1px solid #ebeef5;
    border-radius: 8px;
  }
  .report-item-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 6px;
  }
  .report-item-no {
    font-size: 14px;
    font-weight: 600;
    color: #303133;
  }
  .report-item-row {
    display: flex;
    gap: 8px;
    padding: 2px 0;
    font-size: 13px;
    line-height: 1.7;
  }
  .report-item-label {
    flex: 0 0 60px;
    color: #909399;
  }
  .report-item-value {
    flex: 1 1 auto;
    min-width: 0;
    color: #606266;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  .report-footer {
    justify-content: stretch;
  }
  .report-footer :deep(.el-button) {
    flex: 1 1 0;
    min-width: 0;
    min-height: 40px;
    margin-left: 0 !important;
  }
}
</style>
