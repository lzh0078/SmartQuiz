<template>
  <el-dialog
    :model-value="modelValue"
    title="题目报错反馈"
    width="480px"
    @update:model-value="$emit('update:modelValue', $event)"
    @closed="resetForm"
  >
    <el-form label-width="90px">
      <el-form-item label="问题类型">
        <el-select v-model="reasonType" placeholder="请选择问题类型" style="width: 100%">
          <el-option
            v-for="opt in REASON_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="具体说明">
        <el-input
          v-model="detail"
          type="textarea"
          :rows="4"
          maxlength="500"
          show-word-limit
          placeholder="可补充说明（选填，最多 500 字）"
        />
      </el-form-item>
      <el-form-item label="建议答案">
        <el-input v-model="suggestedAnswer" placeholder="若答案有误，可填写建议答案（选填）" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="$emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="submit">提交反馈</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { reportQuestion } from '../api/question'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  questionId: { type: [Number, String], default: null },
})
const emit = defineEmits(['update:modelValue'])

const REASON_OPTIONS = [
  { value: 'stem', label: '题干有误' },
  { value: 'option', label: '选项有误' },
  { value: 'answer', label: '答案有误' },
  { value: 'explanation', label: '解析有误' },
  { value: 'image', label: '图片/公式显示异常' },
  { value: 'other', label: '其他' },
]

const reasonType = ref('other')
const detail = ref('')
const suggestedAnswer = ref('')
const submitting = ref(false)

function resetForm() {
  reasonType.value = 'other'
  detail.value = ''
  suggestedAnswer.value = ''
  submitting.value = false
}

// 每次打开都重置，避免上一次的残留内容
watch(
  () => props.modelValue,
  (open) => {
    if (open) resetForm()
  },
)

async function submit() {
  if (!props.questionId) return
  submitting.value = true
  try {
    const res = await reportQuestion(props.questionId, {
      reason_type: reasonType.value,
      detail: detail.value,
      suggested_answer: suggestedAnswer.value,
    })
    if (res && res.code === 'REPORT_EXISTS') {
      ElMessage.info('该题你已提交过反馈')
    } else {
      ElMessage.success('已提交，感谢反馈')
    }
    emit('update:modelValue', false)
  } catch (e) {
    const data = e && e.response && e.response.data
    if (data && data.code === 'REPORT_EXISTS') {
      ElMessage.info('该题你已提交过反馈')
      emit('update:modelValue', false)
    } else {
      const msg = data && (data.detail || data.reason_type)
      ElMessage.error(Array.isArray(msg) ? msg.join('；') : msg || '提交失败，请稍后重试')
    }
  } finally {
    submitting.value = false
  }
}
</script>
