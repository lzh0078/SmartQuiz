import axios from 'axios'

const request = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
  timeout: 10000,
  headers: {
    'Content-Type': 'application/json',
  },
  // 同源 Vite 代理下 Cookie 由浏览器自动携带；显式声明以兼容局域网/跨域场景。
  withCredentials: true,
})

// 从 Cookie 中读取 CSRF Token（Django Session 认证需要）
function getCookie(name) {
  const prefix = `${name}=`
  const cookie = document.cookie
    .split(';')
    .map((item) => item.trim())
    .find((item) => item.startsWith(prefix))
  return cookie ? decodeURIComponent(cookie.slice(prefix.length)) : ''
}

// 写操作附带 CSRF Token；GET 等安全方法无需携带
request.interceptors.request.use((config) => {
  const method = (config.method || 'get').toLowerCase()
  if (!['get', 'head', 'options'].includes(method)) {
    const csrfToken = getCookie('csrftoken')
    if (csrfToken) {
      config.headers['X-CSRFToken'] = csrfToken
    }
  }
  return config
})

// 认证事件回调：由 stores/auth.js 注册，避免 request <-> auth 循环依赖。
let authHandlers = {
  onUnauthorized: null,
  onForbidden: null,
}
export function setAuthHandlers(handlers) {
  authHandlers = { ...authHandlers, ...handlers }
}

/**
 * 判断是否为「真正的未认证」：
 * - 401 且来自 /auth/me/ 之外的接口 => 会话过期，需要清状态并跳转登录；
 * - /auth/me/ 的 401 是初始化时的正常探测，交由 initAuth 自身处理，不跳转。
 */
function isSessionExpired(error) {
  const status = error.response && error.response.status
  const url = (error.config && error.config.url) || ''
  if (status !== 401) return false
  // 登录接口返回 401 属于凭据错误，不是会话过期。
  if (url.includes('/auth/login/')) return false
  // me 探测的 401 由状态初始化流程处理，这里不触发跳转。
  if (url.includes('/auth/me/')) return false
  return true
}

request.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const status = error.response && error.response.status
    const data = error.response && error.response.data
    const code = data && data.code

    if (isSessionExpired(error)) {
      if (typeof authHandlers.onUnauthorized === 'function') {
        authHandlers.onUnauthorized()
      }
    } else if (status === 403) {
      // 403 可能是 CSRF 失败或权限拒绝；不自动清空有效会话，
      // 仅把事件交给上层按 code/detail 区分处理。
      if (typeof authHandlers.onForbidden === 'function') {
        authHandlers.onForbidden(code, error)
      }
    }
    // 不打印请求体/密码/Cookie，仅保留最小错误信息。
    return Promise.reject(error)
  },
)

export default request
