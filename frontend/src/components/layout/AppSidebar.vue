<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../../stores/auth'

const router = useRouter()
const route = useRoute()
const { isAdmin } = useAuth()

const baseMenuItems = [
  { title: '首页', path: '/', icon: 'House' },
  { title: '每日试卷', path: '/daily-paper', icon: 'Document' },
  { title: '错题本', path: '/wrong-book', icon: 'Tickets' },
]

const adminMenuItems = [
  { title: '题库管理', path: '/questions', icon: 'Collection' },
  { title: '学科管理', path: '/subjects', icon: 'Reading' },
  { title: '知识点管理', path: '/knowledge-points', icon: 'Share' },
  { title: '导入管理', path: '/imports', icon: 'Upload' },
  { title: 'API 测试', path: '/api-test', icon: 'Connection' },
]

// 普通用户只看到首页与每日试卷；管理员额外看到管理菜单。
const menuItems = computed(() =>
  isAdmin.value ? [...baseMenuItems, ...adminMenuItems] : baseMenuItems,
)

function navigate(path) {
  if (route.path !== path) {
    router.push(path)
  }
}
</script>

<template>
  <aside class="app-sidebar">
    <div class="sidebar-heading">
      功能导航
    </div>

    <el-menu
      :default-active="route.path"
      class="sidebar-menu"
      :router="false"
    >
      <el-menu-item
        v-for="item in menuItems"
        :key="item.path"
        :index="item.path"
        @click="navigate(item.path)"
      >
        <el-icon>
          <component :is="item.icon" />
        </el-icon>

        <span>{{ item.title }}</span>
      </el-menu-item>
    </el-menu>

    <div class="sidebar-footer">
      SmartQuiz V1.0
    </div>
  </aside>
</template>

<style scoped>
.app-sidebar {
  width: 220px;
  min-width: 220px;
  height: 100%;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border-right: 1px solid #e4e7ed;
}
.sidebar-heading {
  padding: 22px 20px 12px;
  color: #909399;
  font-size: 12px;
  font-weight: 600;
}
.sidebar-menu {
  flex: 1;
  border-right: none;
}
.sidebar-menu :deep(.el-menu-item) {
  height: 50px;
  margin: 3px 10px;
  border-radius: 6px;
}
.sidebar-menu :deep(.el-menu-item.is-active) {
  background: #ecf5ff;
  color: #409eff;
  font-weight: 600;
}
.sidebar-footer {
  padding: 16px;
  border-top: 1px solid #f0f2f5;
  color: #a8abb2;
  font-size: 12px;
  text-align: center;
}

/* 窄屏隐藏固定侧栏，恢复答题页可用宽度；导航由 MainLayout 顶部导航条承担 */
@media (max-width: 768px) {
  .app-sidebar {
    display: none;
  }
}
</style>
