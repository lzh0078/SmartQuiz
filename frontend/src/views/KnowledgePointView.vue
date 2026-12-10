<script setup>
import { ref, reactive, computed, nextTick, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getSubjects } from '../api/subject'
import {
  getKnowledgePoints,
  createKnowledgePoint,
  updateKnowledgePoint,
  deleteKnowledgePoint,
} from '../api/knowledgePoint'
import {
  extractApiErrorMessage,
  shouldRefreshAfterError,
  isAuthError,
} from '../utils/apiError'

// 学科数据
const subjects = ref([])
const subjectsLoading = ref(false)

// 知识点数据
const knowledgePoints = ref([])
const knowledgePointsLoading = ref(false)

// 当前选择的学科
const selectedSubjectId = ref('')

// 错误信息
const errorMessage = ref('')

// 新增 / 编辑弹窗
const dialogVisible = ref(false)
const dialogMode = ref('create')
const editingId = ref(null)
const submitting = ref(false)
const deleting = ref(false)
const formRef = ref(null)
const form = reactive({
  subject: '',
  name: '',
  parent: null,
})
const rules = {
  name: [
    { required: true, message: '请输入知识点名称', trigger: 'blur' },
    { max: 150, message: '知识点名称不能超过 150 个字符', trigger: 'blur' },
  ],
}

// 收集某节点的所有后代 ID（含多层），用于编辑时排除整个子树
function collectDescendantIds(points, rootId) {
  const childrenMap = new Map()
  for (const point of points) {
    if (point.parent == null) {
      continue
    }
    if (!childrenMap.has(point.parent)) {
      childrenMap.set(point.parent, [])
    }
    childrenMap.get(point.parent).push(point.id)
  }

  const result = new Set()
  const stack = [rootId]
  while (stack.length > 0) {
    const currentId = stack.pop()
    const children = childrenMap.get(currentId) || []
    for (const childId of children) {
      if (!result.has(childId)) {
        result.add(childId)
        stack.push(childId)
      }
    }
  }
  return result
}

// 父级候选：仅当前学科；编辑时排除自身及所有后代，避免形成循环
const parentOptions = computed(() => {
  if (!selectedSubjectId.value) {
    return []
  }
  const points = knowledgePoints.value.filter(
    (point) => point.subject === selectedSubjectId.value,
  )
  if (dialogMode.value !== 'edit' || !editingId.value) {
    return points
  }
  const excluded = collectDescendantIds(points, editingId.value)
  excluded.add(editingId.value)
  return points.filter((point) => !excluded.has(point.id))
})

async function loadSubjects() {
  subjectsLoading.value = true
  errorMessage.value = ''

  try {
    const data = await getSubjects()
    subjects.value = Array.isArray(data) ? data : []
  } catch (error) {
    errorMessage.value = `获取学科列表失败：${error.response?.status || error.message}`
    console.error('获取学科列表失败：', error)
  } finally {
    subjectsLoading.value = false
  }
}

async function loadKnowledgePoints() {
  errorMessage.value = ''
  knowledgePoints.value = []

  if (!selectedSubjectId.value) {
    return
  }

  knowledgePointsLoading.value = true

  try {
    const data = await getKnowledgePoints(selectedSubjectId.value)
    knowledgePoints.value = Array.isArray(data) ? data : []
  } catch (error) {
    errorMessage.value = `获取知识点失败：${error.response?.status || error.message}`
    console.error('获取知识点失败：', error)
  } finally {
    knowledgePointsLoading.value = false
  }
}

function handleSubjectChange() {
  form.parent = null
  loadKnowledgePoints()
}

function openCreateDialog() {
  dialogMode.value = 'create'
  editingId.value = null
  form.subject = selectedSubjectId.value
  form.name = ''
  form.parent = null
  dialogVisible.value = true
  nextTick(() => formRef.value?.clearValidate())
}

function openEditDialog(row) {
  dialogMode.value = 'edit'
  editingId.value = row.id
  form.subject = row.subject
  form.name = row.name
  form.parent = row.parent ?? null
  dialogVisible.value = true
  nextTick(() => formRef.value?.clearValidate())
}

async function submitForm() {
  if (!formRef.value || submitting.value) {
    return
  }
  try {
    await formRef.value.validate()
  } catch {
    return
  }

  submitting.value = true
  try {
    const payload = {
      subject: form.subject,
      name: form.name,
      parent: form.parent ?? null,
    }
    if (dialogMode.value === 'create') {
      await createKnowledgePoint(payload)
      ElMessage.success('知识点已新增')
    } else {
      await updateKnowledgePoint(editingId.value, payload)
      ElMessage.success('知识点已更新')
    }
    dialogVisible.value = false
    await loadKnowledgePoints()
  } catch (error) {
    const action =
      dialogMode.value === 'create' ? '新增知识点失败' : '更新知识点失败'
    const message = extractApiErrorMessage(error, action)
    ElMessage.error(message)
    if (isAuthError(error) || shouldRefreshAfterError(error)) {
      errorMessage.value = message
    }
    if (shouldRefreshAfterError(error)) {
      await loadKnowledgePoints()
    }
  } finally {
    submitting.value = false
  }
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除知识点「${row.name}」吗？删除后不可恢复。`,
      '删除确认',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }

  if (deleting.value) {
    return
  }
  deleting.value = true
  try {
    await deleteKnowledgePoint(row.id)
    ElMessage.success('知识点已删除')
    await loadKnowledgePoints()
  } catch (error) {
    const message = extractApiErrorMessage(error, '删除知识点失败')
    ElMessage.error(message)
    if (isAuthError(error) || shouldRefreshAfterError(error)) {
      errorMessage.value = message
    }
    if (shouldRefreshAfterError(error)) {
      await loadKnowledgePoints()
    }
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  loadSubjects()
})
</script>

<template>
  <div class="page-container">
    <el-card shadow="hover">
      <template #header>
        <div class="card-header">
          <span class="page-title">知识点管理</span>

          <div class="header-actions">
            <el-link
              type="primary"
              href="/admin/"
              target="_blank"
            >
              管理后台登录
            </el-link>
            <el-button
              :loading="knowledgePointsLoading"
              :disabled="!selectedSubjectId"
              @click="loadKnowledgePoints"
            >
              刷新知识点
            </el-button>
            <el-button
              type="primary"
              :disabled="!selectedSubjectId"
              @click="openCreateDialog"
            >
              新增知识点
            </el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        :closable="true"
        @close="errorMessage = ''"
      />

      <div class="filter-row">
        <span class="filter-label">所属学科：</span>

        <el-select
          v-model="selectedSubjectId"
          placeholder="请选择学科"
          clearable
          filterable
          :loading="subjectsLoading"
          :disabled="subjectsLoading"
          style="width: 280px"
          @change="handleSubjectChange"
        >
          <el-option
            v-for="subject in subjects"
            :key="subject.id"
            :label="subject.name"
            :value="subject.id"
          />
        </el-select>

        <el-tag type="info">
          共 {{ knowledgePoints.length }} 个知识点
        </el-tag>
      </div>

      <el-table
        v-loading="knowledgePointsLoading"
        :data="knowledgePoints"
        border
        stripe
        empty-text="请选择学科，或当前学科暂无知识点"
        style="width: 100%"
      >
        <el-table-column prop="id" label="ID" width="90" />
        <el-table-column
          prop="name"
          label="知识点名称"
          min-width="180"
        />
        <el-table-column
          prop="subject"
          label="所属学科 ID"
          width="140"
        />
        <el-table-column
          prop="parent"
          label="父级知识点 ID"
          width="160"
        >
          <template #default="{ row }">
            {{ row.parent ?? '无' }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link @click="openEditDialog(row)">
              编辑
            </el-button>
            <el-button
              type="danger"
              link
              :disabled="deleting"
              @click="handleDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="dialogMode === 'create' ? '新增知识点' : '编辑知识点'"
      width="520px"
      :close-on-click-modal="false"
    >
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="110px"
      >
        <el-form-item label="所属学科">
          <el-select
            v-model="form.subject"
            disabled
            style="width: 100%"
          >
            <el-option
              v-for="subject in subjects"
              :key="subject.id"
              :label="subject.name"
              :value="subject.id"
            />
          </el-select>
        </el-form-item>

        <el-form-item label="知识点名称" prop="name">
          <el-input
            v-model="form.name"
            maxlength="150"
            show-word-limit
            placeholder="请输入知识点名称"
          />
        </el-form-item>

        <el-form-item label="父级知识点">
          <el-select
            v-model="form.parent"
            clearable
            filterable
            placeholder="无父级（顶层知识点）"
            style="width: 100%"
          >
            <el-option
              v-for="point in parentOptions"
              :key="point.id"
              :label="`#${point.id} ${point.name}`"
              :value="point.id"
            />
          </el-select>
          <div class="form-tip">
            仅显示当前学科的知识点；编辑时已排除自身及其后代。
          </div>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">
          {{ dialogMode === 'create' ? '确认新增' : '确认更新' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-container {
  width: 100%;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.header-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.page-title {
  font-size: 18px;
  font-weight: 600;
}

.filter-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
}

.filter-label {
  font-size: 14px;
  color: var(--el-text-color-regular);
}

.form-tip {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
