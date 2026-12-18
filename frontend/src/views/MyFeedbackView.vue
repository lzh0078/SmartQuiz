<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  getMyQuestionReportDetail,
  getMyQuestionReports,
} from '../api/feedback'
import {
  difficultyLabel,
  extractErrorDetail,
  formatDateTime,
  questionTypeLabel,
  reasonLabel,
  statusMeta,
  WORKFLOW_OPTIONS,
} from '../utils/feedback'

const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const statusFilter = ref('')
const loading = ref(false)
const errorMessage = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)
const detailError = ref('')

const viewportWidth = ref(typeof window !== 'undefined' ? window.innerWidth : 1280)
const drawerSize = computed(() => (viewportWidth.value < 600 ? '94%' : '560px'))

function onResize() {
  viewportWidth.value = window.innerWidth
}

async function loadReports() {
  loading.value = true
  errorMessage.value = ''
  try {
    const params = { page: page.value, page_size: pageSize.value }
    if (statusFilter.value) params.status = statusFilter.value
    const data = await getMyQuestionReports(params)
    items.value = Array.isArray(data?.results) ? data.results : []
    total.value = Number(data?.count || 0)
  } catch (error) {
    items.value = []
    total.value = 0
    errorMessage.value = extractErrorDetail(error, '加载我的反馈失败')
  } finally {
    loading.value = false
  }
}

function handleStatusChange() {
  page.value = 1
  loadReports()
}

function handlePageChange(nextPage) {
  page.value = nextPage
  loadReports()
}

async function openDetail(row) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  detailError.value = ''
  try {
    detail.value = await getMyQuestionReportDetail(row.id)
  } catch (error) {
    detailError.value = extractErrorDetail(error, '加载反馈详情失败')
  } finally {
    detailLoading.value = false
  }
}

onMounted(() => {
  window.addEventListener('resize', onResize)
  loadReports()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
})
</script>

<template>
  <div class="page-container my-feedback-page">
    <el-card shadow="hover">
      <template #header>
        <div class="card-header">
          <div class="header-title">
            <span class="page-title">我的反馈</span>
            <span class="header-hint">仅显示本人提交的题目反馈与处理进度</span>
          </div>
          <div class="header-actions">
            <el-button :disabled="loading" @click="loadReports">刷新</el-button>
          </div>
        </div>
      </template>

      <div class="filter-bar">
        <el-select
          v-model="statusFilter"
          class="filter-item"
          placeholder="全部状态"
          clearable
          @change="handleStatusChange"
        >
          <el-option label="全部状态" value="" />
          <el-option
            v-for="option in WORKFLOW_OPTIONS"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
        <el-tag type="info">共 {{ total }} 条反馈</el-tag>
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

      <div v-loading="loading" class="feedback-list">
        <el-empty v-if="!loading && !items.length && !errorMessage" description="暂无反馈记录" />

        <article v-for="item in items" :key="item.id" class="feedback-item">
          <header class="item-head">
            <div class="item-tags">
              <el-tag :type="statusMeta(item.workflow_status || item.status).tagType" size="small">
                {{ item.status_label || statusMeta(item.workflow_status || item.status).label }}
              </el-tag>
              <el-tag type="info" effect="plain" size="small">
                {{ item.reason_type_label || reasonLabel(item.reason_type) }}
              </el-tag>
              <el-tag v-if="item.subject_name" type="info" effect="plain" size="small">
                {{ item.subject_name }}
              </el-tag>
            </div>
            <span class="item-time">{{ formatDateTime(item.created_at) }}</span>
          </header>

          <p class="item-content">{{ item.question_content || '（题目内容快照不可用）' }}</p>

          <p v-if="item.detail" class="item-detail">说明：{{ item.detail }}</p>

          <div v-if="item.admin_reply" class="item-reply">
            <span class="reply-label">管理员处理意见</span>
            <span class="reply-text">{{ item.admin_reply }}</span>
          </div>

          <footer class="item-foot">
            <span class="item-meta">
              反馈编号 #{{ item.id }}
              <template v-if="item.handled_at"> · 处理时间 {{ formatDateTime(item.handled_at) }}</template>
            </span>
            <el-button type="primary" link @click="openDetail(item)">查看详情</el-button>
          </footer>
        </article>
      </div>

      <div v-if="total > pageSize" class="pagination-wrap">
        <el-pagination
          :current-page="page"
          :page-size="pageSize"
          :total="total"
          layout="prev, pager, next"
          background
          @current-change="handlePageChange"
        />
      </div>
    </el-card>

    <el-drawer
      v-model="detailVisible"
      :size="drawerSize"
      title="反馈详情"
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
          <div class="detail-tags">
            <el-tag :type="statusMeta(detail.workflow_status || detail.status).tagType">
              {{ detail.status_label || statusMeta(detail.workflow_status || detail.status).label }}
            </el-tag>
            <el-tag type="info" effect="plain">
              {{ detail.reason_type_label || reasonLabel(detail.reason_type) }}
            </el-tag>
          </div>

          <section class="detail-section">
            <h4>题目信息</h4>
            <p class="detail-content">{{ detail.question_content || '（题目内容快照不可用）' }}</p>
            <div class="detail-meta">
              <span>学科：{{ detail.subject_name || '—' }}</span>
              <span>题型：{{ detail.question_type_label || questionTypeLabel(detail.question_type) }}</span>
              <span>难度：{{ difficultyLabel(detail.difficulty) }}</span>
            </div>
            <ul
              v-if="detail.question_snapshot?.options?.length"
              class="option-list"
            >
              <li
                v-for="option in detail.question_snapshot.options"
                :key="option.label"
              >
                <span class="option-label">{{ option.label }}.</span>
                <span class="option-content">{{ option.content }}</span>
              </li>
            </ul>
          </section>

          <section class="detail-section">
            <h4>我的反馈</h4>
            <p v-if="detail.detail" class="pre-wrap">{{ detail.detail }}</p>
            <p v-else class="muted">未填写具体说明</p>
            <p v-if="detail.suggested_answer" class="pre-wrap">
              建议答案：{{ detail.suggested_answer }}
            </p>
            <p class="muted">提交时间：{{ formatDateTime(detail.created_at) }}</p>
          </section>

          <section class="detail-section">
            <h4>管理员处理意见</h4>
            <p v-if="detail.admin_reply" class="reply-box">{{ detail.admin_reply }}</p>
            <p v-else class="muted">暂无公开处理意见</p>
          </section>

          <section class="detail-section">
            <h4>处理进度</h4>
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
                  </div>
                  <p v-if="log.opinion" class="log-opinion">{{ log.opinion }}</p>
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
.my-feedback-page {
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
.filter-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.filter-item {
  width: 180px;
  max-width: 100%;
}
.block-gap {
  margin-bottom: 12px;
}
.feedback-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 80px;
}
.feedback-item {
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 14px;
  background: #ffffff;
  min-width: 0;
}
.item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.item-tags {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-width: 0;
}
.item-time {
  font-size: 12px;
  color: #909399;
}
.item-content {
  margin: 10px 0 6px;
  font-size: 14px;
  color: #303133;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.item-detail {
  margin: 4px 0;
  font-size: 13px;
  color: #606266;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.item-reply {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 6px;
  background: #f0f9eb;
  color: #3f6b2b;
  font-size: 13px;
  line-height: 1.5;
  display: flex;
  flex-direction: column;
  gap: 4px;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.reply-label {
  font-weight: 600;
  font-size: 12px;
}
.item-foot {
  margin-top: 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.item-meta {
  font-size: 12px;
  color: #909399;
}
.pagination-wrap {
  margin-top: 16px;
  display: flex;
  justify-content: center;
  overflow-x: auto;
}
.detail-body {
  min-height: 120px;
  padding-bottom: 12px;
}
.detail-tags {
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
  margin: 8px 0 0;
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
.pre-wrap {
  margin: 4px 0;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
  line-height: 1.6;
  font-size: 13px;
  color: #303133;
}
.muted {
  margin: 4px 0;
  font-size: 13px;
  color: #909399;
}
.reply-box {
  margin: 0;
  padding: 10px 12px;
  border-radius: 6px;
  background: #f0f9eb;
  color: #3f6b2b;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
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
.log-opinion {
  margin: 6px 0 0;
  font-size: 13px;
  color: #303133;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}

@media (max-width: 600px) {
  .filter-item {
    width: 100%;
  }
  .feedback-item {
    padding: 12px;
  }
}
</style>
