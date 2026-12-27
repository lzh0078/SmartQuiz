<template>
  <div class="wrong-book-page">
    <div class="page-header">
      <h2 class="page-title">错题本</h2>
      <div class="header-actions">
        <el-button plain @click="$router.push('/stats')">学习统计</el-button>
        <el-button :loading="loading" @click="loadSummary">刷新</el-button>
      </div>
    </div>

    <div class="overview">
      <el-tag type="info">错题 {{ summary.total || 0 }}</el-tag>
      <el-tag type="warning">未掌握 {{ summary.unmastered_total || 0 }}</el-tag>
      <el-tag type="success">已掌握 {{ summary.mastered_total || 0 }}</el-tag>
    </div>

    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      class="error-alert"
    />

    <!-- 6.9.63 P3：首屏加载骨架屏 -->
    <ViewSkeleton v-if="loading && !groups.length" :rows="4" />

    <el-table
      v-show="!(loading && !groups.length)"
      v-loading="loading"
      :data="groups"
      row-key="knowledge_point_id"
      class="summary-table summary-desktop-table"
      @row-click="onGroupClick"
    >
      <el-table-column label="知识点">
        <template #default="{ row }">
          <span class="kp-name">{{ row.knowledge_point_name }}</span>
          <span class="subject-name">（{{ row.subject_name }}）</span>
          <el-tag v-if="row.knowledge_point_id === null" size="small" type="info">未分类</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="错题数" prop="total" width="110" />
      <el-table-column label="未掌握" prop="unmastered" width="110">
        <template #default="{ row }">
          <span class="danger-text">{{ row.unmastered }}</span>
        </template>
      </el-table-column>
      <el-table-column label="已掌握" prop="mastered" width="110">
        <template #default="{ row }">
          <span class="success-text">{{ row.mastered }}</span>
        </template>
      </el-table-column>
      <el-table-column label="最近错误时间" prop="last_wrong_at_label" min-width="180" />
      <el-table-column label="操作" width="140">
        <template #default="{ row }">
          <el-button
            v-if="row.unmastered > 0"
            type="primary"
            size="small"
            @click.stop="onRetest(row)"
          >
            开始重练
          </el-button>
          <span v-else class="muted">已全部掌握</span>
        </template>
      </el-table-column>
    </el-table>

    <!-- 移动端卡片列表：复用 summary 的 groups，窄屏下替代过宽表格（参考 DailyPaperView 双分支） -->
    <div v-show="!(loading && !groups.length)" class="mobile-wrong-list">
      <div
        v-for="row in groups"
        :key="row.knowledge_point_id === null ? 'unclassified' : row.knowledge_point_id"
        class="mobile-wrong-card"
        @click="onGroupClick(row)"
      >
        <div class="wrong-card-body">
          <div class="wrong-card-head">
            <span class="wrong-card-title">{{ row.knowledge_point_name }}</span>
            <el-tag v-if="row.knowledge_point_id === null" size="small" type="info">未分类</el-tag>
          </div>
          <div class="wrong-card-subject">{{ row.subject_name }}</div>
          <div class="wrong-card-tags">
            <el-tag size="small" type="info">错题 {{ row.total }}</el-tag>
            <el-tag size="small" type="warning">未掌握 {{ row.unmastered }}</el-tag>
            <el-tag size="small" type="success">已掌握 {{ row.mastered }}</el-tag>
          </div>
          <div class="wrong-card-time">最近错误：{{ row.last_wrong_at_label }}</div>
        </div>
        <el-button type="primary" size="small" class="wrong-card-view" @click.stop="onGroupClick(row)">
          查看
        </el-button>
      </div>
    </div>

    <el-empty
      v-if="!loading && !groups.length && !errorMessage"
      description="还没有错题。答错的题会自动沉淀到这里。"
    />

    <!-- 知识点错题明细 -->
    <el-dialog
      v-model="itemsVisible"
      :title="`错题明细 · ${activeGroup?.knowledge_point_name || '全部'}`"
      width="70%"
      top="6vh"
    >
      <div class="items-toolbar">
        <el-checkbox v-model="includeMastered" @change="loadItems(1)">显示已掌握</el-checkbox>
        <el-button
          v-if="activeGroup && activeGroup.unmastered > 0"
          type="primary"
          size="small"
          @click="onRetest(activeGroup)"
        >
          重练该知识点
        </el-button>
      </div>

      <div v-loading="itemsLoading">
        <div v-for="item in items" :key="item.id" class="wrong-item">
          <div class="item-head">
            <span class="item-index">#{{ item.question_id }}</span>
            <el-tag size="small" :type="item.is_mastered ? 'success' : 'warning'">
              {{ item.is_mastered ? '已掌握' : `未掌握（连续答对 ${item.correct_streak} 次）` }}
            </el-tag>
            <span class="wrong-count">答错 {{ item.wrong_count }} 次</span>
            <el-button
              text
              type="primary"
              size="small"
              :icon="DocumentCopy"
              class="item-copy-btn"
              @click="copyItem(item)"
            >复制题目</el-button>
          </div>
          <div class="item-stem"><MathText :text="item.content" /></div>
          <div class="item-fields">
            <div class="field-row">
              <span class="field-label">标准答案：</span>
              <span class="field-value"><MathText :text="formatAnswer(item.answer)" /></span>
            </div>
            <div class="field-row">
              <span class="field-label">当时作答：</span>
              <span class="field-value"><MathText :text="formatAnswer(item.user_answer)" /></span>
            </div>
            <div class="field-row">
              <span class="field-label">解析：</span>
              <span class="field-value"><MathText :text="item.explanation || '—'" /></span>
            </div>
          </div>
        </div>
        <el-empty v-if="!itemsLoading && !items.length" description="该筛选条件下没有错题" />
      </div>

      <div class="pagination-wrap">
        <el-pagination
          background
          layout="prev, pager, next"
          :total="itemsTotal"
          :page-size="pageSize"
          :current-page="page"
          @current-change="loadItems"
        />
      </div>

      <template #footer>
        <el-button @click="itemsVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { DocumentCopy } from '@element-plus/icons-vue'
import MathText from '../components/MathText.vue'
import ViewSkeleton from '../components/ViewSkeleton.vue'
import { getWrongBookSummary, getWrongBookItems, generateRetestPaper } from '../api/wrongBook'
import { extractApiErrorMessage } from '../utils/apiError'
import { formatQuestionText, copyTextToClipboard } from '../utils/questionCopy'
import {
  normalizeGroups,
  buildRetestPayload,
  retestPaperRoute,
} from '../utils/wrongBook'

const router = useRouter()

const loading = ref(false)
const errorMessage = ref('')
const summary = ref({ total: 0, unmastered_total: 0, mastered_total: 0 })
const groups = ref([])

const itemsVisible = ref(false)
const itemsLoading = ref(false)
const items = ref([])
const itemsTotal = ref(0)
const page = ref(1)
const pageSize = ref(10)
const includeMastered = ref(false)
const activeGroup = ref(null)
const retesting = ref(false)

const currentKpId = computed(() =>
  activeGroup.value ? activeGroup.value.knowledge_point_id : null,
)

function formatAnswer(answer) {
  if (!answer) return '—'
  if (typeof answer === 'string') return answer
  if (Array.isArray(answer)) return answer.join('、')
  if (typeof answer.self_correct === 'boolean') {
    return answer.self_correct ? '自评：正确' : '自评：错误'
  }
  const keys = Object.keys(answer).filter((k) => answer[k] === true)
  if (keys.length) return keys.join('、')
  if (answer.text !== undefined) return String(answer.text)
  return JSON.stringify(answer)
}

async function copyItem(item) {
  const text = formatQuestionText({ snapshot: item })
  if (!text) {
    ElMessage.warning('没有可复制的题目内容')
    return
  }
  const copied = await copyTextToClipboard(text)
  if (copied) ElMessage.success('已复制题目')
  else ElMessage.error('复制失败，请手动选择文本复制')
}

async function loadSummary() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await getWrongBookSummary()
    summary.value = data || {}
    groups.value = normalizeGroups(data && data.groups)
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载错题本失败')
    groups.value = []
  } finally {
    loading.value = false
  }
}

async function loadItems(targetPage = 1) {
  itemsLoading.value = true
  page.value = targetPage
  try {
    const params = {
      page: page.value,
      page_size: pageSize.value,
      include_mastered: includeMastered.value,
    }
    if (currentKpId.value !== null) params.knowledge_point_id = currentKpId.value
    const data = await getWrongBookItems(params)
    items.value = data && data.results ? data.results : []
    itemsTotal.value = (data && data.count) || 0
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '加载错题明细失败'))
    items.value = []
  } finally {
    itemsLoading.value = false
  }
}

function onGroupClick(row) {
  activeGroup.value = row
  itemsVisible.value = true
  loadItems(1)
}

async function onRetest(group) {
  if (retesting.value) return
  retesting.value = true
  try {
    const kpId = group && group.unmastered > 0 ? group.knowledge_point_id : null
    const payload = buildRetestPayload(kpId, 10)
    const data = await generateRetestPaper(payload)
    itemsVisible.value = false
    const paper = data && data.paper
    if (!paper) throw new Error('重练卷生成失败')
    const location = retestPaperRoute(paper, kpId)
    // 用 query 传 paper id + from=retest，现有答题页按 ID 加载同一份卷。
    router.push(location)
  } catch (error) {
    ElMessage.error(extractApiErrorMessage(error, '生成重练卷失败'))
  } finally {
    retesting.value = false
  }
}

onMounted(loadSummary)
</script>

<style scoped>
.wrong-book-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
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
.overview {
  display: flex;
  gap: 10px;
}
.error-alert {
  margin-bottom: 4px;
}
.summary-table {
  width: 100%;
}
/* 移动端错题卡片列表：默认隐藏，仅窄屏显示（与 DailyPaperView 双分支一致） */
.mobile-wrong-list {
  display: none;
}
.mobile-wrong-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px 14px;
  margin-bottom: 12px;
  background: #fff;
  cursor: pointer;
  overflow: hidden; /* P1-B：行内长公式溢出时由卡片兜底 */
}
.mobile-wrong-card:active {
  background: #f5f7fa;
}
.wrong-card-body {
  flex: 1;
  min-width: 0;
}
.wrong-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 4px;
}
.wrong-card-title {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  overflow-wrap: anywhere;
}
.wrong-card-subject {
  color: #909399;
  font-size: 12px;
  margin-bottom: 8px;
}
.wrong-card-tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.wrong-card-time {
  color: #909399;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.wrong-card-view {
  flex-shrink: 0;
}
.kp-name {
  font-weight: 500;
}
.subject-name {
  color: #909399;
  font-size: 12px;
}
.danger-text {
  color: #f56c6c;
  font-weight: 600;
}
.success-text {
  color: #67c23a;
}
.muted {
  color: #a8abb2;
  font-size: 12px;
}
.items-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.wrong-item {
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px 14px;
  margin-bottom: 12px;
  background: #fff;
}
.item-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}
.item-index {
  font-weight: 600;
  color: #303133;
}
.wrong-count {
  color: #909399;
  font-size: 12px;
  margin-left: auto;
}
.item-copy-btn {
  padding: 0 4px;
  height: auto;
}
.item-stem {
  margin-bottom: 8px;
  line-height: 1.6;
}
.item-fields {
  display: flex;
  flex-direction: column;
  gap: 4px;
  color: #606266;
  font-size: 13px;
}
.field-row {
  display: flex;
  gap: 6px;
}
.field-label {
  flex-shrink: 0;
  color: #909399;
}
.field-value {
  flex: 1;
  min-width: 0;
}
.pagination-wrap {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

@media (max-width: 768px) {
  /* 窄屏隐藏过宽表格，改用卡片列表 */
  .summary-desktop-table {
    display: none;
  }
  .mobile-wrong-list {
    display: block;
  }
  .overview {
    flex-wrap: wrap;
  }
}
</style>
