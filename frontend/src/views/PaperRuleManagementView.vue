<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { initCsrf } from '../api/auth'
import { getSubjects } from '../api/subject'
import {
  createPaperRule,
  getPaperRuleHistory,
  getPaperRules,
  previewPaperRule,
  updatePaperRule,
} from '../api/paperRule'
import {
  buildRulePayload,
  countTotals,
  createEmptyRuleDraft,
  DIFFICULTY_META,
  extractErrorDetail,
  extractFieldErrors,
  formatDateTime,
  MAX_TOTAL_QUESTIONS,
  previewDifficultyRows,
  previewTypeRows,
  QUESTION_TYPE_META,
  ruleDraftFromRule,
  summarizeRuleChange,
  validateRuleDraft,
} from '../utils/feedback'

const subjects = ref([])
const subjectId = ref('')
const currentRule = ref(null)
const ruleLoading = ref(false)
const recordsLoading = ref(false)
const errorMessage = ref('')
const pageError = ref('')

const draft = reactive(createEmptyRuleDraft(''))
const formErrors = ref({})
const saving = ref(false)

const preview = ref(null)
const previewLoading = ref(false)
const previewError = ref('')

const historyVisible = ref(false)
const historyLoading = ref(false)
const historyError = ref('')
const historyList = ref([])

const viewportWidth = ref(typeof window !== 'undefined' ? window.innerWidth : 1280)
const drawerSize = computed(() => (viewportWidth.value < 600 ? '96%' : '560px'))

function onResize() {
  viewportWidth.value = window.innerWidth
}

const clientErrors = computed(() => validateRuleDraft(draft))
const totals = computed(() => countTotals(draft))
const typeSumOk = computed(
  () =>
    !totals.value.typeInvalid &&
    !clientErrors.value.total_questions &&
    totals.value.typeTotal === totals.value.total,
)
const difficultySumOk = computed(
  () =>
    !totals.value.difficultyInvalid &&
    !clientErrors.value.total_questions &&
    totals.value.difficultyTotal === totals.value.total,
)
const isEditing = computed(() => Boolean(currentRule.value))

const previewTypes = computed(() => (preview.value ? previewTypeRows(preview.value) : []))
const previewDifficulties = computed(() =>
  preview.value ? previewDifficultyRows(preview.value) : [],
)

function resetDraftForSubject(rule) {
  Object.assign(draft, rule ? ruleDraftFromRule(rule) : createEmptyRuleDraft(subjectId.value))
  formErrors.value = {}
  preview.value = null
  previewError.value = ''
}

async function loadSubjects() {
  try {
    const data = await getSubjects()
    subjects.value = Array.isArray(data) ? data : []
    if (!subjectId.value && subjects.value.length) {
      subjectId.value = String(subjects.value[0].id)
    }
  } catch (error) {
    pageError.value = extractErrorDetail(error, '加载学科列表失败')
  }
}

async function loadRuleForCurrentSubject() {
  if (!subjectId.value) {
    currentRule.value = null
    resetDraftForSubject(null)
    return
  }
  ruleLoading.value = true
  pageError.value = ''
  try {
    const data = await getPaperRules({ subject: subjectId.value })
    const list = Array.isArray(data) ? data : []
    currentRule.value = list[0] || null
    resetDraftForSubject(currentRule.value)
  } catch (error) {
    currentRule.value = null
    resetDraftForSubject(null)
    pageError.value = extractErrorDetail(error, '加载出卷规则失败')
  } finally {
    ruleLoading.value = false
  }
}

async function handleSubjectChange() {
  preview.value = null
  await loadRuleForCurrentSubject()
}

function validatePreviewPayload() {
  return buildRulePayload(draft, { includeVersion: false })
}

async function handlePreview() {
  if (previewLoading.value) return
  previewError.value = ''
  previewLoading.value = true
  try {
    await initCsrf()
    preview.value = await previewPaperRule(validatePreviewPayload())
  } catch (error) {
    preview.value = null
    const fields = extractFieldErrors(error)
    formErrors.value = { ...formErrors.value, ...fields }
    previewError.value = extractErrorDetail(error, '规则预览失败')
    ElMessage.error(previewError.value)
  } finally {
    previewLoading.value = false
  }
}

async function handleSave() {
  if (saving.value) return
  const errors = validateRuleDraft(draft)
  formErrors.value = errors
  if (Object.keys(errors).length) {
    ElMessage.error(Object.values(errors)[0])
    return
  }
  saving.value = true
  const wasEditing = Boolean(currentRule.value)
  try {
    await initCsrf()
    let data
    if (wasEditing) {
      const payload = buildRulePayload(draft, { includeVersion: true })
      data = await updatePaperRule(currentRule.value.id, payload)
    } else {
      const payload = buildRulePayload(draft, { includeVersion: false })
      data = await createPaperRule(payload)
    }
    currentRule.value = data
    Object.assign(draft, ruleDraftFromRule(data))
    formErrors.value = {}
    if (data.updated === false) {
      ElMessage.success('规则未发生变化，版本保持 v' + data.version)
    } else if (wasEditing && data.version > 1) {
      ElMessage.success(`规则已保存，当前版本 v${data.version}`)
    } else {
      ElMessage.success('规则已保存')
    }
  } catch (error) {
    const fields = extractFieldErrors(error)
    formErrors.value = fields
    ElMessage.error(extractErrorDetail(error, '保存出卷规则失败'))
    if (error?.response?.status === 409) {
      // 版本冲突或重复创建：刷新当前规则状态，避免继续基于过期版本操作
      if (error.response?.data?.code === 'RULE_VERSION_CONFLICT') {
        pageError.value = '规则已被其他管理员修改，请点击「重新加载」获取最新版本后再编辑'
      }
    }
  } finally {
    saving.value = false
  }
}

async function reloadCurrentRule() {
  await loadRuleForCurrentSubject()
  ElMessage.success('已重新加载当前规则')
}

async function openHistory() {
  if (!currentRule.value) {
    ElMessage.info('当前学科尚未创建规则，暂无历史记录')
    return
  }
  historyVisible.value = true
  historyLoading.value = true
  historyError.value = ''
  historyList.value = []
  try {
    const data = await getPaperRuleHistory(currentRule.value.id)
    historyList.value = Array.isArray(data) ? data : []
  } catch (error) {
    historyError.value = extractErrorDetail(error, '加载规则历史失败')
  } finally {
    historyLoading.value = false
  }
}

function logChanges(log) {
  const list = summarizeRuleChange(log?.before, log?.after)
  return list
}

function ruleFormFieldError(name) {
  return formErrors.value?.[name] || ''
}

onMounted(async () => {
  window.addEventListener('resize', onResize)
  await loadSubjects()
  await loadRuleForCurrentSubject()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
})
</script>

<template>
  <div class="page-container paper-rule-page">
    <el-card shadow="hover" v-loading="ruleLoading">
      <template #header>
        <div class="card-header">
          <div class="header-title">
            <span class="page-title">每日出卷规则</span>
            <span class="header-hint">按学科配置每日试卷的题型与难度数量，修改仅影响之后生成的试卷</span>
          </div>
          <div class="header-actions">
            <el-button :disabled="ruleLoading" @click="reloadCurrentRule">重新加载</el-button>
            <el-button :disabled="!currentRule" @click="openHistory">修改历史</el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="pageError"
        :title="pageError"
        type="error"
        show-icon
        :closable="true"
        class="block-gap"
        @close="pageError = ''"
      />

      <div class="subject-bar">
        <span class="subject-label">选择学科</span>
        <el-select
          v-model="subjectId"
          class="subject-select"
          placeholder="请选择学科"
          @change="handleSubjectChange"
        >
          <el-option
            v-for="subject in subjects"
            :key="subject.id"
            :label="subject.name"
            :value="String(subject.id)"
          />
        </el-select>
        <el-tag v-if="currentRule" :type="currentRule.is_enabled ? 'success' : 'info'">
          {{ currentRule.is_enabled ? '已启用' : '已停用' }} · v{{ currentRule.version }}
        </el-tag>
        <el-tag v-else type="warning">未配置（按系统默认规则出卷）</el-tag>
      </div>

      <el-alert
        v-if="!subjects.length && !pageError"
        title="暂无学科，请先到学科管理创建学科"
        type="info"
        show-icon
        :closable="false"
        class="block-gap"
      />

      <el-alert
        v-if="currentRule"
        :title="`当前规则：${currentRule.name}（v${currentRule.version}），最近修改：${currentRule.updated_by_name || currentRule.created_by_name || '—'} ${formatDateTime(currentRule.updated_at || currentRule.created_at)}`"
        type="info"
        :closable="false"
        class="block-gap"
      />

      <template v-if="subjectId">
        <div class="rule-form">
          <div class="form-grid">
            <div class="form-item">
              <label class="form-label">规则名称</label>
              <el-input
                v-model="draft.name"
                maxlength="100"
                placeholder="请输入规则名称"
                :class="{ 'is-error': ruleFormFieldError('name') }"
              />
              <p v-if="ruleFormFieldError('name')" class="field-error">{{ ruleFormFieldError('name') }}</p>
            </div>

            <div class="form-item">
              <label class="form-label">每日总题数</label>
              <el-input-number
                v-model="draft.total_questions"
                class="total-input"
                :min="1"
                :max="MAX_TOTAL_QUESTIONS"
                :step="1"
                step-strictly
                controls-position="right"
              />
              <p v-if="ruleFormFieldError('total_questions')" class="field-error">
                {{ ruleFormFieldError('total_questions') }}
              </p>
            </div>
          </div>

          <div class="count-panel">
            <div class="count-head">
              <h4>题型数量</h4>
              <el-tag :type="typeSumOk ? 'success' : 'danger'" size="small">
                题型合计 {{ totals.typeTotal }} / 总题数 {{ Number.isNaN(totals.total) ? '—' : totals.total }}
              </el-tag>
            </div>
            <div class="count-grid">
              <div v-for="item in QUESTION_TYPE_META" :key="item.key" class="count-item">
                <span class="count-label">{{ item.label }}</span>
                <el-input-number
                  v-model="draft.type_counts[item.key]"
                  class="count-input"
                  :min="0"
                  :step="1"
                  step-strictly
                  controls-position="right"
                />
              </div>
            </div>
            <p v-if="ruleFormFieldError('type_counts')" class="field-error">
              {{ ruleFormFieldError('type_counts') }}
            </p>
          </div>

          <div class="count-panel">
            <div class="count-head">
              <h4>难度数量</h4>
              <el-tag :type="difficultySumOk ? 'success' : 'danger'" size="small">
                难度合计 {{ totals.difficultyTotal }} / 总题数 {{ Number.isNaN(totals.total) ? '—' : totals.total }}
              </el-tag>
            </div>
            <div class="count-grid">
              <div v-for="item in DIFFICULTY_META" :key="item.key" class="count-item">
                <span class="count-label">{{ item.label }}（难度 {{ item.key }}）</span>
                <el-input-number
                  v-model="draft.difficulty_counts[item.key]"
                  class="count-input"
                  :min="0"
                  :step="1"
                  step-strictly
                  controls-position="right"
                />
              </div>
            </div>
            <p v-if="ruleFormFieldError('difficulty_counts')" class="field-error">
              {{ ruleFormFieldError('difficulty_counts') }}
            </p>
          </div>

          <div class="form-grid">
            <div class="form-item">
              <label class="form-label">启用状态</label>
              <div class="switch-row">
                <el-switch
                  v-model="draft.is_enabled"
                  active-text="启用"
                  inactive-text="停用"
                />
                <span class="hint">停用后该学科恢复系统默认出卷方式</span>
              </div>
            </div>
            <div class="form-item">
              <label class="form-label">规则备注</label>
              <el-input
                v-model="draft.note"
                type="textarea"
                :rows="2"
                maxlength="500"
                show-word-limit
                placeholder="可选：说明规则配置目的"
              />
              <p v-if="ruleFormFieldError('note')" class="field-error">{{ ruleFormFieldError('note') }}</p>
            </div>
            <div class="form-item">
              <label class="form-label">本次修改说明（写入修改历史）</label>
              <el-input
                v-model="draft.change_note"
                maxlength="500"
                placeholder="可选：说明本次修改原因，便于审计追溯"
              />
              <p v-if="ruleFormFieldError('change_note')" class="field-error">{{ ruleFormFieldError('change_note') }}</p>
            </div>
            <div class="form-item">
              <label class="form-label">生效时间（可选）</label>
              <el-date-picker
                v-model="draft.effective_from"
                class="date-input"
                type="datetime"
                value-format="YYYY-MM-DDTHH:mm:ss"
                placeholder="留空表示立即生效"
              />
            </div>
            <div class="form-item">
              <label class="form-label">失效时间（可选）</label>
              <el-date-picker
                v-model="draft.effective_until"
                class="date-input"
                type="datetime"
                value-format="YYYY-MM-DDTHH:mm:ss"
                placeholder="留空表示长期有效"
              />
              <p v-if="ruleFormFieldError('effective_until')" class="field-error">
                {{ ruleFormFieldError('effective_until') }}
              </p>
            </div>
          </div>

          <div class="form-actions">
            <el-button
              type="primary"
              :loading="saving"
              :disabled="saving"
              @click="handleSave"
            >
              {{ isEditing ? '保存修改' : '创建规则' }}
            </el-button>
            <el-button :loading="previewLoading" :disabled="previewLoading" @click="handlePreview">
              只读预览
            </el-button>
            <span class="hint">预览只计算可用题量与缺口，不会生成试卷或写入数据</span>
          </div>
        </div>

        <el-alert
          v-if="previewError"
          :title="previewError"
          type="error"
          show-icon
          class="block-gap preview-alert"
          :closable="true"
          @close="previewError = ''"
        />

        <section v-if="preview" class="preview-panel">
          <div class="preview-head">
            <h4>{{ preview.subject_name }} · {{ preview.paper_date }} 规则预览（只读）</h4>
            <el-tag :type="preview.can_generate ? 'success' : 'danger'" size="large">
              {{ preview.can_generate ? '可满足，可按规则出卷' : '题库不足，无法按规则出卷' }}
            </el-tag>
          </div>
          <el-alert
            :title="preview.message"
            :type="preview.can_generate ? 'success' : 'warning'"
            show-icon
            :closable="false"
            class="block-gap"
          />
          <div class="preview-stats">
            <div class="preview-stat">
              <span class="stat-k">需抽题</span>
              <span class="stat-v">{{ preview.total_required }}</span>
            </div>
            <div class="preview-stat">
              <span class="stat-k">近 30 天可用题量</span>
              <span class="stat-v">{{ preview.available_total }}</span>
            </div>
            <div class="preview-stat">
              <span class="stat-k">近 30 天已用排除</span>
              <span class="stat-v">{{ preview.dedup_excluded }}</span>
            </div>
            <div class="preview-stat">
              <span class="stat-k">最多可满足</span>
              <span class="stat-v">{{ preview.max_assignable }}</span>
            </div>
            <div class="preview-stat" :class="{ danger: preview.missing_total > 0 }">
              <span class="stat-k">缺口</span>
              <span class="stat-v">{{ preview.missing_total }}</span>
            </div>
          </div>
          <el-alert
            v-if="preview.has_paper"
            :title="`${preview.paper_date} 已存在试卷 #${preview.paper_id}，修改规则不会影响已生成的试卷与历史答题`"
            type="info"
            show-icon
            :closable="false"
            class="block-gap"
          />

          <div class="preview-tables">
            <div class="preview-table-wrap">
              <h5>题型可用量与缺口</h5>
              <div class="mini-table-scroll">
                <table class="mini-table">
                  <thead>
                    <tr>
                      <th>题型</th>
                      <th>目标</th>
                      <th>可用</th>
                      <th>30 天已用</th>
                      <th>可抽</th>
                      <th>缺口</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="row in previewTypes" :key="row.key">
                      <td>{{ row.label }}</td>
                      <td>{{ row.target }}</td>
                      <td>{{ row.available }}</td>
                      <td>{{ row.used_excluded }}</td>
                      <td>{{ row.selected }}</td>
                      <td :class="{ 'cell-danger': row.missing > 0 }">{{ row.missing }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
            <div class="preview-table-wrap">
              <h5>难度可用量与缺口</h5>
              <div class="mini-table-scroll">
                <table class="mini-table">
                  <thead>
                    <tr>
                      <th>难度</th>
                      <th>目标</th>
                      <th>可用</th>
                      <th>30 天已用</th>
                      <th>可抽</th>
                      <th>缺口</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="row in previewDifficulties" :key="row.key">
                      <td>{{ row.label }}</td>
                      <td>{{ row.target }}</td>
                      <td>{{ row.available }}</td>
                      <td>{{ row.used_excluded }}</td>
                      <td>{{ row.selected }}</td>
                      <td :class="{ 'cell-danger': row.missing > 0 }">{{ row.missing }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </section>
      </template>
    </el-card>

    <el-drawer
      v-model="historyVisible"
      :size="drawerSize"
      title="规则修改历史"
      destroy-on-close
    >
      <div v-loading="historyLoading" class="history-body">
        <el-alert
          v-if="historyError"
          :title="historyError"
          type="error"
          show-icon
          :closable="false"
        />

        <el-empty
          v-if="!historyLoading && !historyError && !historyList.length"
          description="暂无修改历史"
        />

        <el-timeline v-else>
          <el-timeline-item
            v-for="log in historyList"
            :key="log.id"
            :timestamp="formatDateTime(log.created_at)"
            placement="top"
          >
            <div class="history-item">
              <div class="history-head">
                <el-tag size="small" effect="plain">{{ log.action_label }}</el-tag>
                <el-tag size="small" type="info">v{{ log.version }}</el-tag>
                <span class="hint">操作人：{{ log.operator_name || '—' }}</span>
              </div>
              <p v-if="log.note" class="history-note">修改说明：{{ log.note }}</p>
              <ul v-if="logChanges(log).length" class="change-list">
                <li v-for="(line, idx) in logChanges(log)" :key="idx">{{ line }}</li>
              </ul>
              <p v-else class="hint">无字段变化</p>
            </div>
          </el-timeline-item>
        </el-timeline>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.paper-rule-page {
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
.header-hint,
.hint {
  font-size: 12px;
  color: #909399;
}
.header-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.block-gap {
  margin-bottom: 12px;
}
.subject-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.subject-label {
  font-size: 13px;
  color: #606266;
}
.subject-select {
  width: 200px;
  max-width: 100%;
}
.rule-form {
  border: 1px solid #f0f2f5;
  border-radius: 8px;
  padding: 14px;
  background: #fafcff;
  min-width: 0;
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}
.form-item {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.form-label {
  font-size: 13px;
  color: #606266;
}
.total-input,
.date-input,
.count-input {
  width: 100%;
}
.switch-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-height: 32px;
}
.count-panel {
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
  background: #ffffff;
  min-width: 0;
}
.count-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.count-head h4 {
  margin: 0;
  font-size: 14px;
  color: #303133;
}
.count-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}
.count-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.count-label {
  font-size: 12px;
  color: #606266;
}
.field-error {
  margin: 0;
  font-size: 12px;
  color: #f56c6c;
  line-height: 1.4;
}
.form-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.preview-alert {
  margin-top: 12px;
}
.preview-panel {
  margin-top: 14px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 14px;
  background: #ffffff;
  min-width: 0;
}
.preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.preview-head h4 {
  margin: 0;
  font-size: 15px;
  color: #303133;
}
.preview-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}
.preview-stat {
  border: 1px solid #f0f2f5;
  border-radius: 6px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.preview-stat.danger {
  border-color: #fbc4c4;
  background: #fef0f0;
}
.stat-k {
  font-size: 12px;
  color: #909399;
}
.stat-v {
  font-size: 18px;
  font-weight: 600;
  color: #303133;
}
.preview-stat.danger .stat-v {
  color: #f56c6c;
}
.preview-tables {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 12px;
}
.preview-table-wrap {
  min-width: 0;
}
.preview-table-wrap h5 {
  margin: 0 0 6px;
  font-size: 13px;
  color: #303133;
}
.mini-table-scroll {
  width: 100%;
  overflow-x: auto;
}
.mini-table {
  width: 100%;
  min-width: 360px;
  border-collapse: collapse;
  font-size: 12px;
  color: #606266;
}
.mini-table th,
.mini-table td {
  border: 1px solid #ebeef5;
  padding: 6px 8px;
  text-align: center;
  white-space: nowrap;
}
.mini-table th {
  background: #f5f7fa;
  color: #303133;
  font-weight: 600;
}
.cell-danger {
  color: #f56c6c;
  font-weight: 600;
}
.history-body {
  min-height: 100px;
}
.history-item {
  min-width: 0;
}
.history-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.history-note {
  margin: 6px 0 0;
  font-size: 13px;
  color: #303133;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.change-list {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 12px;
  color: #606266;
  line-height: 1.6;
  word-break: break-word;
  overflow-wrap: anywhere;
}
@media (max-width: 600px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
  .preview-tables {
    grid-template-columns: 1fr;
  }
  .subject-select {
    width: 100%;
  }
}
</style>
