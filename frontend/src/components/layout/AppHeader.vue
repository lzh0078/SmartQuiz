<script setup>
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuth } from '../../stores/auth'

const router = useRouter()
const { user, isAdmin, logoutAction } = useAuth()

async function handleLogout() {
  await logoutAction()
  ElMessage.success('已退出登录')
  router.replace('/login')
}
</script>

<template>
  <header class="app-header">
    <div class="header-brand">
      <div class="brand-logo">
        SQ
      </div>

      <div class="brand-info">
        <span class="brand-name">SmartQuiz</span>
        <span class="brand-description">智能刷题系统</span>
      </div>
    </div>

    <div class="header-right">
      <template v-if="user">
        <el-tag :type="isAdmin ? 'warning' : 'success'" effect="plain" class="role-tag">
          {{ isAdmin ? '管理员' : '答题用户' }}
        </el-tag>
        <span class="user-name">{{ user.display_name || user.username }}</span>
        <el-button size="small" text bg @click="handleLogout">退出</el-button>
      </template>
      <el-tag v-else type="info" effect="plain">
        未登录
      </el-tag>
    </div>
  </header>
</template>

<style scoped>
.app-header {
  height: 64px;
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: #263445;
  color: #ffffff;
  box-shadow: 0 2px 8px rgb(0 0 0 / 12%);
}
.header-brand {
  display: flex;
  align-items: center;
  gap: 12px;
}
.brand-logo {
  width: 38px;
  height: 38px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 9px;
  background: #409eff;
  color: #ffffff;
  font-size: 16px;
  font-weight: 700;
}
.brand-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.brand-name {
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.5px;
}
.brand-description {
  color: #c0cbd8;
  font-size: 11px;
}
.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.user-name {
  font-size: 14px;
  color: #e6edf5;
}
.role-tag {
  margin-right: 2px;
}
</style>
