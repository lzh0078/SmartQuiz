<template>
  <div class="page-container">
    <el-card>
      <template #header>
        <div class="header-row">
          <span class="page-title">题库管理</span>
          <div>
            <el-button type="primary" @click="handleCreate">新增题目</el-button>
            <el-button :loading="loading" @click="loadAll">刷新</el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="loginHint"
        title="写操作需先登录管理后台：/admin/"
        type="warning"
        show-icon
        :closable="false"
        class="hint-alert"
      />
      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        class="hint-alert"
        @close="errorMessage = ''"
      />

      <!-- 筛选区 -->
      <el-form :inline="true" class="filter-form" @submit.prevent>
        <el-form-item label="关键词">
          <el-input
            v-model="keyword"
            placeholder="搜索题干"
            clearable
            style="width: 200px"
            @input="onKeywordInput"
          />
        </el-form-item>
        <el-form-item label="学科">
          <el-select
            v-model="subjectFilter"
            placeholder="全部学科"
            clearable
            style="width: 160px"
            @change="onSubjectFilterChange"
          >
            <el-option
              v-for="s in subjects"
              :key="s.id"
              :label="s.name"
              :value="s.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="知识点">
          <el-select
            v-model="knowledgePointFilter"
            placeholder="全部知识点"
            clearable
            filterable
            style="width: 180px"
            @change="onFilterChange"
          >
            <el-option
              v-for="k in kpOptionsForFilter"
              :key="k.id"
              :label="k.name"
              :value="k.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="题型">
          <el-select
            v-model="typeFilter"
            placeholder="全部题型"
            clearable
            style="width: 140px"
            @change="onFilterChange"
          >
            <el-option
              v-for="t in typeOptions"
              :key="t.value"
              :label="t.label"
              :value="t.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="难度">
          <el-select
            v-model="difficultyFilter"
            placeholder="全部难度"
            clearable
            style="width: 130px"
            @change="onFilterChange"
          >
            <el-option
              v-for="d in difficultyOptions"
              :key="d.value"
              :label="d.label"
              :value="d.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button @click="resetFilters">重置筛选</el-button>
        </el-form-item>
      </el-form>

      <!-- 列表 -->
      <!-- 6.9.63 P3：首屏加载骨架屏（无数据时替代空表格闪烁） -->
      <ViewSkeleton v-if="loading && !questions.length" :rows="6" />
      <el-table
        v-else
        :data="questions"
        v-loading="loading"
        border
        stripe
        empty-text="暂无题目数据"
      >
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column label="题干" min-width="260" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="stem-cell" :title="row.content"><MathText :text="row.content" inline /></span>
          </template>
        </el-table-column>
        <el-table-column label="题型" width="110">
          <template #default="{ row }">{{ typeLabel(row.question_type) }}</template>
        </el-table-column>
        <el-table-column label="难度" width="90">
          <template #default="{ row }">{{ difficultyLabel(row.difficulty) }}</template>
        </el-table-column>
        <el-table-column label="学科" width="120">
          <template #default="{ row }">{{ subjectName(row.subject) }}</template>
        </el-table-column>
        <el-table-column label="知识点" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ knowledgePointNames(row.knowledge_points) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">{{ statusLabel(row.status) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button type="info" link @click="handleDetail(row)">详情</el-button>
            <el-button type="primary" link @click="handleEdit(row)">编辑</el-button>
            <el-button type="danger" link @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination-row">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :page-sizes="[5, 10, 20, 50]"
          layout="total, sizes, prev, pager, next, jumper"
          :total="total"
          background
          @current-change="loadQuestions"
          @size-change="onPageSizeChange"
        />
      </div>

      <!-- 详情弹窗 -->
      <el-dialog v-model="detailVisible" class="detail-dialog" title="题目详情" width="min(720px, 94vw)">
        <el-descriptions
          v-if="detailQuestion"
          :column="isNarrow ? 1 : 2"
          label-width="96px"
          label-align="right"
          border
        >
          <el-descriptions-item label="ID">{{ detailQuestion.id }}</el-descriptions-item>
          <el-descriptions-item label="学科">{{ subjectName(detailQuestion.subject) }}</el-descriptions-item>
          <el-descriptions-item label="题型">{{ typeLabel(detailQuestion.question_type) }}</el-descriptions-item>
          <el-descriptions-item label="难度">{{ difficultyLabel(detailQuestion.difficulty) }}</el-descriptions-item>
          <el-descriptions-item label="状态">{{ statusLabel(detailQuestion.status) }}</el-descriptions-item>
          <el-descriptions-item label="内容指纹">
            <span v-if="detailQuestion.content_hash" class="mono" :title="detailQuestion.content_hash">
              {{ shortHash(detailQuestion.content_hash) }}
            </span>
            <span v-else>（未生成）</span>
          </el-descriptions-item>
          <el-descriptions-item label="知识点" :span="2">{{ knowledgePointNames(detailQuestion.knowledge_points) || '（无）' }}</el-descriptions-item>
          <el-descriptions-item label="题干" :span="2">
            <div class="stem-with-report">
              <MathText :text="detailQuestion.content" />
              <el-tooltip
                :content="isAuthenticated ? '题目有问题？点此反馈' : '请先登录后再反馈'"
                placement="top"
              >
                <el-button
                  text
                  type="warning"
                  size="small"
                  :icon="Warning"
                  :disabled="!isAuthenticated"
                  class="report-btn"
                  @click="openReport(detailQuestion.id)"
                >报错</el-button>
              </el-tooltip>
            </div>
          </el-descriptions-item>
          <el-descriptions-item label="标准答案" :span="2"><MathText :text="formatAnswer(detailQuestion)" inline /></el-descriptions-item>
          <el-descriptions-item label="答案解析" :span="2">
            <MathText :text="cleanExplanation(detailQuestion.explanation) || '（无）'" inline />
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatTime(detailQuestion.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ formatTime(detailQuestion.updated_at) }}</el-descriptions-item>
        </el-descriptions>
        <div v-if="detailQuestion?.options?.length" class="detail-options">
          <div class="section-title">选项</div>
          <div
            v-for="opt in detailQuestion.options"
            :key="opt.id || opt.label"
            class="detail-option"
          >
            <strong>{{ opt.label }}.</strong> <MathText :text="opt.content" inline />
            <el-tag v-if="isCorrect(detailQuestion, opt.label)" type="success" size="small">正确</el-tag>
          </div>
        </div>
      </el-dialog>

      <!-- 6.9.18 题目报错弹窗 -->
      <ReportDialog v-model="reportVisible" :question-id="reportQuestionId" />

      <!-- 新增/编辑弹窗 -->
      <el-dialog
        v-model="dialogVisible"
        :title="dialogMode === 'create' ? '新增题目' : '编辑题目'"
        width="820px"
        @closed="resetForm"
      >
        <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
          <el-form-item label="学科" prop="subject">
            <el-select
              v-model="form.subject"
              placeholder="请选择学科"
              style="width: 100%"
              @change="onFormSubjectChange"
            >
              <el-option v-for="s in subjects" :key="s.id" :label="s.name" :value="s.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="题干" prop="content">
            <el-input v-model="form.content" type="textarea" :rows="3" placeholder="请输入题干" />
          </el-form-item>
          <el-form-item label="题型" prop="question_type">
            <el-select v-model="form.question_type" placeholder="请选择题型" @change="onTypeChange">
              <el-option v-for="t in typeOptions" :key="t.value" :label="t.label" :value="t.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="难度" prop="difficulty">
            <el-select v-model="form.difficulty">
              <el-option v-for="d in difficultyOptions" :key="d.value" :label="d.label" :value="d.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="状态">
            <el-select v-model="form.status">
              <el-option v-for="s in statusOptions" :key="s.value" :label="s.label" :value="s.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="知识点">
            <el-select
              v-model="form.knowledge_points"
              multiple
              filterable
              collapse-tags
              :disabled="!form.subject"
              placeholder="请选择同学科知识点"
              style="width: 100%"
            >
              <el-option
                v-for="k in kpOptionsForForm"
                :key="k.id"
                :label="k.name"
                :value="k.id"
              />
            </el-select>
          </el-form-item>

          <!-- 选择题选项编辑 -->
          <template v-if="isChoiceType">
            <el-form-item label="选项">
              <div class="option-editor">
                <div v-for="(opt, index) in form.options" :key="index" class="option-row">
                  <el-input
                    v-model="opt.label"
                    placeholder="标识"
                    maxlength="10"
                    style="width: 90px"
                  />
                  <el-input v-model="opt.content" placeholder="选项内容" class="option-content" />
                  <el-button type="danger" link @click="removeOption(index)">删除</el-button>
                </div>
                <el-button type="dashed" style="width: 100%; margin-top: 8px" @click="addOption">
                  新增选项
                </el-button>
              </div>
            </el-form-item>
            <el-form-item :label="form.question_type === 'multiple' ? '正确答案' : '正确答案'">
              <el-checkbox-group v-if="form.question_type === 'multiple'" v-model="form.answerLabels">
                <el-checkbox
                  v-for="opt in validOptions"
                  :key="opt.label"
                  :value="opt.label"
                  :label="opt.label"
                >
                  {{ opt.label }}
                </el-checkbox>
              </el-checkbox-group>
              <el-radio-group v-else v-model="form.correctLabel">
                <el-radio
                  v-for="opt in validOptions"
                  :key="opt.label"
                  :value="opt.label"
                  :label="opt.label"
                >
                  {{ opt.label }}
                </el-radio>
              </el-radio-group>
              <div class="form-tip">请选择一个或多个选项作为正确答案</div>
            </el-form-item>
          </template>

          <!-- 填空/简答答案 -->
          <el-form-item v-else label="参考答案">
            <el-input
              v-model="form.answerText"
              type="textarea"
              :rows="3"
              placeholder="请输入参考答案"
            />
          </el-form-item>

          <el-form-item label="解析">
            <el-input v-model="form.explanation" type="textarea" :rows="2" placeholder="题目解析（可选）" />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="dialogVisible = false" :disabled="submitting">取消</el-button>
          <el-button type="primary" :loading="submitting" @click="submitForm">保存</el-button>
        </template>
      </el-dialog>
    </el-card>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Warning } from '@element-plus/icons-vue'
import MathText from '../components/MathText.vue'
import ViewSkeleton from '../components/ViewSkeleton.vue'
import ReportDialog from '../components/ReportDialog.vue'
import { cleanExplanation, formatTime, shortHash } from '../utils/textClean.js'
import {
  buildQuestionListParams,
  normalizeQuestionPage,
  nextPageAfterDelete,
} from '../utils/questionBank.js'
import {
  getQuestions,
  getQuestion,
  createQuestion,
  updateQuestion,
  deleteQuestion,
} from '../api/question'
import { getSubjects } from '../api/subject'
import { getKnowledgePoints } from '../api/knowledgePoint'
import {
  extractApiErrorMessage,
  shouldRefreshAfterError,
  isAuthError,
} from '../utils/apiError'
import { useAuth } from '../stores/auth'

const { isAuthenticated } = useAuth()

const typeOptions = [
  { value: 'single', label: '单选题' },
  { value: 'multiple', label: '多选题' },
  { value: 'judgment', label: '判断题' },
  { value: 'fill', label: '填空题' },
  { value: 'short_answer', label: '简答题' },
]
const difficultyOptions = [
  { value: 1, label: '简单' },
  { value: 2, label: '中等' },
  { value: 3, label: '困难' },
]
const statusOptions = [
  { value: 'draft', label: '草稿' },
  { value: 'pending', label: '待审核' },
  { value: 'published', label: '已发布' },
  { value: 'disabled', label: '已停用' },
]

const questions = ref([])
const total = ref(0)
const subjects = ref([])
const allKnowledgePoints = ref([])
const loading = ref(false)
const errorMessage = ref('')
const loginHint = ref(false)

// 筛选
const keyword = ref('')
const subjectFilter = ref(null)
const knowledgePointFilter = ref(null)
const typeFilter = ref('')
const difficultyFilter = ref(null)
const page = ref(1)
const pageSize = ref(10)
let requestSeq = 0
let keywordTimer = null

// 弹窗
const detailVisible = ref(false)
// 窄屏（手机）下详情弹窗改为单列，避免两列各约 170px 把标签与公式挤变形
const isNarrow = ref(typeof window !== 'undefined' ? window.innerWidth < 720 : false)
function syncNarrow() {
  if (typeof window !== 'undefined') isNarrow.value = window.innerWidth < 720
}
const detailQuestion = ref(null)
// 6.9.18 报错弹窗
const reportVisible = ref(false)
const reportQuestionId = ref(null)
function openReport(qid) {
  if (!isAuthenticated.value) {
    ElMessage.warning('请先登录后再反馈')
    return
  }
  reportQuestionId.value = qid
  reportVisible.value = true
}
const dialogVisible = ref(false)
const dialogMode = ref('create')
const editingId = ref(null)
const submitting = ref(false)
const formRef = ref(null)

function emptyForm() {
  return {
    subject: null,
    content: '',
    question_type: 'single',
    difficulty: 2,
    status: 'draft',
    knowledge_points: [],
    options: [
      { label: 'A', content: '' },
      { label: 'B', content: '' },
    ],
    correctLabel: '',
    answerLabels: [],
    answerText: '',
    explanation: '',
  }
}
const form = ref(emptyForm())

const rules = {
  subject: [{ required: true, message: '请选择学科', trigger: 'change' }],
  content: [{ required: true, message: '请输入题干', trigger: 'blur' }],
  question_type: [{ required: true, message: '请选择题型', trigger: 'change' }],
  difficulty: [{ required: true, message: '请选择难度', trigger: 'change' }],
}

const subjectMap = computed(() => new Map(subjects.value.map((s) => [s.id, s.name])))
const kpMap = computed(() => new Map(allKnowledgePoints.value.map((k) => [k.id, k.name])))

const subjectName = (id) => subjectMap.value.get(id) || `学科 ${id}`
const knowledgePointNames = (ids) =>
  (ids || []).map((id) => kpMap.value.get(id) || `知识点 ${id}`).join('、')
const typeLabel = (value) =>
  typeOptions.find((t) => t.value === value)?.label || value || '—'
const difficultyLabel = (value) =>
  difficultyOptions.find((d) => d.value === value)?.label || value || '—'
const statusLabel = (value) =>
  statusOptions.find((s) => s.value === value)?.label || value || '—'

const isChoiceType = computed(() =>
  ['single', 'multiple', 'judgment'].includes(form.value.question_type),
)
const validOptions = computed(() =>
  form.value.options.filter((o) => String(o.label || '').trim()),
)
const kpOptionsForFilter = computed(() => {
  if (!subjectFilter.value) return allKnowledgePoints.value
  return allKnowledgePoints.value.filter((k) => k.subject === subjectFilter.value)
})
const kpOptionsForForm = computed(() => {
  if (!form.value.subject) return []
  return allKnowledgePoints.value.filter((k) => k.subject === form.value.subject)
})

// 6.9.62：筛选与分页全部交给服务端（GET /api/questions/?page=&page_size=&...），
// 页面只保存当前页数据与总数，避免一次拉全量 2695 题（约 0.86 MB / 1.27 s）。
function cancelKeywordTimer() {
  if (keywordTimer) {
    clearTimeout(keywordTimer)
    keywordTimer = null
  }
}

function onKeywordInput() {
  cancelKeywordTimer()
  keywordTimer = setTimeout(() => {
    keywordTimer = null
    page.value = 1
    loadQuestions()
  }, 300)
}

function onFilterChange() {
  cancelKeywordTimer()
  page.value = 1
  loadQuestions()
}

function onSubjectFilterChange() {
  knowledgePointFilter.value = null
  onFilterChange()
}

function onPageSizeChange() {
  cancelKeywordTimer()
  page.value = 1
  loadQuestions()
}

function resetFilters() {
  cancelKeywordTimer()
  keyword.value = ''
  subjectFilter.value = null
  knowledgePointFilter.value = null
  typeFilter.value = ''
  difficultyFilter.value = null
  page.value = 1
  loadQuestions()
}

async function loadQuestions() {
  const seq = ++requestSeq
  loading.value = true
  errorMessage.value = ''
  try {
    const params = buildQuestionListParams(
      {
        keyword: keyword.value,
        subject: subjectFilter.value,
        knowledgePoint: knowledgePointFilter.value,
        questionType: typeFilter.value,
        difficulty: difficultyFilter.value,
      },
      page.value,
      pageSize.value,
    )
    const res = await getQuestions(params)
    if (seq !== requestSeq) return
    const { items, total: count } = normalizeQuestionPage(res)
    questions.value = items
    total.value = count
  } catch (error) {
    if (seq !== requestSeq) return
    errorMessage.value = extractApiErrorMessage(error, '加载题库失败')
    if (isAuthError(error)) loginHint.value = true
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

async function loadMeta() {
  try {
    const [sList, kList] = await Promise.all([getSubjects(), getKnowledgePoints()])
    subjects.value = Array.isArray(sList) ? sList : []
    allKnowledgePoints.value = Array.isArray(kList) ? kList : []
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载题库基础数据失败')
    if (isAuthError(error)) loginHint.value = true
  }
}

async function loadAll() {
  cancelKeywordTimer()
  await Promise.all([loadMeta(), loadQuestions()])
}

function isCorrect(question, label) {
  const answer = question.answer || {}
  return answer[label] === true
}
function formatAnswer(question) {
  const answer = question.answer || {}
  const labels = Object.keys(answer).filter((k) => answer[k] === true)
  if (labels.length) return `正确选项：${labels.join('、')}`
  if (answer.text) return answer.text
  if (Array.isArray(answer)) return answer.join('、')
  return JSON.stringify(answer)
}

async function handleDetail(row) {
  try {
    detailQuestion.value = await getQuestion(row.id)
    detailVisible.value = true
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载题目详情失败')
    if (shouldRefreshAfterError(error)) await loadQuestions()
  }
}

function onTypeChange() {
  const type = form.value.question_type
  if (type === 'judgment') {
    form.value.options = [
      { label: 'A', content: '正确' },
      { label: 'B', content: '错误' },
    ]
  }
  form.value.correctLabel = ''
  form.value.answerLabels = []
  form.value.answerText = ''
}
function onFormSubjectChange() {
  form.value.knowledge_points = []
}
function addOption() {
  const used = new Set(form.value.options.map((o) => String(o.label || '').trim()))
  let code = 65
  while (used.has(String.fromCharCode(code))) code += 1
  form.value.options.push({ label: String.fromCharCode(code), content: '' })
}
function removeOption(index) {
  form.value.options.splice(index, 1)
}

function handleCreate() {
  dialogMode.value = 'create'
  editingId.value = null
  form.value = emptyForm()
  loginHint.value = false
  dialogVisible.value = true
}

async function handleEdit(row) {
  try {
    const q = await getQuestion(row.id)
    dialogMode.value = 'edit'
    editingId.value = q.id
    loginHint.value = false
    form.value = {
      subject: q.subject,
      content: q.content || '',
      question_type: q.question_type || 'single',
      difficulty: q.difficulty || 2,
      status: q.status || 'draft',
      knowledge_points: [...(q.knowledge_points || [])],
      options: (q.options || []).map((o) => ({
        label: o.label,
        content: o.content || '',
      })),
      correctLabel: '',
      answerLabels: [],
      answerText: '',
      explanation: q.explanation || '',
    }
    const answer = q.answer || {}
    if (['single', 'multiple', 'judgment'].includes(q.question_type)) {
      const correct = Object.keys(answer).filter((k) => answer[k] === true)
      if (q.question_type === 'multiple') {
        form.value.answerLabels = correct
      } else {
        form.value.correctLabel = correct[0] || ''
      }
    } else {
      form.value.answerText = answer.text || (Array.isArray(answer) ? answer.join('、') : '')
    }
    dialogVisible.value = true
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载题目失败')
    if (shouldRefreshAfterError(error)) await loadQuestions()
  }
}

function resetForm() {
  form.value = emptyForm()
  if (formRef.value) formRef.value.clearValidate()
}

function buildPayload() {
  const payload = {
    subject: form.value.subject,
    content: form.value.content.trim(),
    question_type: form.value.question_type,
    difficulty: form.value.difficulty,
    status: form.value.status,
    explanation: form.value.explanation,
    knowledge_points: [...form.value.knowledge_points],
    options: [],
    answer: {},
  }
  if (isChoiceType.value) {
    payload.options = form.value.options
      .filter((o) => String(o.label || '').trim())
      .map((o, index) => ({
        label: String(o.label).trim(),
        content: o.content || '',
        sort_order: index,
      }))
    const labels =
      form.value.question_type === 'multiple'
        ? form.value.answerLabels
        : form.value.correctLabel
          ? [form.value.correctLabel]
          : []
    payload.answer = {}
    for (const label of labels) payload.answer[label] = true
  } else {
    payload.options = []
    payload.answer = { text: form.value.answerText.trim() }
  }
  return payload
}

function validateExtra() {
  if (!form.value.subject) return '请选择学科'
  if (!form.value.content.trim()) return '请输入题干'
  if (isChoiceType.value) {
    if (form.value.options.length < 2) return '至少需要 2 个选项'
    const labels = form.value.options.map((o) => String(o.label || '').trim())
    if (labels.some((l) => !l)) return '选项标识不能为空'
    if (labels.some((l) => l.length > 10)) return '选项标识最多 10 个字符'
    if (new Set(labels).size !== labels.length) return '同一题目内选项标识不能重复'
    const correct =
      form.value.question_type === 'multiple'
        ? form.value.answerLabels
        : form.value.correctLabel
          ? [form.value.correctLabel]
          : []
    if (!correct.length) return '请选择正确答案'
    if (correct.some((l) => !labels.includes(l))) return '正确答案必须是已有选项'
  } else if (!form.value.answerText.trim()) {
    return '请输入参考答案'
  }
  return ''
}

async function submitForm() {
  if (submitting.value || !formRef.value) return
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  const extraError = validateExtra()
  if (extraError) {
    ElMessage.error(extraError)
    return
  }
  submitting.value = true
  loginHint.value = false
  try {
    const payload = buildPayload()
    if (dialogMode.value === 'create') {
      await createQuestion(payload)
      ElMessage.success('题目已新增')
    } else {
      await updateQuestion(editingId.value, payload)
      ElMessage.success('题目已更新')
    }
    dialogVisible.value = false
    await loadQuestions()
  } catch (error) {
    const action = dialogMode.value === 'create' ? '新增题目失败' : '更新题目失败'
    ElMessage.error(extractApiErrorMessage(error, action))
    if (isAuthError(error)) loginHint.value = true
    if (shouldRefreshAfterError(error)) await loadQuestions()
  } finally {
    submitting.value = false
  }
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确认删除题目 ID=${row.id}？该操作不可撤销。`,
      '删除题目',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteQuestion(row.id)
    ElMessage.success('题目已删除')
    // 6.9.62：当前页最后一条被删后回退上一页，避免停留在空页
    page.value = nextPageAfterDelete(page.value, questions.value.length - 1)
    await loadQuestions()
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '删除题目失败'))
    if (isAuthError(error)) loginHint.value = true
    if (shouldRefreshAfterError(error)) await loadQuestions()
  }
}

onMounted(() => {
  loadAll()
  syncNarrow()
  window.addEventListener('resize', syncNarrow)
})
onUnmounted(() => {
  cancelKeywordTimer()
  if (typeof window !== 'undefined') window.removeEventListener('resize', syncNarrow)
})
</script>

<style scoped>
/* 6.9.18 题干旁报错按钮 */
.stem-with-report {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

/* flex 子元素默认 min-width:auto，长公式会把「报错」按钮挤出可视区 */
.stem-with-report > :first-child {
  min-width: 0;
  flex: 1 1 auto;
  word-break: break-word;
  overflow-wrap: anywhere;
}

/* 详情内容可能很长（多选项 + 长解析），限制高度并在弹窗内滚动 */
.detail-dialog :deep(.el-dialog__body) {
  max-height: 68vh;
  overflow-y: auto;
  padding-right: 6px;
}

@media (max-width: 768px) {
  /* 6.9.63 P2：弹窗全屏时高度由 flex 分配，不再限制 68vh */
  .detail-dialog :deep(.el-dialog__body) {
    max-height: none;
  }
}
.stem-with-report .report-btn {
  flex-shrink: 0;
  margin: -4px -6px -4px 0;
}

.page-title {
  font-size: 18px;
  font-weight: 600;
}
.page-container {
  width: 100%;
}
.header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.hint-alert {
  margin-bottom: 12px;
}
.filter-form {
  margin-bottom: 12px;
}
.pagination-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.option-editor {
  width: 100%;
}
.option-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.option-content {
  flex: 1;
}
.form-tip {
  color: #909399;
  font-size: 12px;
}
.detail-options {
  margin-top: 16px;
}
/* 列表题干：两行截断，避免公式撑爆行高；完整内容见 title 悬浮提示 */
.stem-cell {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
  overflow-wrap: anywhere;
  cursor: default;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  color: #606266;
  white-space: nowrap;
}
.section-title {
  font-weight: 600;
  margin-bottom: 8px;
}
.detail-option {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 6px;
  /* 6.9.22：积分号上下标需要更高的行盒，4px/默认行高会与其他行重叠 */
  padding: 6px 0;
  min-height: 32px;
  line-height: 1.9;
  word-break: break-word;
  overflow-wrap: anywhere;
  overflow: visible;
}

.detail-option :deep(.math-text),
.detail-option :deep(.katex) {
  line-height: 1.9;
  overflow: visible;
}

/* 选项里的公式不要带块级外边距，避免行高忽大忽小 */
.detail-option :deep(.katex-display) {
  margin: 0;
  overflow: visible;
}
</style>
