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

/**
 * 注册相关信息（6.9.25）：{ mode, need_invite, need_approval }。
 * 前端不自行判断注册开关，一律以此接口为准；接口不返回邀请码。
 */
export function getRegistrationInfo() {
  return request.get('/auth/registration-info/')
}

/**
 * 用户注册（匿名可访问，仍需 CSRF）。
 * 返回 { code: 'REGISTER_OK', user: { id, username } }。
 */
export function register(username, password, inviteCode) {
  const body = { username, password }
  if (inviteCode !== undefined && inviteCode !== null && inviteCode !== '') {
    body.invite_code = inviteCode
  }
  return request.post('/auth/register/', body)
}
