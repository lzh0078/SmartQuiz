import { computed, ref } from 'vue'
import { getMe, initCsrf, login as apiLogin, logout as apiLogout } from '../api/auth'

// 单例认证状态：不以 localStorage 的 is_staff 作为可信来源，
// 身份只来自后端 /api/auth/me/，权限展示只读后端返回的 user 字段。
const user = ref(null)
const initialized = ref(false)
const loading = ref(false)

const isAuthenticated = computed(() => !!user.value)
const isAdmin = computed(() => !!user.value && user.value.is_staff === true)

/**
 * 初始化认证状态：先取 CSRF Cookie，再用 /auth/me/ 恢复会话。
 * 无论成功失败都置 initialized=true，供路由守卫等待。
 * 不在 localStorage 保存任何身份/权限字段。
 */
async function initAuth() {
  if (initialized.value) return user.value
  loading.value = true
  try {
    await initCsrf()
  } catch (e) {
    // CSRF 初始化失败不阻断身份探测，后续写操作会再次获取。
  }
  try {
    const me = await getMe()
    user.value = me && me.user ? me.user : null
  } catch (e) {
    user.value = null
  } finally {
    loading.value = false
    initialized.value = true
  }
  return user.value
}

/** 登录：成功后以后端返回的 user 为准设置身份。 */
async function loginAction(username, password) {
  loading.value = true
  try {
    // 登录前先初始化 CSRF Cookie，满足登录接口的 CSRF 校验。
    try {
      await initCsrf()
    } catch (e) {
      // initAuth 通常已取过；此处失败仍继续，由后端返回明确错误。
    }
    const data = await apiLogin(username, password)
    user.value = data && data.user ? data.user : null
    initialized.value = true
    return user.value
  } finally {
    loading.value = false
  }
}

/** 退出：调后端销毁 Session，随后清理前端状态（不依赖响应内容）。 */
async function logoutAction() {
  try {
    await apiLogout()
  } catch (e) {
    // 即使后端退出失败（如会话已过期），本地状态也必须清除。
  } finally {
    user.value = null
  }
}

/** 会话失效时由响应拦截器调用：仅清身份，不触发额外请求。 */
function clearUser() {
  user.value = null
}

export function useAuth() {
  return {
    user,
    initialized,
    loading,
    isAuthenticated,
    isAdmin,
    initAuth,
    loginAction,
    logoutAction,
    clearUser,
  }
}
