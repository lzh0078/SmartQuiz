<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { initCsrf } from '../api/auth'
import { getSubjects } from '../api/subject'
import { isMobileWidth } from '../utils/breakpoint.js'
import {
  getQuestionReportDetail,
  getQuestionReportSummary,
  getQuestionReports,
  updateQuestionReport,
} from '../api/feedback'
import {
  buildReportPatchPayload,
  difficultyLabel,
  extractErrorDetail,
  extractFieldErrors,
  formatDateTime,
  questionTypeLabel,
  REASON_OPTIONS,
  reasonLabel,
  reportFormFromDetail,
  statusMeta,
  validateReportForm,
  WORKFLOW_OPTIONS,
} from '../utils/feedback'

const reports = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const loading = ref(false)
const errorMessage = ref('')
const subjects = ref([])
const summary = reactive({
  total: 0,
  pending: 0,
  processing: 0,
  resolved: 0,
  rejected: 0,
})

const filters = reactive({
  status: '',
  reason_type: '',
  subject: '',
  user: '',
  date_from: '',
  date_to: '',
})

const viewportWidth = ref(typeof window !== 'undefined' ? window.innerWidth : 1280)
const isMobile = computed(() => isMobileWidth(viewportWidth.value))
const drawerSize = computed(() => (isMobileWidth(viewportWidth.value) ? '96%' : '640px'))

function onResize() {
  viewportWidth.value = window.innerWidth
}

const statCards = computed(() => [
  { key: '', label: '全部反馈', value: summary.total, tone: 'tone-blue' },
  { key: 'pending', label: '待处理', value: summary.pending, tone: 'tone-orange' },
  { key: 'processing', label: '处理中', value: summary.processing, tone: 'tone-purple' },
  { key: 'resolved', label: '已解决', value: summary.resolved, tone: 'tone-green' },
  { key: 'rejected', label: '已驳回', value: summary.rejected, tone: 'tone-gray' },
])

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)
const detailError = ref('')
const saving = ref(false)
const saveErrors = ref({})
const form = reactive({
  status: 'pending',
  admin_reply: '',
  internal_note: '',
})

function buildFilterParams(includeStatus) {
  const params = {}
  if (includeStatus && filters.status) params.status = filters.status
  if (filters.reason_type) params.reason_type = filters.reason_type
  if (filters.subject) params.subject = filters.subject
  if (filters.user && filters.user.trim()) params.user = filters.user.trim()
  if (filters.date_from) params.date_from = filters.date_from
  if (filters.date_to) params.date_to = filters.date_to
  return params
}

async function loadSubjects() {
  try {
    const data = await getSubjects()
    subjects.value = Array.isArray(data) ? data : []
  } catch {
    subjects.value = []
  }
}

async function loadReports() {
  loading.value = true
  errorMessage.value = ''
  try {
    const listParams = {
      page: page.value,
      page_size: pageSize.value,
      ...buildFilterParams(true),
    }
    const [listRes, sum] = await Promise.all([
      getQuestionReports(listParams),
      getQuestionReportSummary(buildFilterParams(false)),
    ])
    const payload = Array.isArray(listRes) ? { results: listRes, count: listRes.length } : listRes
    reports.value = Array.isArray(payload?.results) ? payload.results : []
    total.value = Number(payload?.count || 0)
    if (sum && typeof sum === 'object') {
      summary.total = Number(sum.total || 0)
      summary.pending = Number(sum.pending || 0)
      summary.processing = Number(sum.processing || 0)
      summary.resolved = Number(sum.resolved || 0)
      summary.rejected = Number(sum.rejected || 0)
    }
  } catch (error) {
    reports.value = []
    total.value = 0
    errorMessage.value = extractErrorDetail(error, '加载反馈列表失败')
  } finally {
    loading.value = false
  }
}

function applyFilters() {
  page.value = 1
  loadReports()
}

function resetFilters() {
  filters.status = ''
  filters.reason_type = ''
  filters.subject = ''
  filters.user = ''
  filters.date_from = ''
  filters.date_to = ''
  applyFilters()
}

function selectStat(key) {
  filters.status = key
  applyFilters()
}

function handlePageChange(nextPage) {
  page.value = nextPage
  loadReports()
}

function handlePageSizeChange() {
  page.value = 1
  loadReports()
}

async function openDetail(row) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  detailError.value = ''
  saveErrors.value = {}
  try {
    const data = await getQuestionReportDetail(row.id)
    detail.value = data
    Object.assign(form, reportFormFromDetail(data))
  } catch (error) {
    detailError.value = extractErrorDetail(error, '加载反馈详情失败')
  } finally {
    detailLoading.value = false
  }
}

function fieldError(name) {
  return saveErrors.value?.[name] || ''
}

async function handleSave() {
  if (!detail.value || saving.value) return
  const clientErrors = validateReportForm(form)
  saveErrors.value = {}
  if (clientErrors.length) {
    ElMessage.error(clientErrors[0])
    return
  }
  saving.value = true
  try {
    await initCsrf()
    const updated = await updateQuestionReport(
      detail.value.id,
      buildReportPatchPayload(form),
    )
    detail.value = updated
    Object.assign(form, reportFormFromDetail(updated))
    ElMessage.success('反馈处理已保存')
    await loadReports()
  } catch (error) {
    const fields = extractFieldErrors(error)
    saveErrors.value = fields
    ElMessage.error(extractErrorDetail(error, '保存反馈处理失败'))
    if (error?.response?.status === 404) {
      detailVisible.value = false
      await loadReports()
    }
  } finally {
    saving.value = false
  }
}

function formatAnswer(value) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'string') return value
  if (typeof value === 'object') {
    const picked = Object.entries(value)
      .filter(([, flag]) => flag === true || flag === 'true' || flag === 1)
      .map(([key]) => key)
    if (picked.length) return picked.join('、')
    return JSON.stringify(value)
  }
  return String(value)
}

onMounted(() => {
  window.addEventListener('resize', onResize)
  loadSubjects()
  loadReports()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
})
</script>

<template>
  <div class="page-container feedback-admin-page">
    <el-card shadow="hover">
      <template #header>
        <div class="card-header">
          <div class="header-title">
            <span class="page-title">反馈管理</span>
            <span class="header-hint">查看用户反馈、公开处理意见并记录内部备注</span>
          </div>
          <div class="header-actions">
            <el-button :disabled="loading" @click="loadReports">刷新</el-button>
          </div>
        </div>
      </template>

      <div class="stat-grid">
        <button
          v-for="card in statCards"
          :key="card.key || 'all'"
          type="button"
          class="stat-card"
          :class="[card.tone, { active: filters.status === card.key }]"
          @click="selectStat(card.key)"
        >
          <span class="stat-label">{{ card.label }}</span>
          <span class="stat-value">{{ card.value }}</span>
        </button>
      </div>

      <div class="filter-panel">
        <div class="filter-row">
          <el-select
            v-model="filters.status"
            class="filter-control"
            placeholder="全部状态"
            clearable
            @change="applyFilters"
          >
            <el-option label="全部状态" value="" />
            <el-option
              v-for="option in WORKFLOW_OPTIONS"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
          <el-select
            v-model="filters.reason_type"
            class="filter-control"
            placeholder="全部反馈类型"
            clearable
            @change="applyFilters"
          >
            <el-option label="全部反馈类型" value="" />
            <el-option
              v-for="option in REASON_OPTIONS"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
          <el-select
            v-model="filters.subject"
            class="filter-control"
            placeholder="全部学科"
            clearable
            @change="applyFilters"
          >
            <el-option label="全部学科" value="" />
            <el-option
              v-for="subject in subjects"
              :key="subject.id"
              :label="subject.name"
              :value="subject.id"
            />
          </el-select>
          <el-input
            v-model="filters.user"
            class="filter-control"
            placeholder="提交用户（用户名）"
            clearable
            @keyup.enter="applyFilters"
            @clear="applyFilters"
          />
          <el-date-picker
            v-model="filters.date_from"
            class="filter-control"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="提交开始日期"
            @change="applyFilters"
          />
          <el-date-picker
            v-model="filters.date_to"
            class="filter-control"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="提交结束日期"
            @change="applyFilters"
          />
        </div>
        <div class="filter-actions">
          <el-button type="primary" :disabled="loading" @click="applyFilters">查询</el-button>
          <el-button :disabled="loading" @click="resetFilters">重置</el-button>
        </div>
      </div>

      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        :closable="true"
        class="block-gap"
        @close="errorMessage = ''"
      />

      <!-- 移动端：卡片列表，避免宽表格横向溢出 -->
      <div v-if="isMobile" v-loading="loading" class="mobile-list">
        <el-empty v-if="!loading && !reports.length && !errorMessage" description="暂无反馈数据" />
        <article v-for="row in reports" :key="row.id" class="mobile-card">
          <header class="mobile-card-head">
            <el-tag :type="statusMeta(row.workflow_status || row.status).tagType" size="small">
              {{ row.status_label || statusMeta(row.workflow_status || row.status).label }}
            </el-tag>
            <span class="muted-text">#{{ row.id }} · {{ formatDateTime(row.created_at) }}</span>
          </header>
          <p class="cell-wrap">{{ row.question_content || '（题目内容快照不可用）' }}</p>
          <div class="mobile-meta">
            <span>学科：{{ row.subject_name || '—' }}</span>
            <span>类型：{{ row.reason_type_label || reasonLabel(row.reason_type) }}</span>
            <span>用户：{{ row.username || '—' }}</span>
          </div>
          <div class="mobile-card-foot">
            <span class="muted-text">处理人：{{ row.handled_by_name || '未处理' }}</span>
            <el-button type="primary" size="small" @click="openDetail(row)">查看/处理</el-button>
          </div>
        </article>
      </div>

      <!-- 桌面端：表格（容器内横向滚动，不撑破页面） -->
      <div v-else class="table-scroll">
        <el-table
          v-loading="loading"
          :data="reports"
          border
          stripe
          empty-text="暂无反馈数据"
          style="min-width: 980px; width: 100%"
        >
          <el-table-column prop="id" label="ID" width="72" />
          <el-table-column label="题目内容" min-width="240">
            <template #default="{ row }">
              <div class="cell-wrap">{{ row.question_content || '（题目内容快照不可用）' }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="subject_name" label="学科" width="96" />
          <el-table-column label="反馈类型" width="150">
            <template #default="{ row }">
              {{ row.reason_type_label || reasonLabel(row.reason_type) }}
            </template>
          </el-table-column>
          <el-table-column prop="username" label="提交用户" width="110" />
          <el-table-column label="状态" width="96">
            <template #default="{ row }">
              <el-tag :type="statusMeta(row.workflow_status || row.status).tagType" size="small">
                {{ row.status_label || statusMeta(row.workflow_status || row.status).label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="提交时间" width="150">
            <template #default="{ row }">
              {{ formatDateTime(row.created_at) }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="104" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link @click="openDetail(row)">查看/处理</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="pagination-bar">
        <span class="muted-text">共 {{ total }} 条</span>
        <div class="pagination-controls">
          <el-select
            v-model="pageSize"
            class="page-size-select"
            size="small"
            @change="handlePageSizeChange"
          >
            <el-option :value="10" label="10 条/页" />
            <el-option :value="20" label="20 条/页" />
            <el-option :value="50" label="50 条/页" />
          </el-select>
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            layout="prev, pager, next"
            background
            @current-change="handlePageChange"
          />
        </div>
      </div>
    </el-card>

    <el-drawer
      v-model="detailVisible"
      :size="drawerSize"
      title="反馈详情与处理"
      destroy-on-close
    >
      <div v-loading="detailLoading" class="detail-body">
        <el-alert
          v-if="detailError"
          :title="detailError"
          type="error"
          show-icon
          :closable="false"
        />

        <template v-if="detail">
          <div class="detail-head-tags">
            <el-tag :type="statusMeta(detail.workflow_status || detail.status).tagType">
              {{ detail.status_label || statusMeta(detail.workflow_status || detail.status).label }}
            </el-tag>
            <el-tag type="info" effect="plain">
              {{ detail.reason_type_label || reasonLabel(detail.reason_type) }}
            </el-tag>
            <el-tag type="info" effect="plain">#{{ detail.id }}</el-tag>
          </div>

          <section class="detail-section">
            <h4>题目快照（提交时）</h4>
            <p class="detail-content">{{ detail.question_content || '（题目内容快照不可用）' }}</p>
            <div class="detail-meta">
              <span>学科：{{ detail.subject_name || '—' }}</span>
              <span>题型：{{ detail.question_type_label || questionTypeLabel(detail.question_snapshot?.question_type) }}</span>
              <span>难度：{{ difficultyLabel(detail.question_snapshot?.difficulty) }}</span>
              <span>快照状态：{{ detail.question_snapshot?.status || '—' }} / {{ detail.question_snapshot?.review_status || '—' }}</span>
            </div>
            <ul v-if="detail.question_snapshot?.options?.length" class="option-list">
              <li v-for="option in detail.question_snapshot.options" :key="option.label">
                <span class="option-label">{{ option.label }}.</span>
                <span class="option-content">{{ option.content }}</span>
              </li>
            </ul>
            <div class="snapshot-extra">
              <p><strong>题目快照答案：</strong>{{ formatAnswer(detail.question_snapshot?.answer) }}</p>
              <p v-if="detail.question_snapshot?.explanation">
                <strong>题目快照解析：</strong>{{ detail.question_snapshot.explanation }}
              </p>
            </div>
          </section>

          <section class="detail-section">
            <h4>用户反馈</h4>
            <div class="detail-meta">
              <span>提交用户：{{ detail.username || '—' }}</span>
              <span>提交时间：{{ formatDateTime(detail.created_at) }}</span>
              <span>建议答案：{{ detail.suggested_answer || '—' }}</span>
            </div>
            <p v-if="detail.detail" class="pre-wrap">{{ detail.detail }}</p>
            <p v-else class="muted">未填写具体说明</p>
          </section>

          <section class="detail-section process-section">
            <h4>处理反馈</h4>
            <el-form label-position="top" @submit.prevent>
              <el-form-item :error="fieldError('status')">
                <template #label>处理状态</template>
                <el-select v-model="form.status" class="full-width" placeholder="请选择状态">
                  <el-option
                    v-for="option in WORKFLOW_OPTIONS"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
              </el-form-item>
              <el-form-item :error="fieldError('admin_reply')">
                <template #label>公开处理意见（用户可见）</template>
                <el-input
                  v-model="form.admin_reply"
                  type="textarea"
                  :rows="3"
                  maxlength="1000"
                  show-word-limit
                  placeholder="填写给用户的处理说明"
                />
              </el-form-item>
              <el-form-item :error="fieldError('internal_note')">
                <template #label>内部备注（仅管理员可见，不会展示给用户）</template>
                <el-input
                  v-model="form.internal_note"
                  type="textarea"
                  :rows="3"
                  maxlength="1000"
                  show-word-limit
                  placeholder="记录内部核查情况、后续处理建议等"
                />
              </el-form-item>
            </el-form>
            <div class="form-actions">
              <el-button type="primary" :loading="saving" :disabled="saving" @click="handleSave">
                保存处理
              </el-button>
              <span class="muted">仅更新反馈本身，不会修改题目或题库。</span>
            </div>
          </section>

          <section class="detail-section">
            <h4>处理历史</h4>
            <el-empty
              v-if="!detail.logs?.length"
              description="暂无处理记录"
              :image-size="60"
            />
            <el-timeline v-else>
              <el-timeline-item
                v-for="log in detail.logs"
                :key="log.id"
                :timestamp="formatDateTime(log.created_at)"
                placement="top"
              >
                <div class="log-item">
                  <div class="log-head">
                    <el-tag size="small" effect="plain">{{ log.action_label }}</el-tag>
                    <span v-if="log.from_status_label || log.to_status_label" class="log-transition">
                      {{ log.from_status_label || '—' }} → {{ log.to_status_label || '—' }}
                    </span>
                    <span class="muted">操作人：{{ log.operator_name || '—' }}</span>
                  </div>
                  <p v-if="log.opinion" class="log-text">处理意见：{{ log.opinion }}</p>
                  <p v-if="log.internal_note" class="log-text log-note">
                    内部备注：{{ log.internal_note }}
                  </p>
                </div>
              </el-timeline-item>
            </el-timeline>
          </section>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.feedback-admin-page {
  min-width: 0;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.header-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}
.page-title {
  font-size: 18px;
  font-weight: 600;
  color: #303133;
}
.header-hint {
  font-size: 12px;
  color: #909399;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.stat-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  background: #ffffff;
  cursor: pointer;
  min-width: 0;
  text-align: left;
  transition: border-color 0.2s, box-shadow 0.2s;
}
.stat-card:hover {
  border-color: #c6e2ff;
}
.stat-card.active {
  border-color: #409eff;
  box-shadow: 0 0 0 1px #409eff inset;
}
.stat-label {
  font-size: 12px;
  color: #909399;
}
.stat-value {
  font-size: 22px;
  font-weight: 600;
  color: #303133;
  line-height: 1.2;
}
.tone-blue .stat-value { color: #409eff; }
.tone-orange .stat-value { color: #e6a23c; }
.tone-purple .stat-value { color: #7c4dff; }
.tone-green .stat-value { color: #67c23a; }
.tone-gray .stat-value { color: #909399; }

.filter-panel {
  border: 1px solid #f0f2f5;
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 14px;
  background: #fafcff;
}
.filter-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 10px;
}
.filter-control {
  width: 100%;
  min-width: 0;
}
.filter-actions {
  margin-top: 10px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.block-gap {
  margin-bottom: 12px;
}
.table-scroll {
  width: 100%;
  overflow-x: auto;
}
.cell-wrap {
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
  line-height: 1.5;
}
.mobile-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 80px;
}
.mobile-card {
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 12px;
  background: #ffffff;
  min-width: 0;
}
.mobile-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.mobile-card p {
  margin: 0 0 8px;
  font-size: 14px;
  color: #303133;
}
.mobile-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  font-size: 12px;
  color: #606266;
  margin-bottom: 8px;
}
.mobile-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.muted-text {
  font-size: 12px;
  color: #909399;
}
.pagination-bar {
  margin-top: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.pagination-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  max-width: 100%;
  overflow-x: auto;
}
.page-size-select {
  width: 104px;
}
.detail-body {
  min-height: 120px;
  padding-bottom: 16px;
}
.detail-head-tags {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.detail-section {
  margin-bottom: 18px;
  min-width: 0;
}
.detail-section h4 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #303133;
}
.detail-content {
  margin: 0 0 8px;
  font-size: 14px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.detail-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  font-size: 12px;
  color: #909399;
}
.option-list {
  list-style: none;
  padding: 0;
  margin: 8px 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: #606266;
}
.option-list li {
  display: flex;
  gap: 6px;
  min-width: 0;
}
.option-label {
  flex: none;
  font-weight: 600;
}
.option-content {
  min-width: 0;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.snapshot-extra {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 6px;
  background: #f5f7fa;
  font-size: 13px;
  color: #606266;
  line-height: 1.6;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.snapshot-extra p {
  margin: 0 0 4px;
}
.pre-wrap {
  margin: 6px 0 0;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
  line-height: 1.6;
  font-size: 13px;
  color: #303133;
}
.muted {
  font-size: 12px;
  color: #909399;
}
.process-section {
  border-top: 1px solid #f0f2f5;
  padding-top: 14px;
}
.full-width {
  width: 100%;
}
.form-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.log-item {
  min-width: 0;
}
.log-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.log-transition {
  font-size: 12px;
  color: #606266;
}
.log-text {
  margin: 6px 0 0;
  font-size: 13px;
  color: #303133;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.log-note {
  padding: 6px 8px;
  border-radius: 4px;
  background: #fdf6ec;
  color: #8a6d3b;
}
@media (max-width: 768px) {
  .filter-row {
    grid-template-columns: 1fr;
  }
  .pagination-bar {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
