import request from './request'

/**
 * 初始化 CSRF Cookie（Django ensure_csrf_cookie）。
 * 登录/退出/答题提交等写操作前需先调用，确保 csrftoken Cookie 存在。
 */
export function initCsrf() {
  return request.get('/auth/csrf/')
}

/**
 * 登录：建立 Django Session。
 * 返回 { code, user: { id, username, is_staff, is_superuser, is_active, display_name } }
 */
export function login(username, password) {
  return request.post('/auth/login/', { username, password })
}

/**
 * 退出：销毁 Session。
 */
export function logout() {
  return request.post('/auth/logout/')
}

/**
 * 当前用户信息：未登录返回 401。
 */
export function getMe() {
  return request.get('/auth/me/')
}
