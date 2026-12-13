import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import 'element-plus/dist/index.css'
import './style.css'
import App from './App.vue'
import router from './router'
import { setAuthHandlers } from './api/request'
import { useAuth } from './stores/auth'

const app = createApp(App)
// 注册 Element Plus 全部图标
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}
// 注册 Element Plus，并设置中文语言环境
app.use(ElementPlus, {
  locale: zhCn,
})

const { clearUser } = useAuth()

// 注册认证响应处理器，避免 request.js 与 stores/auth.js 循环依赖。
// 401（会话过期）：清身份并跳转登录；不动 localStorage（本就不存凭据）。
// 403：权限拒绝或 CSRF 失败，均不清空有效会话，交由页面自行提示。
setAuthHandlers({
  onUnauthorized: () => {
    clearUser()
    if (router.currentRoute.value.name !== 'Login') {
      router.replace({
        path: '/login',
        query: { redirect: router.currentRoute.value.fullPath },
      })
    }
  },
  onForbidden: () => {
    // 不自动清会话；403 由具体页面按响应 code 处理。
  },
})

// 注册 Vue Router
app.use(router)
app.mount('#app')
