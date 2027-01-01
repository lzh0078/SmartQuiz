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
    <router-link to="/" class="header-brand" aria-label="SmartQuiz 智能刷题系统，返回首页">
      <div class="brand-logo">
        SQ
      </div>

      <div class="brand-info">
        <span class="brand-name">SmartQuiz</span>
        <span class="brand-description">智能刷题系统</span>
      </div>
    </router-link>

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
  color: inherit;
  text-decoration: none;
  border-radius: 8px;
}
.header-brand:focus-visible {
  outline: 2px solid #79bbff;
  outline-offset: 3px;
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

/* 6.9.67：窄屏顶栏适配——品牌名 + 截断用户名 + 退出按钮全部留在视口内 */
@media (max-width: 768px) {
  .app-header {
    gap: 8px;
    padding: 0 12px;
  }
  .header-brand {
    gap: 8px;
    flex-shrink: 0;
  }
  .brand-logo {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    font-size: 14px;
  }
  .brand-info {
    min-width: 0;
  }
  .brand-name {
    font-size: 16px;
    white-space: nowrap;
  }
  .brand-description {
    display: none;
  }
  .header-right {
    gap: 8px;
    min-width: 0;
    justify-content: flex-end;
  }
  .role-tag {
    display: none;
  }
  .user-name {
    max-width: 96px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 13px;
  }
  .header-right :deep(.el-button) {
    flex-shrink: 0;
    padding: 4px 8px;
  }
}
</style>
