<template>
  <div class="practice-run">
    <div class="run-topbar">
      <el-button text @click="goBack">← 返回专项练习</el-button>
      <template v-if="paper">
        <div class="progress-text">第 {{ currentIndex + 1 }} / {{ items.length }} 题</div>
        <div class="progress-bar">
          <el-progress :percentage="progressPercent" :stroke-width="8" :show-text="false" />
        </div>
        <el-button size="small" @click="showSummary = true">查看成绩</el-button>
      </template>
    </div>

    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      class="error-alert"
    />

    <div v-if="loading" class="loading-wrap">
      <el-skeleton :rows="6" animated />
    </div>

    <template v-else-if="paper && currentItem">
      <!-- 答题区 -->
      <el-card v-if="!showSummary" shadow="never" class="question-card">
        <div class="q-head">
          <el-tag size="small" type="info">{{ questionTypeLabel(currentType) }}</el-tag>
          <span class="q-index">第 {{ currentIndex + 1 }} 题</span>
          <el-tag v-if="isGraded" size="small" :type="currentResult.is_correct ? 'success' : 'danger'">
            {{ currentResult.is_correct ? '已答对' : '已答错' }}
          </el-tag>
          <!-- 6.9.56 题目一键复制 -->
          <el-button
            text
            type="primary"
            size="small"
            :icon="DocumentCopy"
            class="q-copy-btn"
            @click="copyCurrent"
          >复制题目</el-button>
        </div>

        <div class="q-stem">
          <MathText :text="currentSnapshot.content || ''" />
        </div>

        <!-- 选择题：线上选项 -->
        <div v-if="hasOptions" class="options">
          <button
            v-for="opt in options"
            :key="opt.label"
            type="button"
            class="option-item"
            :class="optionClass(opt.label)"
            :disabled="isGraded"
            @click="selectOption(opt.label)"
          >
            <span class="option-label">{{ opt.label }}.</span>
            <span class="option-content"><MathText :text="opt.content || ''" inline /></span>
            <el-icon v-if="isGraded && isCorrectOption(opt.label)" class="mark-correct"><CircleCheckFilled /></el-icon>
            <el-icon v-else-if="isGraded && isSelectedOption(opt.label)" class="mark-wrong"><CircleCloseFilled /></el-icon>
          </button>
        </div>

        <!-- 填空题 / 解答题：自评对错 -->
        <div v-else class="self-judge">
          <p class="self-tip">本题为{{ questionTypeLabel(currentType) }}，无需填写答案。请先自行判断是否答对，提交后即可查看正确答案与解析。</p>
          <div class="self-buttons">
            <el-button
              :type="currentSelfJudge === true ? 'success' : 'default'"
              :plain="currentSelfJudge !== true"
              :disabled="isGraded"
              @click="setSelfJudge(true)"
            >
              我答对了
            </el-button>
            <el-button
              :type="currentSelfJudge === false ? 'danger' : 'default'"
              :plain="currentSelfJudge !== false"
              :disabled="isGraded"
              @click="setSelfJudge(false)"
            >
              我答错了
            </el-button>
          </div>
        </div>

        <!-- 未作答：提交本题 -->
        <div v-if="!isGraded" class="submit-row">
          <el-button type="primary" size="large" :loading="submitting" :disabled="!canSubmit" @click="submitCurrent">
            提交本题
          </el-button>
        </div>

        <!-- 已作答：即时反馈 -->
        <div v-else class="result-panel" :class="currentResult.is_correct ? 'is-ok' : 'is-bad'">
          <div class="result-head">
            {{ currentResult.is_correct ? '回答正确' : '回答错误' }}
          </div>
          <div class="result-row">
            <span class="row-label">你的作答</span>
            <span class="row-value">{{ formatAnswerText(currentResult.user_answer) }}</span>
          </div>
          <div class="result-row">
            <span class="row-label">正确答案</span>
            <span class="row-value">
              <MathText
                v-if="currentType === 'fill' || currentType === 'short_answer'"
                :text="formatAnswerText(currentResult.correct_answer)"
                inline
              />
              <template v-else>{{ formatAnswerText(currentResult.correct_answer) }}</template>
            </span>
          </div>
          <div class="result-row result-explanation">
            <span class="row-label">解析</span>
            <span class="row-value">
              <MathText v-if="currentResult.explanation" :text="currentResult.explanation" />
              <span v-else class="muted">暂无解析</span>
            </span>
          </div>
          <div class="result-foot">
            <el-button text type="primary" size="small" @click="reportVisible = true">题目有误？报错</el-button>
          </div>
        </div>

        <div class="nav-row">
          <el-button :disabled="currentIndex === 0" @click="prev">上一题</el-button>
          <el-button v-if="currentIndex < items.length - 1" type="primary" plain @click="next">
            下一题
          </el-button>
          <el-button v-else type="success" @click="showSummary = true">查看成绩</el-button>
        </div>
      </el-card>

      <!-- 成绩汇总 -->
      <el-card v-else shadow="never" class="summary-card">
        <div class="summary-head">
          <h3>练习完成情况</h3>
          <div class="summary-tags">
            <el-tag type="info">共 {{ items.length }} 题</el-tag>
            <el-tag type="success">答对 {{ summary.correctCount }}</el-tag>
            <el-tag type="danger">答错 {{ summary.wrongCount }}</el-tag>
            <el-tag v-if="summary.unansweredCount" type="warning">未作答 {{ summary.unansweredCount }}</el-tag>
          </div>
        </div>

        <div class="summary-actions">
          <el-button @click="goBack">返回专项练习</el-button>
          <el-button :disabled="!summary.answeredCount" @click="showSummary = false">继续作答</el-button>
          <el-button
            v-if="summary.wrongIds.length"
            type="primary"
            :loading="retrying"
            @click="retryWrong"
          >
            错题再练一遍（{{ summary.wrongIds.length }}）
          </el-button>
        </div>

        <div v-if="summary.wrongItems.length" class="wrong-list">
          <h4>错题回顾</h4>
          <div v-for="entry in summary.wrongItems" :key="entry.question_id" class="wrong-item">
            <div class="wrong-title">
              <span class="wrong-no">第 {{ entry.order + 1 }} 题</span>
              <el-tag size="small" type="info">{{ questionTypeLabel(entry.type) }}</el-tag>
              <el-button text type="primary" size="small" @click="jumpTo(entry.index)">回到该题</el-button>
            </div>
            <div class="wrong-stem"><MathText :text="entry.content" /></div>
            <div class="wrong-answer">
              正确答案：<MathText :text="formatAnswerText(entry.correctAnswer)" inline />
            </div>
          </div>
        </div>
        <el-empty v-else-if="summary.answeredCount" description="全部答对，太棒了！" />
      </el-card>
    </template>

    <ReportDialog v-model="reportVisible" :question-id="currentQid" />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { DocumentCopy } from '@element-plus/icons-vue'
import MathText from '../components/MathText.vue'
import ReportDialog from '../components/ReportDialog.vue'
import { getPaper, getPaperAnswers } from '../api/paper'
import { createPracticePaper, gradePracticeAnswer } from '../api/practice'
import {
  buildAnswerPayload,
  formatAnswerText,
  questionTypeLabel,
  restoreSelection,
} from '../utils/practice'
import { formatQuestionText, copyTextToClipboard } from '../utils/questionCopy'
import { extractApiErrorMessage } from '../utils/apiError'

const route = useRoute()
const router = useRouter()

const loading = ref(false)
const errorMessage = ref('')
const paper = ref(null)
const items = ref([])
const currentIndex = ref(0)
const showSummary = ref(false)

const selections = reactive({}) // qid -> string | string[]
const selfJudgments = reactive({}) // qid -> boolean
const results = reactive({}) // qid -> { is_correct, correct_answer, explanation, question_type, user_answer }
const submitting = ref(false)
const retrying = ref(false)
const reportVisible = ref(false)

const currentItem = computed(() => items.value[currentIndex.value] || null)
const currentQid = computed(() => currentItem.value?.question_id ?? null)
const currentSnapshot = computed(() => currentItem.value?.snapshot || {})
const currentType = computed(() => currentSnapshot.value.question_type || '')
const options = computed(() => {
  const list = Array.isArray(currentSnapshot.value.options) ? [...currentSnapshot.value.options] : []
  return list.sort((a, b) => (a.sort_order || 0) - (b.sort_order || 0))
})
const hasOptions = computed(() => options.value.length > 0)
const currentResult = computed(() => (currentQid.value ? results[currentQid.value] : null))
const isGraded = computed(() => !!currentResult.value)
const currentSelfJudge = computed(() =>
  currentQid.value !== null && typeof selfJudgments[currentQid.value] === 'boolean'
    ? selfJudgments[currentQid.value]
    : null,
)

const canSubmit = computed(() => {
  if (!currentQid.value || isGraded.value) return false
  const payload = buildAnswerPayload(currentType.value, {
    selected: selections[currentQid.value],
    selfCorrect: selfJudgments[currentQid.value],
  })
  return payload !== null
})

const progressPercent = computed(() => {
  if (!items.value.length) return 0
  const answered = items.value.filter((it) => results[it.question_id]).length
  return Math.round((answered / items.value.length) * 100)
})

const summary = computed(() => {
  const list = items.value.map((it, index) => ({ item: it, index }))
  const answered = list.filter(({ item }) => results[item.question_id])
  const wrong = answered.filter(({ item }) => !results[item.question_id].is_correct)
  return {
    answeredCount: answered.length,
    correctCount: answered.length - wrong.length,
    wrongCount: wrong.length,
    unansweredCount: items.value.length - answered.length,
    wrongIds: wrong.map(({ item }) => item.question_id),
    wrongItems: wrong.map(({ item, index }) => ({
      index,
      question_id: item.question_id,
      order: item.order || index,
      type: item.snapshot?.question_type || '',
      content: item.snapshot?.content || '',
      correctAnswer: results[item.question_id].correct_answer,
    })),
  }
})

function isCorrectOption(label) {
  const ans = currentResult.value?.correct_answer
  return !!(ans && typeof ans === 'object' && ans[label] === true)
}

function isSelectedOption(label) {
  const selected = selections[currentQid.value]
  if (Array.isArray(selected)) return selected.includes(label)
  return selected === label
}

function optionClass(label) {
  const cls = []
  if (!isGraded.value) {
    if (isSelectedOption(label)) cls.push('is-selected')
    return cls
  }
  if (isCorrectOption(label)) cls.push('is-correct')
  if (isSelectedOption(label) && !isCorrectOption(label)) cls.push('is-wrong')
  return cls
}

function selectOption(label) {
  if (isGraded.value) return
  const qid = currentQid.value
  if (!qid) return
  if (currentType.value === 'multiple') {
    const current = Array.isArray(selections[qid]) ? [...selections[qid]] : []
    const idx = current.indexOf(label)
    if (idx >= 0) current.splice(idx, 1)
    else current.push(label)
    selections[qid] = current.sort()
  } else {
    selections[qid] = label
  }
}

function setSelfJudge(value) {
  if (isGraded.value) return
  const qid = currentQid.value
  if (qid) selfJudgments[qid] = value
}

function applyRestoredAnswers(res) {
  if (!res || !Array.isArray(res.items)) return
  const itemMap = new Map((paper.value?.items || []).map((it) => [it.question_id, it]))
  for (const entry of res.items) {
    const qid = entry.question_id
    const item = itemMap.get(qid)
    if (!item) continue
    const type = item.snapshot?.question_type || ''
    const state = restoreSelection(type, entry.user_answer)
    if (type === 'multiple') selections[qid] = state.selected
    else if (type === 'single' || type === 'judgment') selections[qid] = state.selected
    else if (state.selfCorrect !== null) selfJudgments[qid] = state.selfCorrect
    if (entry.submitted === true) {
      results[qid] = {
        is_correct: entry.is_correct === true,
        correct_answer: entry.answer || {},
        explanation: entry.explanation || '',
        question_type: type,
        user_answer: entry.user_answer || {},
      }
    }
  }
  // 自动定位到第一道未作答的题（全部完成则停在最后一题并直接显示成绩）
  const firstUnanswered = (paper.value?.items || []).findIndex((it) => !results[it.question_id])
  if (firstUnanswered === -1) {
    currentIndex.value = Math.max(0, (paper.value?.items || []).length - 1)
    showSummary.value = true
  } else {
    currentIndex.value = firstUnanswered
  }
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const paperRes = await getPaper(route.params.id)
    const sorted = [...(paperRes.items || [])].sort((a, b) => (a.order || 0) - (b.order || 0))
    if (!sorted.length) throw new Error('该练习卷没有题目')
    paper.value = { ...paperRes, items: sorted }
    items.value = sorted
    for (const it of sorted) {
      if (it.snapshot?.question_type === 'multiple') selections[it.question_id] = []
      else if (it.snapshot?.question_type) selections[it.question_id] = ''
    }
    try {
      const ansRes = await getPaperAnswers(route.params.id)
      applyRestoredAnswers(ansRes)
    } catch (err) {
      // 解锁异常不阻塞做题：仍可逐题提交并即时看到反馈
      if (err?.response?.status !== 409) {
        errorMessage.value = extractApiErrorMessage(err, '加载已作答记录失败')
      }
    }
  } catch (error) {
    if (error?.response?.status === 404) {
      errorMessage.value = '练习卷不存在，或你没有查看权限'
    } else {
      errorMessage.value = extractApiErrorMessage(error, '加载练习卷失败')
    }
  } finally {
    loading.value = false
  }
}

async function submitCurrent() {
  if (submitting.value || !currentQid.value || isGraded.value) return
  const qid = currentQid.value
  const answer = buildAnswerPayload(currentType.value, {
    selected: selections[qid],
    selfCorrect: selfJudgments[qid],
  })
  if (!answer) {
    ElMessage.warning('请先作答再提交')
    return
  }
  submitting.value = true
  try {
    const res = await gradePracticeAnswer(route.params.id, qid, answer)
    results[qid] = {
      is_correct: res.is_correct === true,
      correct_answer: res.correct_answer || {},
      explanation: res.explanation || '',
      question_type: res.question_type || currentType.value,
      user_answer: res.user_answer || answer,
    }
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '提交失败，请重试'))
  } finally {
    submitting.value = false
  }
}

function prev() {
  if (currentIndex.value > 0) currentIndex.value -= 1
}

function next() {
  if (currentIndex.value < items.value.length - 1) currentIndex.value += 1
}

async function copyCurrent() {
  const text = formatQuestionText({ snapshot: currentSnapshot.value }, { number: currentIndex.value + 1 })
  if (!text) {
    ElMessage.warning('没有可复制的题目内容')
    return
  }
  const copied = await copyTextToClipboard(text)
  if (copied) ElMessage.success('已复制题目')
  else ElMessage.error('复制失败，请手动选择文本复制')
}

function jumpTo(index) {
  if (index >= 0 && index < items.value.length) {
    currentIndex.value = index
    showSummary.value = false
  }
}

async function retryWrong() {
  if (retrying.value || !summary.value.wrongIds.length) return
  retrying.value = true
  try {
    const res = await createPracticePaper({ question_ids: summary.value.wrongIds })
    const newPaper = res?.paper
    if (!newPaper?.id) throw new Error('生成失败')
    ElMessage.success(`已生成错题练习卷（${newPaper.question_count} 道）`)
    router.replace({ name: 'PracticeRun', params: { id: newPaper.id } })
    // 同一路由组件复用，手动重载
    resetForNewPaper()
    await load()
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '错题再练组卷失败'))
  } finally {
    retrying.value = false
  }
}

function resetForNewPaper() {
  paper.value = null
  items.value = []
  currentIndex.value = 0
  showSummary.value = false
  for (const key of Object.keys(selections)) delete selections[key]
  for (const key of Object.keys(selfJudgments)) delete selfJudgments[key]
  for (const key of Object.keys(results)) delete results[key]
}

function goBack() {
  router.push({ name: 'Practice' })
}

onMounted(load)
</script>

<style scoped>
.practice-run {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.run-topbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.progress-text {
  font-size: 13px;
  color: #606266;
  white-space: nowrap;
}
.progress-bar {
  flex: 1;
  min-width: 120px;
}
.loading-wrap {
  padding: 12px 0;
}
.question-card {
  border-radius: 10px;
}
.q-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.q-copy-btn {
  margin-left: auto;
}
.q-index {
  font-weight: 600;
  color: #303133;
}
.q-stem {
  font-size: 16px;
  line-height: 2;
  color: #303133;
  margin-bottom: 16px;
  word-break: break-word;
}
.options {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.option-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  padding: 10px 12px;
  text-align: left;
  border: 1px solid #dcdfe6;
  border-radius: 8px;
  background: #fff;
  color: #303133;
  font-size: 15px;
  line-height: 1.8;
  cursor: pointer;
  transition: border-color 0.15s, background-color 0.15s;
}
.option-item:hover:not(:disabled) {
  border-color: #409eff;
  background: #f5f9ff;
}
.option-item:disabled {
  cursor: default;
}
.option-item.is-selected {
  border-color: #409eff;
  background: #ecf5ff;
}
.option-item.is-correct {
  border-color: #67c23a;
  background: #f0f9eb;
}
.option-item.is-wrong {
  border-color: #f56c6c;
  background: #fef0f0;
}
.option-label {
  flex: none;
  font-weight: 600;
}
.option-content {
  flex: 1;
  min-width: 0;
  word-break: break-word;
}
.option-item .el-icon {
  flex: none;
  margin-top: 4px;
  font-size: 18px;
}
.mark-correct {
  color: #67c23a;
}
.mark-wrong {
  color: #f56c6c;
}
.self-judge {
  margin-bottom: 14px;
}
.self-tip {
  margin: 0 0 10px;
  color: #606266;
  font-size: 14px;
  line-height: 1.8;
}
.self-buttons {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
.submit-row {
  margin-top: 16px;
  display: flex;
  justify-content: center;
}
.result-panel {
  margin-top: 16px;
  padding: 12px 14px;
  border-radius: 8px;
  border: 1px solid #e4e7ed;
  background: #fafafa;
}
.result-panel.is-ok {
  border-color: #c2e7b0;
  background: #f0f9eb;
}
.result-panel.is-bad {
  border-color: #fbc4c4;
  background: #fef0f0;
}
.result-head {
  font-weight: 600;
  font-size: 16px;
  margin-bottom: 8px;
}
.result-panel.is-ok .result-head {
  color: #529b2e;
}
.result-panel.is-bad .result-head {
  color: #c45656;
}
.result-row {
  display: flex;
  gap: 8px;
  font-size: 14px;
  line-height: 1.9;
  color: #303133;
  word-break: break-word;
}
.row-label {
  flex: none;
  color: #909399;
}
.row-value {
  flex: 1;
  min-width: 0;
}
.result-explanation {
  margin-top: 4px;
}
.muted {
  color: #909399;
}
.result-foot {
  margin-top: 6px;
  display: flex;
  justify-content: flex-end;
}
.nav-row {
  margin-top: 18px;
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.summary-card {
  border-radius: 10px;
}
.summary-head h3 {
  margin: 0 0 10px;
  font-size: 18px;
}
.summary-tags {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.summary-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin: 14px 0;
}
.wrong-list h4 {
  margin: 10px 0;
  font-size: 15px;
}
.wrong-item {
  border-top: 1px solid #ebeef5;
  padding: 12px 0;
}
.wrong-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.wrong-no {
  font-weight: 600;
  color: #303133;
}
.wrong-stem {
  line-height: 1.9;
  color: #303133;
  word-break: break-word;
}
.wrong-answer {
  margin-top: 6px;
  font-size: 14px;
  color: #529b2e;
}
@media (max-width: 768px) {
  .q-stem {
    font-size: 15px;
  }
  .nav-row .el-button {
    flex: 1;
  }
}
</style>
