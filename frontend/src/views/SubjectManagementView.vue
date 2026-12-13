<script setup>
import { ref, reactive, nextTick, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getSubjects,
  createSubject,
  updateSubject,
  deleteSubject,
} from '../api/subject'
import {
  extractApiErrorMessage,
  shouldRefreshAfterError,
  isAuthError,
} from '../utils/apiError'

const subjects = ref([])
const loading = ref(false)
const errorMessage = ref('')

// 新增 / 编辑弹窗
const dialogVisible = ref(false)
const dialogMode = ref('create')
const editingId = ref(null)
const submitting = ref(false)
const deleting = ref(false)
const formRef = ref(null)
const form = reactive({
  name: '',
  description: '',
  is_active: true,
})
const rules = {
  name: [
    { required: true, message: '请输入学科名称', trigger: 'blur' },
    { max: 100, message: '学科名称不能超过 100 个字符', trigger: 'blur' },
  ],
}

async function loadSubjects() {
  loading.value = true
  errorMessage.value = ''

  try {
    const data = await getSubjects()
    subjects.value = Array.isArray(data) ? data : []
  } catch (error) {
    errorMessage.value = `获取学科列表失败：${error.response?.status || error.message}`
    console.error('获取学科列表失败：', error)
  } finally {
    loading.value = false
  }
}

function resetForm() {
  form.name = ''
  form.description = ''
  form.is_active = true
  editingId.value = null
}

function openCreateDialog() {
  dialogMode.value = 'create'
  resetForm()
  dialogVisible.value = true
  nextTick(() => formRef.value?.clearValidate())
}

function openEditDialog(row) {
  dialogMode.value = 'edit'
  editingId.value = row.id
  form.name = row.name
  form.description = row.description || ''
  form.is_active = row.is_active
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
      name: form.name,
      description: form.description,
      is_active: form.is_active,
    }
    if (dialogMode.value === 'create') {
      await createSubject(payload)
      ElMessage.success('学科已新增')
    } else {
      await updateSubject(editingId.value, payload)
      ElMessage.success('学科已更新')
    }
    dialogVisible.value = false
    await loadSubjects()
  } catch (error) {
    const action = dialogMode.value === 'create' ? '新增学科失败' : '更新学科失败'
    const message = extractApiErrorMessage(error, action)
    ElMessage.error(message)
    if (isAuthError(error) || shouldRefreshAfterError(error)) {
      errorMessage.value = message
    }
    if (shouldRefreshAfterError(error)) {
      await loadSubjects()
    }
  } finally {
    submitting.value = false
  }
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除学科「${row.name}」吗？删除后不可恢复。`,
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
    await deleteSubject(row.id)
    ElMessage.success('学科已删除')
    await loadSubjects()
  } catch (error) {
    const message = extractApiErrorMessage(error, '删除学科失败')
    ElMessage.error(message)
    if (isAuthError(error) || shouldRefreshAfterError(error)) {
      errorMessage.value = message
    }
    if (shouldRefreshAfterError(error)) {
      await loadSubjects()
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
          <span class="page-title">学科管理</span>

          <div class="header-actions">
            <el-link
              type="primary"
              href="/admin/"
              target="_blank"
            >
              管理后台登录
            </el-link>
            <el-button @click="loadSubjects" :disabled="loading">
              刷新
            </el-button>
            <el-button type="primary" @click="openCreateDialog">
              新增学科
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

      <div class="table-info">
        <span>学科列表</span>
        <el-tag type="info">共 {{ subjects.length }} 个学科</el-tag>
      </div>

      <el-table
        v-loading="loading"
        :data="subjects"
        border
        stripe
        empty-text="暂无学科数据"
        style="width: 100%"
      >
        <el-table-column prop="id" label="ID" width="90" />
        <el-table-column prop="name" label="学科名称" min-width="160" />
        <el-table-column prop="description" label="学科描述" min-width="220" />
        <el-table-column prop="is_active" label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="row.is_active ? 'success' : 'info'">
              {{ row.is_active ? '启用' : '停用' }}
            </el-tag>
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
      :title="dialogMode === 'create' ? '新增学科' : '编辑学科'"
      width="500px"
      :close-on-click-modal="false"
    >
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="90px"
      >
        <el-form-item label="学科名称" prop="name">
          <el-input
            v-model="form.name"
            maxlength="100"
            show-word-limit
            placeholder="请输入学科名称"
          />
        </el-form-item>

        <el-form-item label="学科描述">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="3"
            placeholder="可选"
          />
        </el-form-item>

        <el-form-item label="是否启用">
          <el-switch v-model="form.is_active" />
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

.table-info {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
</style>
