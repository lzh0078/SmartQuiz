<script setup>
import { ref, onMounted } from 'vue'
import { getSubjects } from '../api/subject'
import { getKnowledgePoints } from '../api/knowledgePoint'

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

// 获取学科列表
async function loadSubjects() {
  subjectsLoading.value = true
  errorMessage.value = ''

  try {
    subjects.value = await getSubjects()
  } catch (error) {
    errorMessage.value = `获取学科列表失败：${error.response?.status || error.message}`
    console.error(error)
  } finally {
    subjectsLoading.value = false
  }
}

// 选择学科后获取对应知识点
async function handleSubjectChange(subjectId) {
  knowledgePoints.value = []

  if (!subjectId) {
    return
  }

  knowledgePointsLoading.value = true
  errorMessage.value = ''

  try {
    knowledgePoints.value = await getKnowledgePoints(subjectId)
  } catch (error) {
    errorMessage.value = `获取知识点失败：${error.response?.status || error.message}`
    console.error(error)
  } finally {
    knowledgePointsLoading.value = false
  }
}

// 页面加载时获取学科
onMounted(() => {
  loadSubjects()
})
</script>

<template>
  <main class="app-container">
    <el-card shadow="hover">
      <template #header>
        <div class="card-header">
          <span>SmartQuiz 前后端联通测试</span>
          <el-tag type="success">API 测试</el-tag>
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

      <section class="test-section">
        <h3>一、学科列表</h3>

        <div class="subject-row">
          <el-select
            v-model="selectedSubjectId"
            placeholder="请选择学科"
            clearable
            filterable
            :loading="subjectsLoading"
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

          <el-button
            type="primary"
            :loading="subjectsLoading"
            @click="loadSubjects"
          >
            刷新学科
          </el-button>
        </div>

        <el-table
          v-loading="subjectsLoading"
          :data="subjects"
          border
          stripe
          empty-text="暂无学科数据"
          style="width: 100%"
        >
          <el-table-column prop="id" label="ID" width="90" />
          <el-table-column prop="name" label="学科名称" />
          <el-table-column prop="description" label="学科描述" />
          <el-table-column prop="is_active" label="是否启用" width="120">
            <template #default="{ row }">
              <el-tag :type="row.is_active ? 'success' : 'info'">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>

        <el-text type="info">
          共获取 {{ subjects.length }} 个学科
        </el-text>
      </section>

      <el-divider />

      <section class="test-section">
        <h3>二、知识点列表</h3>

        <el-table
          v-loading="knowledgePointsLoading"
          :data="knowledgePoints"
          border
          stripe
          empty-text="请选择学科，或当前学科暂无知识点"
          style="width: 100%"
        >
          <el-table-column prop="id" label="ID" width="90" />
          <el-table-column prop="name" label="知识点名称" />
          <el-table-column prop="subject" label="所属学科 ID" width="140" />
          <el-table-column prop="parent" label="父级知识点 ID" width="160">
            <template #default="{ row }">
              {{ row.parent ?? '无' }}
            </template>
          </el-table-column>
        </el-table>

        <el-text type="info">
          共获取 {{ knowledgePoints.length }} 个知识点
        </el-text>
      </section>
    </el-card>
  </main>
</template>

<style scoped>
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  font-size: 18px;
  font-weight: 600;
}

.test-section {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 16px;
}

.test-section h3 {
  margin: 0;
  font-size: 16px;
}

.subject-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
</style>
