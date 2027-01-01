<script setup>
import { computed, ref } from 'vue'
import AppHeader from '../components/layout/AppHeader.vue'
import AppSidebar from '../components/layout/AppSidebar.vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'
import {
  baseMenuItems,
  buildMenuItems,
} from '../utils/menu'

const route = useRoute()
const router = useRouter()
const { isAdmin } = useAuth()

// 菜单定义唯一来源：底部 tab 固定前 3 项核心入口 + 「更多」；抽屉列全部有权限项。
// 6.9.42：新增的「我的反馈」等入口放在「更多」抽屉，避免底部 tab 在窄屏被挤压。
const TAB_COUNT = 3
const mobileTabs = baseMenuItems.slice(0, TAB_COUNT)
const allMenuItems = computed(() => buildMenuItems(isAdmin.value))
const moreDrawerVisible = ref(false)
const moreActive = computed(() => {
  const inTabs = mobileTabs.some(item => item.path === route.path)
  if (inTabs) return false
  return allMenuItems.value.some(item => item.path === route.path)
})

function isActive(path) {
  return route.path === path
}

function navigate(path) {
  moreDrawerVisible.value = false
  if (route.path !== path) router.push(path)
}
</script>

<template>
  <div class="main-layout">
    <a class="skip-link" href="#main-content">跳到主要内容</a>
    <AppHeader />

    <!-- 窄屏底部 tab：侧栏隐藏后保证所有有权限的页面都可达 -->
    <nav class="mobile-tabbar" aria-label="主导航">
      <button
        v-for="item in mobileTabs"
        :key="item.path"
        type="button"
        class="mobile-tab"
        :class="{ active: isActive(item.path) }"
        :aria-current="isActive(item.path) ? 'page' : undefined"
        @click="navigate(item.path)"
      >
        <el-icon><component :is="item.icon" /></el-icon>
        <span>{{ item.title }}</span>
      </button>
      <button
        type="button"
        class="mobile-tab"
        :class="{ active: moreActive }"
        aria-label="更多功能"
        aria-haspopup="dialog"
        :aria-expanded="moreDrawerVisible"
        @click="moreDrawerVisible = true"
      >
        <el-icon><More /></el-icon>
        <span>更多</span>
      </button>
    </nav>

    <!-- 「更多」抽屉：列出 buildMenuItems(isAdmin) 的全部项，点击后关闭并跳转 -->
    <el-drawer
      v-model="moreDrawerVisible"
      direction="btt"
      size="60%"
      title="全部功能"
      class="mobile-more-drawer"
    >
      <div class="drawer-menu">
        <button
          v-for="item in allMenuItems"
          :key="item.path"
          type="button"
          class="drawer-menu-item"
          :class="{ active: isActive(item.path) }"
          :aria-current="isActive(item.path) ? 'page' : undefined"
          @click="navigate(item.path)"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.title }}</span>
          <el-icon class="drawer-arrow"><ArrowRight /></el-icon>
        </button>
      </div>
    </el-drawer>

    <div class="layout-body">
      <AppSidebar />

      <main id="main-content" class="main-content" tabindex="-1">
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

/* 6.9.67 无障碍：键盘首个 Tab 可跳过导航直达主内容；视觉隐藏、聚焦时浮现 */
.skip-link {
  position: absolute;
  left: 12px;
  top: -60px;
  z-index: 3000;
  padding: 8px 14px;
  border-radius: 6px;
  background: #409eff;
  color: #ffffff;
  font-size: 14px;
  line-height: 1.4;
  text-decoration: none;
  box-shadow: 0 4px 12px rgb(0 0 0 / 20%);
  transition: top 0.15s ease;
}
.skip-link:focus {
  top: 12px;
  outline: 2px solid #ffffff;
  outline-offset: 2px;
}
.main-content:focus {
  outline: none;
}

/* 桌面布局保持原样：窄屏导航容器默认不渲染 */
.mobile-tabbar {
  display: none;
}

@media (max-width: 768px) {
  .mobile-tabbar {
    display: flex;
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    /* 6.9.31 A：必须低于 el-dialog/el-drawer（2000 起），否则 tab 栏盖住弹窗 footer
       的「上一题/下一题」。只改层级，不动布局/高度/安全区。 */
    z-index: 1000;
    box-sizing: border-box;
    height: calc(56px + env(safe-area-inset-bottom));
    padding-bottom: env(safe-area-inset-bottom);
    background: #ffffff;
    border-top: 1px solid #e4e7ed;
    box-shadow: 0 -2px 8px rgba(0, 0, 0, 0.06);
  }

  .mobile-tab {
    flex: 1;
    min-width: 0;
    min-height: 56px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 2px;
    padding: 0 2px;
    border: none;
    background: transparent;
    color: #606266;
    font-size: 11px;
    cursor: pointer;
  }

  .mobile-tab .el-icon {
    font-size: 18px;
  }

  .mobile-tab.active {
    color: #409eff;
    font-weight: 600;
  }

  /* 主内容底部留白，避免最后一行被固定 tab 栏遮挡 */
  .main-content {
    padding: 12px;
    padding-bottom: calc(76px + env(safe-area-inset-bottom));
  }

  .drawer-menu {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .drawer-menu-item {
    width: 100%;
    min-height: 48px;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 0 12px;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: #303133;
    font-size: 15px;
    text-align: left;
    cursor: pointer;
  }

  .drawer-menu-item.active {
    background: #ecf5ff;
    color: #409eff;
    font-weight: 600;
  }

  .drawer-arrow {
    margin-left: auto;
    color: #c0c4cc;
  }
}
</style>

<!-- 抽屉被 teleport 到 body，样式必须非 scoped -->
<style>
@media (max-width: 768px) {
  .mobile-more-drawer.el-drawer {
    /* 抽屉层级（2000+）高于 tab 栏（1000）；底边上移一个 tab 栏高度，
       使抽屉本体不压住 tab 栏（遮罩会盖住 tab，符合预期）。 */
    bottom: calc(56px + env(safe-area-inset-bottom)) !important;
    border-radius: 12px 12px 0 0;
  }

  .mobile-more-drawer .el-drawer__body {
    padding: 0 12px calc(16px + env(safe-area-inset-bottom));
  }
}
</style>
