<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getRegistrationInfo, initCsrf, register as apiRegister } from '../api/auth'
import { useAuth } from '../stores/auth'
import {
  describeRequestError,
  registrationUiState,
  validateRegisterForm,
} from '../utils/importRegistration'

const router = useRouter()
const { loginAction } = useAuth()

const ui = ref(registrationUiState(null))
const username = ref('')
const password = ref('')
const confirmPassword = ref('')
const inviteCode = ref('')
const errorMsg = ref('')
const submitting = ref(false)
const submitted = ref(false)

async function loadInfo() {
  try {
    ui.value = registrationUiState(await getRegistrationInfo())
  } catch (e) {
    errorMsg.value = describeRequestError(e, '读取注册配置失败')
  }
}

async function handleRegister() {
  errorMsg.value = ''
  const check = validateRegisterForm({
    username: username.value,
    password: password.value,
    confirmPassword: confirmPassword.value,
    inviteCode: inviteCode.value,
    needInvite: ui.value.needInvite,
  })
  if (!check.ok) {
    errorMsg.value = check.message
    return
  }
  submitting.value = true
  try {
    await initCsrf()
    await apiRegister(
      username.value.trim(),
      password.value,
      ui.value.needInvite ? inviteCode.value.trim() : undefined,
    )
    if (ui.value.needApproval) {
      // open 模式：is_active=False，还不能登录
      submitted.value = true
      ElMessage.success('已提交，等待管理员启用')
      return
    }
    // invite 模式：注册成功即启用，直接登录并回首页
    const user = await loginAction(username.value.trim(), password.value)
    if (!user) {
      errorMsg.value = '注册成功，但自动登录失败，请手动登录'
      router.replace('/login')
      return
    }
    ElMessage.success('注册成功')
    router.replace('/')
  } catch (e) {
    errorMsg.value = describeRequestError(e, '注册失败')
  } finally {
    submitting.value = false
  }
}

onMounted(loadInfo)
</script>

<template>
  <div class="register-page">
    <div class="register-card">
      <div class="register-brand">
        <div class="brand-logo">SQ</div>
        <div>
          <h1>SmartQuiz</h1>
          <p>智能刷题系统 · 注册</p>
        </div>
      </div>

      <el-alert
        v-if="submitted"
        title="已提交，等待管理员启用。启用后即可登录。"
        type="success"
        show-icon
        :closable="false"
        class="form-alert"
      />
      <el-alert
        v-else-if="ui.mode === 'closed'"
        title="当前未开放注册"
        type="warning"
        show-icon
        :closable="false"
        class="form-alert"
      />

      <el-form v-if="!submitted && ui.mode !== 'closed'" label-position="top" @submit.prevent="handleRegister">
        <el-form-item label="用户名">
          <el-input
            v-model="username"
            autocomplete="username"
            placeholder="3–20 位字母、数字或下划线"
            @keyup.enter="handleRegister"
          />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="password"
            type="password"
            autocomplete="new-password"
            show-password
            placeholder="至少 8 位，避免使用常见密码"
            @keyup.enter="handleRegister"
          />
        </el-form-item>
        <el-form-item label="确认密码">
          <el-input
            v-model="confirmPassword"
            type="password"
            autocomplete="new-password"
            show-password
            placeholder="再次输入密码"
            @keyup.enter="handleRegister"
          />
        </el-form-item>
        <el-form-item v-if="ui.needInvite" label="邀请码">
          <el-input
            v-model="inviteCode"
            placeholder="请输入邀请码"
            @keyup.enter="handleRegister"
          />
        </el-form-item>

        <el-alert
          v-if="errorMsg"
          :title="errorMsg"
          type="error"
          show-icon
          :closable="false"
          class="form-alert"
        />

        <el-button
          type="primary"
          class="register-button"
          :loading="submitting"
          @click="handleRegister"
        >
          注册
        </el-button>
      </el-form>

      <div class="register-footnote">
        <router-link to="/login">返回登录</router-link>
      </div>
    </div>
  </div>
</template>

<style scoped>
.register-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #263445 0%, #3a4a5f 100%);
}
.register-card {
  width: 400px;
  padding: 32px;
  background: #ffffff;
  border-radius: 12px;
  box-shadow: 0 12px 40px rgb(0 0 0 / 25%);
}
.register-brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 24px;
}
.register-brand h1 {
  margin: 0;
  font-size: 22px;
  color: #263445;
}
.register-brand p {
  margin: 2px 0 0;
  font-size: 12px;
  color: #909399;
}
.brand-logo {
  width: 46px;
  height: 46px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  background: #409eff;
  color: #ffffff;
  font-size: 18px;
  font-weight: 700;
}
.form-alert {
  margin-bottom: 12px;
}
.register-button {
  width: 100%;
  margin-top: 8px;
}
.register-footnote {
  margin-top: 20px;
  text-align: center;
  font-size: 12px;
  color: #909399;
}
</style>
