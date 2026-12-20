<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getSubjects } from '../api/subject'
import { initCsrf } from '../api/auth'
import {
  applyImport,
  getImportBatch,
  listImports,
  previewImport,
} from '../api/import'
import {
  canConfirmImport,
  describeRequestError,
  formatApplyResult,
  formatBatchRow,
  formatPreviewErrors,
} from '../utils/importRegistration'
import {
  formatBatchNearDuplicates,
  formatPreviewNearDuplicates,
} from '../utils/nearDuplicate'

const subjects = ref([])
const subjectId = ref('')
const uploadRef = ref(null)
const selectedFile = ref(null)

const previewing = ref(false)
const importing = ref(false)
const previewed = ref(false)
const previewOk = ref(false)
const preview = ref(null)
const applyResult = ref(null)
const errorMsg = ref('')

const batches = ref([])
const batchCount = ref(0)
const page = ref(1)
const pageSize = ref(20)
const detailVisible = ref(false)
const detailLoading = ref(false)
const detailBatch = ref(null)

const errorRows = computed(() => formatPreviewErrors(preview.value?.errors || []))
const nearRows = computed(() => formatPreviewNearDuplicates(preview.value?.near_duplicates || []))
const nearCount = computed(() => Number(preview.value?.near_duplicate || 0))
const canApply = computed(() => canConfirmImport({
  previewed: previewed.value,
  previewOk: previewOk.value,
  importing: importing.value,
  file: selectedFile.value,
  subjectId: subjectId.value,
}))

async function loadSubjects() {
  try {
    subjects.value = await getSubjects()
  } catch (e) {
    errorMsg.value = describeRequestError(e, '加载学科失败')
  }
}

async function loadBatches() {
  try {
    const data = await listImports({ page: page.value, page_size: pageSize.value })
    batches.value = (data.results || []).map(formatBatchRow)
    batchCount.value = Number(data.count || 0)
  } catch (e) {
    errorMsg.value = describeRequestError(e, '加载导入历史失败')
  }
}

function onFileChange(file) {
  selectedFile.value = file.raw || file
  resetPreview()
  errorMsg.value = ''
}

function onFileExceed() {
  ElMessage.warning('一次只能上传一个文件，请先移除旧文件')
}

function resetPreview() {
  previewed.value = false
  previewOk.value = false
  preview.value = null
  applyResult.value = null
}

async function handlePreview() {
  errorMsg.value = ''
  resetPreview()
  if (!selectedFile.value) {
    errorMsg.value = '请先选择文件'
    return
  }
  if (!subjectId.value) {
    errorMsg.value = '请先选择学科'
    return
  }
  previewing.value = true
  try {
    await initCsrf()
    const data = await previewImport(selectedFile.value, subjectId.value)
    preview.value = data
    previewed.value = true
    previewOk.value = true
  } catch (e) {
    previewOk.value = false
    errorMsg.value = describeRequestError(e, '校验失败')
  } finally {
    previewing.value = false
  }
}

async function handleApply() {
  if (!canApply.value) return
  errorMsg.value = ''
  importing.value = true
  try {
    await initCsrf()
    const data = await applyImport(selectedFile.value, subjectId.value)
    applyResult.value = formatApplyResult(data)
    ElMessage.success('导入完成')
    await loadBatches()
  } catch (e) {
    errorMsg.value = describeRequestError(e, '导入失败')
  } finally {
    importing.value = false
  }
}

async function openDetail(id) {
  detailLoading.value = true
  detailVisible.value = true
  detailBatch.value = null
  try {
    detailBatch.value = await getImportBatch(id)
  } catch (e) {
    errorMsg.value = describeRequestError(e, '加载批次详情失败')
  } finally {
    detailLoading.value = false
  }
}

const failedItems = computed(() => {
  const items = detailBatch.value?.report?.items || []
  return items.filter((item) => item && item.status === 'failed')
})

const nearItems = computed(() => formatBatchNearDuplicates(detailBatch.value?.report?.items || []))

onMounted(async () => {
  await Promise.all([loadSubjects(), loadBatches()])
})
</script>

<template>
  <div class="page-container">
    <el-card class="section-card">
      <template #header>
        <span class="page-title">上传与校验</span>
      </template>

      <el-alert
        v-if="errorMsg"
        :title="errorMsg"
        type="error"
        show-icon
        :closable="false"
        class="import-error"
      />

      <div class="upload-row">
        <el-upload
          ref="uploadRef"
          class="upload-box"
          :auto-upload="false"
          :limit="1"
          accept=".jsonl,.json,.csv"
          :on-change="onFileChange"
          :on-exceed="onFileExceed"
        >
          <el-button type="primary" plain>选择文件（.jsonl / .json / .csv）</el-button>
          <template #tip>
            <div class="upload-tip">UTF-8 编码，最多 5 MB / 2000 行；文件内学科必须与所选学科一致。</div>
          </template>
        </el-upload>

        <div class="subject-picker">
          <span class="field-label">导入学科</span>
          <el-select v-model="subjectId" placeholder="请选择学科" style="width: 220px">
            <el-option
              v-for="item in subjects"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </div>

        <el-button
          type="primary"
          :loading="previewing"
          :disabled="!selectedFile || !subjectId || previewing"
          @click="handlePreview"
        >
          校验
        </el-button>
      </div>
    </el-card>

    <el-card v-if="previewed" class="section-card">
      <template #header>
        <span class="page-title">校验结果</span>
      </template>
      <div class="stat-row">
        <div class="stat-item"><span class="stat-label">总数</span><strong>{{ preview.total }}</strong></div>
        <div class="stat-item"><span class="stat-label">可导入</span><strong>{{ preview.ok }}</strong></div>
        <div class="stat-item"><span class="stat-label">重复</span><strong>{{ preview.duplicate }}</strong></div>
        <div class="stat-item"><span class="stat-label">失败</span><strong>{{ preview.invalid }}</strong></div>
        <div class="stat-item">
          <span class="stat-label">近似提示</span>
          <strong :class="{ 'near-count': nearCount > 0 }" data-testid="near-count">{{ nearCount }}</strong>
        </div>
      </div>

      <el-table v-if="errorRows.length" :data="errorRows" size="small" border class="error-table">
        <el-table-column prop="line" label="行号" width="80" />
        <el-table-column prop="reason" label="失败原因" min-width="240" />
        <el-table-column prop="sample" label="题干前 40 字" min-width="260" />
      </el-table>
      <el-alert
        v-else
        title="全部行校验通过，可以确认导入"
        type="success"
        show-icon
        :closable="false"
      />

      <div v-if="nearRows.length" class="near-section">
        <el-alert
          :title="`近似题提示：${nearCount} 行新题与已有题或同批题高度相似（仅供参考，不拦截导入）`"
          type="warning"
          show-icon
          :closable="false"
        />
        <el-table :data="nearRows" size="small" border class="near-table">
          <el-table-column prop="line" label="行号" width="60" />
          <el-table-column prop="content" label="导入题目" min-width="160" show-overflow-tooltip />
          <el-table-column prop="target" label="相似题目" width="100" />
          <el-table-column prop="matchContent" label="相似题目内容" min-width="160" show-overflow-tooltip />
          <el-table-column label="相似度" width="140">
            <template #default="scope">
              <span>{{ scope.row.similarityText }}</span>
              <el-tag v-if="scope.row.identical" size="small" type="info" class="near-tag">题面一致</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="答案" width="110">
            <template #default="scope">
              <el-tag size="small" :type="scope.row.answerTone">{{ scope.row.answerLabel }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-card>

    <el-card class="section-card">
      <template #header>
        <span class="page-title">执行导入</span>
      </template>
      <div class="apply-row">
        <el-button
          type="success"
          :loading="importing"
          :disabled="!canApply"
          @click="handleApply"
        >
          确认导入
        </el-button>
        <span v-if="!previewed" class="hint">请先点击「校验」，通过后才可导入。</span>
      </div>
      <el-alert
        v-if="applyResult"
        :title="`导入完成：${applyResult.text}；批次 ID：${applyResult.batchId}`"
        type="success"
        show-icon
        :closable="false"
        class="result-card"
      />
    </el-card>

    <el-card class="section-card">
      <template #header>
        <span class="page-title">导入历史（共 {{ batchCount }} 批）</span>
      </template>
      <el-table :data="batches" size="small" border>
        <el-table-column prop="importedAt" label="时间" width="170" />
        <el-table-column prop="filename" label="文件名" min-width="180" />
        <el-table-column prop="subject" label="学科" width="120" />
        <el-table-column prop="success" label="成功" width="80" />
        <el-table-column prop="duplicate" label="重复" width="80" />
        <el-table-column prop="failed" label="失败" width="80" />
        <el-table-column prop="status" label="状态" width="90" />
        <el-table-column label="操作" width="100">
          <template #default="scope">
            <el-button link type="primary" @click="openDetail(scope.row.id)">明细</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        v-if="batchCount > pageSize"
        class="pager"
        layout="prev, pager, next"
        :total="batchCount"
        :page-size="pageSize"
        v-model:current-page="page"
        @current-change="loadBatches"
      />
    </el-card>

    <el-dialog v-model="detailVisible" title="导入批次明细" width="760px">
      <div v-loading="detailLoading">
        <p v-if="detailBatch" class="detail-summary">
          {{ detailBatch.file_name }} · {{ detailBatch.subject_name || '未指定学科' }} ·
          成功 {{ detailBatch.success_count }} / 重复 {{ detailBatch.duplicate_count }} /
          失败 {{ detailBatch.failed_count }}
        </p>
        <el-table v-if="failedItems.length" :data="failedItems" size="small" border>
          <el-table-column prop="line_no" label="行号" width="80" />
          <el-table-column prop="reason" label="失败原因" min-width="260" />
          <el-table-column prop="snippet" label="题干片段" min-width="240" />
        </el-table>
        <el-empty
          v-else-if="detailBatch && !nearItems.length"
          description="本批次没有失败行"
        />
        <div v-if="nearItems.length" class="detail-near">
          <p class="detail-near-title">近似题提示（{{ nearItems.length }} 条，仅供参考）</p>
          <el-table :data="nearItems" size="small" border>
            <el-table-column prop="line" label="行号" width="70" />
            <el-table-column prop="target" label="相似题目" width="110" />
            <el-table-column prop="matchContent" label="相似题目内容" min-width="200" />
            <el-table-column prop="similarityText" label="相似度" width="90" />
            <el-table-column prop="answerLabel" label="答案" width="110" />
          </el-table>
        </div>
      </div>
      <template #footer>
        <el-button @click="detailVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-title {
  font-size: 18px;
  font-weight: 600;
}
.page-container {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.section-card {
  width: 100%;
}
.upload-row {
  display: flex;
  align-items: flex-start;
  gap: 24px;
  flex-wrap: wrap;
}
.upload-tip {
  font-size: 12px;
  color: #909399;
  margin-top: 4px;
}
.subject-picker {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field-label {
  font-size: 12px;
  color: #606266;
}
.stat-row {
  display: flex;
  gap: 32px;
  flex-wrap: wrap;
}
.stat-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 80px;
}
.stat-label {
  font-size: 12px;
  color: #909399;
}
.error-table,
.result-card,
.import-error {
  margin-top: 16px;
}
.near-count {
  color: #e6a23c;
}
.near-section {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.near-table {
  margin-top: 4px;
}
.near-tag {
  margin-left: 6px;
}
.detail-near {
  margin-top: 16px;
}
.detail-near-title {
  margin: 0 0 8px;
  font-size: 13px;
  color: #606266;
}
.apply-row {
  display: flex;
  align-items: center;
  gap: 16px;
}
.hint {
  font-size: 12px;
  color: #909399;
}
.pager {
  margin-top: 16px;
  justify-content: flex-end;
}
.detail-summary {
  margin: 0 0 12px;
  font-size: 13px;
  color: #606266;
}
</style>
