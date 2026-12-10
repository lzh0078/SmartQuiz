<script setup>
import AppHeader from '../components/layout/AppHeader.vue'
import AppSidebar from '../components/layout/AppSidebar.vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()

// 窄屏导航条菜单（替代被隐藏的侧栏），权限过滤沿用与侧栏一致的可见项。
const mobileNavItems = [
  { title: '首页', path: '/' },
  { title: '每日试卷', path: '/daily-paper' },
  { title: '错题本', path: '/wrong-book' },
]

function navigate(path) {
  if (route.path !== path) router.push(path)
}
</script>

<template>
  <div class="main-layout">
    <AppHeader />

    <!-- 窄屏顶部导航条：侧栏隐藏后保留首页/每日试卷入口 -->
    <nav class="mobile-nav">
      <button
        v-for="item in mobileNavItems"
        :key="item.path"
        type="button"
        class="mobile-nav-item"
        :class="{ active: route.path === item.path }"
        @click="navigate(item.path)"
      >
        {{ item.title }}
      </button>
    </nav>

    <div class="layout-body">
      <AppSidebar />

      <main class="main-content">
        <div class="content-inner">
          <router-view />
        </div>
      </main>
    </div>
  </div>
</template>

<style scoped>
.main-layout {
  width: 100%;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.layout-body {
  flex: 1;
  min-height: 0;
  display: flex;
}

.main-content {
  flex: 1;
  min-width: 0;
  min-height: 0;
  padding: 24px;
  overflow: auto;
}

.content-inner {
  width: 100%;
  max-width: 1440px;
  margin: 0 auto;
}

.mobile-nav {
  display: none;
}

@media (max-width: 768px) {
  .mobile-nav {
    display: flex;
    flex-shrink: 0;
    gap: 4px;
    padding: 6px 8px;
    background: #ffffff;
    border-bottom: 1px solid #e4e7ed;
  }

  .mobile-nav-item {
    flex: 1;
    min-height: 40px;
    padding: 6px 10px;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: #606266;
    font-size: 14px;
    cursor: pointer;
  }

  .mobile-nav-item.active {
    background: #ecf5ff;
    color: #409eff;
    font-weight: 600;
  }

  .main-content {
    padding: 12px;
  }
}
</style>
