<template>
  <div class="practice-page">
    <div class="page-header">
      <h2 class="page-title">专项练习</h2>
      <el-button :loading="recordsLoading" @click="loadRecords">刷新记录</el-button>
    </div>

    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      class="error-alert"
      @close="errorMessage = ''"
    />

    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header">
          <span class="card-title">选择题目范围</span>
          <span class="card-tip">练习卷逐题作答，提交后立即显示对错与解析</span>
        </div>
      </template>

      <el-form :inline="true" class="filter-form" @submit.prevent>
        <el-form-item label="学科">
          <el-select
            v-model="filters.subject"
            placeholder="全部学科"
            clearable
            style="width: 160px"
            @change="onSubjectChange"
          >
            <el-option v-for="s in subjects" :key="s.id" :label="s.name" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="知识点">
          <el-select
            v-model="filters.knowledgePoint"
            placeholder="全部知识点"
            clearable
            filterable
            style="width: 180px"
            @change="reloadCandidates"
          >
            <el-option v-for="k in filteredKnowledgePoints" :key="k.id" :label="k.name" :value="k.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="题型">
          <el-select
            v-model="filters.questionType"
            placeholder="全部题型"
            clearable
            style="width: 130px"
            @change="reloadCandidates"
          >
            <el-option v-for="t in QUESTION_TYPE_OPTIONS" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="难度">
          <el-select
            v-model="filters.difficulty"
            placeholder="不限"
            clearable
            style="width: 110px"
            @change="reloadCandidates"
          >
            <el-option label="简单" :value="1" />
            <el-option label="中等" :value="2" />
            <el-option label="困难" :value="3" />
          </el-select>
        </el-form-item>
        <el-form-item label="关键词">
          <el-input
            v-model="filters.search"
            placeholder="题干关键词"
            clearable
            style="width: 170px"
            @keyup.enter="reloadCandidates"
            @clear="reloadCandidates"
          />
        </el-form-item>
        <el-form-item label="题量">
          <el-input-number v-model="limit" :min="1" :max="PRACTICE_MAX_LIMIT" :step="1" style="width: 120px" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="creatingFilter" @click="createByFilter">
            随机抽题组卷
          </el-button>
        </el-form-item>
      </el-form>

      <div class="manual-bar">
        <span class="manual-tip">
          或从下方筛选结果中勾选题目自行组卷（最多 {{ PRACTICE_MAX_LIMIT }} 道，已选 {{ selectedIds.length }} 道）
        </span>
        <div class="manual-actions">
          <el-button size="small" :disabled="!selectedIds.length" @click="clearSelection">清空已选</el-button>
          <el-button
            type="success"
            :disabled="!selectedIds.length"
            :loading="creatingManual"
            @click="createByManual"
          >
            用已选题目组卷（{{ selectedIds.length }}）
          </el-button>
        </div>
      </div>

      <el-table
        ref="candidateTableRef"
        v-loading="candidatesLoading"
        :data="candidates"
        row-key="id"
        class="candidate-table"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="46" :reserve-selection="true" />
        <el-table-column label="题干" min-width="320">
          <template #default="{ row }">
            <div class="stem-cell">
              <MathText :text="row.content" inline />
            </div>
          </template>
        </el-table-column>
        <el-table-column label="题型" width="90">
          <template #default="{ row }">{{ questionTypeLabel(row.question_type) }}</template>
        </el-table-column>
        <el-table-column label="难度" width="80">
          <template #default="{ row }">{{ difficultyText(row.difficulty) }}</template>
        </el-table-column>
        <el-table-column label="知识点" width="150">
          <template #default="{ row }">{{ kpNames(row.knowledge_points) }}</template>
        </el-table-column>
      </el-table>

      <div class="pager-row">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50]"
          :total="total"
          layout="total, sizes, prev, pager, next"
          background
          small
          @current-change="loadCandidates"
          @size-change="onSizeChange"
        />
      </div>
    </el-card>

    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header">
          <span class="card-title">我的练习记录</span>
          <span class="card-tip">练习作答计入错题本与掌握度</span>
        </div>
      </template>
      <el-empty v-if="!records.length && !recordsLoading" description="还没有练习记录，先组一份练习卷吧" />
      <el-table v-else v-loading="recordsLoading" :data="records" class="record-table">
        <el-table-column label="生成时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="学科" width="120">
          <template #default="{ row }">{{ row.subject_name || '跨学科' }}</template>
        </el-table-column>
        <el-table-column label="题量" width="80" prop="question_count" />
        <el-table-column label="作答进度" width="110">
          <template #default="{ row }">{{ row.answered_count }}/{{ row.question_count }}</template>
        </el-table-column>
        <el-table-column label="正确" width="80" prop="correct_count" />
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="practiceRecordStatus(row).type" size="small">
              {{ practiceRecordStatus(row).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button type="primary" link @click="openRecord(row)">
              {{ row.answered_count >= row.question_count && row.question_count ? '查看' : '继续练习' }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import MathText from '../components/MathText.vue'
import { getSubjects } from '../api/subject'
import { getKnowledgePoints } from '../api/knowledgePoint'
import {
  createPracticePaper,
  getPracticePapers,
  getPracticeQuestions,
} from '../api/practice'
import {
  PRACTICE_MAX_LIMIT,
  QUESTION_TYPE_OPTIONS,
  buildCandidateQuery,
  buildFilterPracticePayload,
  buildManualPracticePayload,
  difficultyText,
  normalizeLimit,
  practiceRecordStatus,
  questionTypeLabel,
} from '../utils/practice'
import { extractApiErrorMessage } from '../utils/apiError'

const router = useRouter()
const errorMessage = ref('')

const subjects = ref([])
const allKnowledgePoints = ref([])
const filters = reactive({
  subject: null,
  knowledgePoint: null,
  questionType: '',
  difficulty: null,
  search: '',
})
const limit = ref(10)

const candidates = ref([])
const candidatesLoading = ref(false)
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const selectedIds = ref([])
const candidateTableRef = ref(null)

const creatingFilter = ref(false)
const creatingManual = ref(false)

const records = ref([])
const recordsLoading = ref(false)

const filteredKnowledgePoints = computed(() => {
  if (!filters.subject) return allKnowledgePoints.value
  return allKnowledgePoints.value.filter((k) => k.subject === filters.subject)
})

const kpMap = computed(() => new Map(allKnowledgePoints.value.map((k) => [k.id, k.name])))

function kpNames(ids) {
  if (!Array.isArray(ids) || !ids.length) return '未分类'
  return ids.map((id) => kpMap.value.get(id) || `知识点${id}`).join('、')
}

function formatTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function loadMeta() {
  try {
    const [subjectRes, kpRes] = await Promise.all([getSubjects(), getKnowledgePoints()])
    subjects.value = subjectRes || []
    allKnowledgePoints.value = kpRes || []
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载学科/知识点失败')
  }
}

async function loadCandidates() {
  candidatesLoading.value = true
  try {
    const res = await getPracticeQuestions(buildCandidateQuery(filters, page.value, pageSize.value))
    candidates.value = res.results || []
    total.value = res.count || 0
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载题目列表失败')
  } finally {
    candidatesLoading.value = false
  }
}

function reloadCandidates() {
  page.value = 1
  loadCandidates()
}

function onSubjectChange() {
  // 学科变化后清空不属于该学科的知识点筛选，避免组合出空结果
  if (filters.knowledgePoint) {
    const stillValid = filteredKnowledgePoints.value.some((k) => k.id === filters.knowledgePoint)
    if (!stillValid) filters.knowledgePoint = null
  }
  reloadCandidates()
}

function onSizeChange() {
  page.value = 1
  loadCandidates()
}

function onSelectionChange(rows) {
  selectedIds.value = rows.map((r) => r.id)
}

function clearSelection() {
  selectedIds.value = []
  candidateTableRef.value?.clearSelection?.()
}

function goPractice(paperId) {
  router.push({ name: 'PracticeRun', params: { id: paperId } })
}

async function createByFilter() {
  if (creatingFilter.value) return
  const normalized = normalizeLimit(limit.value)
  if (normalized === null) {
    ElMessage.warning(`题量须为 1-${PRACTICE_MAX_LIMIT} 的整数`)
    return
  }
  creatingFilter.value = true
  errorMessage.value = ''
  try {
    const res = await createPracticePaper(buildFilterPracticePayload(filters, normalized))
    const paper = res?.paper
    if (!paper?.id) throw new Error('练习卷生成失败')
    ElMessage.success(`已生成练习卷（${paper.question_count} 道）`)
    goPractice(paper.id)
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '生成练习卷失败')
    ElMessage.error(errorMessage.value)
  } finally {
    creatingFilter.value = false
  }
}

async function createByManual() {
  if (creatingManual.value) return
  if (!selectedIds.value.length) {
    ElMessage.warning('请先勾选题目')
    return
  }
  creatingManual.value = true
  errorMessage.value = ''
  try {
    const res = await createPracticePaper(buildManualPracticePayload(selectedIds.value))
    const paper = res?.paper
    if (!paper?.id) throw new Error('练习卷生成失败')
    ElMessage.success(`已用所选题目生成练习卷（${paper.question_count} 道）`)
    goPractice(paper.id)
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '生成练习卷失败')
    ElMessage.error(errorMessage.value)
  } finally {
    creatingManual.value = false
  }
}

async function loadRecords() {
  recordsLoading.value = true
  try {
    const res = await getPracticePapers({ limit: 20 })
    records.value = res.results || []
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载练习记录失败')
  } finally {
    recordsLoading.value = false
  }
}

function openRecord(row) {
  goPractice(row.id)
}

onMounted(async () => {
  await loadMeta()
  await Promise.all([loadCandidates(), loadRecords()])
})
</script>

<style scoped>
.practice-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.page-title {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
}
.section-card {
  border-radius: 10px;
}
.card-header {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.card-title {
  font-weight: 600;
  font-size: 15px;
}
.card-tip {
  color: #909399;
  font-size: 12px;
}
.filter-form {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 0;
}
.manual-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin: 4px 0 10px;
}
.manual-tip {
  color: #606266;
  font-size: 13px;
}
.manual-actions {
  display: flex;
  gap: 8px;
}
.stem-cell {
  line-height: 1.8;
  word-break: break-word;
}
.pager-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
@media (max-width: 768px) {
  .pager-row {
    justify-content: center;
  }
}
</style>
