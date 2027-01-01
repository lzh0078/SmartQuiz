<script setup>
import { nextTick, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuth } from '../stores/auth'
import { getRegistrationInfo } from '../api/auth'
import { registrationUiState } from '../utils/importRegistration'

const router = useRouter()
const route = useRoute()
const { loginAction, loading } = useAuth()

const username = ref('')
const password = ref('')
const usernameInput = ref(null)
const errorMsg = ref('')
// 6.9.25：注册入口由后端 registration-info 决定，前端不硬编码开关
const registration = ref(registrationUiState(null))

async function handleLogin() {
  errorMsg.value = ''
  if (!username.value || !password.value) {
    errorMsg.value = '请输入用户名和密码'
    return
  }
  try {
    const user = await loginAction(username.value, password.value)
    if (!user) {
      errorMsg.value = '登录失败，请检查用户名和密码'
      return
    }
    ElMessage.success('登录成功')
    const redirect = route.query.redirect
    router.replace(redirect && typeof redirect === 'string' ? redirect : '/')
  } catch (e) {
    const status = e && e.response && e.response.status
    if (status === 429) {
      // 6.9.6 登录失败限速：固定文案，不展示后端 detail。
      errorMsg.value = '尝试过于频繁，请稍后再试'
      return
    }
    const data = e && e.response && e.response.data
    errorMsg.value = (data && data.detail) || '登录失败，请检查用户名和密码'
  }
}

onMounted(async () => {
  // 6.9.67：进入登录页自动聚焦用户名输入框，减少移动端/键盘操作成本
  nextTick(() => usernameInput.value?.focus?.())
  try {
    registration.value = registrationUiState(await getRegistrationInfo())
  } catch (e) {
    // 配置接口不可用时保守回退为 closed，不显示注册入口
    registration.value = registrationUiState(null)
  }
})
</script>

<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-brand">
        <div class="brand-logo">SQ</div>
        <div>
          <h1>SmartQuiz</h1>
          <p>智能刷题系统 · 登录</p>
        </div>
      </div>

      <el-form label-position="top" @submit.prevent="handleLogin">
        <el-form-item label="用户名">
          <el-input
            ref="usernameInput"
            v-model="username"
            autocomplete="username"
            placeholder="请输入用户名"
            @keyup.enter="handleLogin"
          />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="password"
            type="password"
            autocomplete="current-password"
            show-password
            placeholder="请输入密码"
            @keyup.enter="handleLogin"
          />
        </el-form-item>

        <el-alert
          v-if="errorMsg"
          :title="errorMsg"
          type="error"
          show-icon
          :closable="false"
          role="alert"
          class="login-error"
        />

        <el-button
          type="primary"
          class="login-button"
          :loading="loading"
          @click="handleLogin"
        >
          登录
        </el-button>
      </el-form>

      <div class="login-footnote">
        <span>{{ registration.footnote }}</span>
        <router-link v-if="registration.showRegisterLink" to="/register" class="register-link">
          注册账号
        </router-link>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  box-sizing: border-box;
  padding: 24px 16px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #263445 0%, #3a4a5f 100%);
}
.login-card {
  width: 100%;
  max-width: 380px;
  padding: 32px;
  background: #ffffff;
  border-radius: 14px;
  box-shadow: 0 16px 48px rgb(0 0 0 / 28%);
}
.login-brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 24px;
}
.login-brand h1 {
  margin: 0;
  font-size: 22px;
  color: #263445;
}
.login-brand p {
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
  background: linear-gradient(135deg, #409eff 0%, #2b7de9 100%);
  box-shadow: 0 6px 16px rgb(64 158 255 / 35%);
  color: #ffffff;
  font-size: 18px;
  font-weight: 700;
}
.login-button {
  width: 100%;
  margin-top: 8px;
}
.login-error {
  margin-bottom: 12px;
}
.login-footnote {
  margin-top: 20px;
  text-align: center;
  font-size: 12px;
  color: #a8abb2;
}
.register-link {
  display: inline-block;
  margin-left: 8px;
  color: #409eff;
  text-decoration: none;
}
.register-link:hover,
.register-link:focus-visible {
  text-decoration: underline;
}
@media (max-width: 768px) {
  .login-card {
    padding: 24px 20px;
  }
}
</style>
