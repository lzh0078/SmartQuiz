/**
 * 6.9.25 导入 / 注册界面的纯函数。
 *
 * 不依赖 Vue 与浏览器 API，供组件复用，也供 node --test 直接回归。
 * 界面不自行判断注册模式，一律以 /api/auth/registration-info/ 的返回为准。
 */

/** 由后端 registration-info 决定登录页脚注与注册入口。 */
export function registrationUiState(info) {
  const mode = info && typeof info.mode === 'string' ? info.mode : 'closed'
  const known = ['closed', 'invite', 'open'].includes(mode) ? mode : 'closed'
  return {
    mode: known,
    showRegisterLink: known === 'invite' || known === 'open',
    needInvite: known === 'invite' && info.need_invite === true,
    needApproval: known === 'open' && info.need_approval === true,
    footnote: known === 'closed'
      ? '本系统不开放公开注册，账号由管理员统一创建。'
      : known === 'invite'
        ? '注册需要邀请码，注册成功后即可使用。'
        : '可自行注册，账号需管理员启用后登录。',
  }
}

/** 注册表单本地校验：只做必填与一致性，不代替后端规则。 */
export function validateRegisterForm({ username, password, confirmPassword, inviteCode, needInvite }) {
  const name = String(username || '').trim()
  const pwd = String(password || '')
  if (!name) return { ok: false, message: '请输入用户名' }
  if (!pwd) return { ok: false, message: '请输入密码' }
  if (pwd !== String(confirmPassword || '')) {
    return { ok: false, message: '两次输入的密码不一致' }
  }
  if (needInvite && !String(inviteCode || '').trim()) {
    return { ok: false, message: '请输入邀请码' }
  }
  return { ok: true, message: '' }
}

/** 必须先 preview 成功、选好文件与学科、且不在导入中，才允许点「确认导入」。 */
export function canConfirmImport({ previewed, previewOk, importing, file, subjectId }) {
  if (!previewed || !previewOk || importing) return false
  if (!file) return false
  return subjectId !== null && subjectId !== undefined && String(subjectId) !== ''
}

/** 预览失败行：行号 + 原因 + 题干前 40 字，避免展示整个对象。 */
export function formatPreviewErrors(errors) {
  if (!Array.isArray(errors)) return []
  return errors.map((item) => {
    const row = item && typeof item === 'object' ? item : {}
    const snippet = String(row.snippet || row.content || '')
    return {
      line: row.line ?? '-',
      reason: String(row.reason || '未知原因'),
      sample: snippet.length > 40 ? `${snippet.slice(0, 40)}…` : snippet,
    }
  })
}

/** 导入结果卡片数据；输出纯文本，绝不让 [object Object] 出现在界面。 */
export function formatApplyResult(data) {
  const row = data && typeof data === 'object' ? data : {}
  const success = Number(row.success || 0)
  const duplicate = Number(row.duplicate || 0)
  const failed = Number(row.failed || 0)
  return {
    success,
    duplicate,
    failed,
    batchId: row.batch_id ?? '-',
    text: `成功 ${success} / 重复 ${duplicate} / 失败 ${failed}`,
  }
}

/** 批次列表行：时间、文件名、学科、成功/失败数，字段缺失时给可读占位。 */
export function formatBatchRow(batch) {
  const row = batch && typeof batch === 'object' ? batch : {}
  return {
    id: row.id ?? '-',
    importedAt: String(row.imported_at || '-').replace('T', ' ').slice(0, 19),
    filename: String(row.source_filename || row.file_name || '-'),
    subject: String(row.subject_name || '-'),
    success: Number(row.success_count || 0),
    duplicate: Number(row.duplicate_count || 0),
    failed: Number(row.failed_count || 0),
    status: String(row.status || '-'),
  }
}

/** 统一的错误文案提取：不暴露对象字符串，也不显示密码/邀请码。 */
export function describeRequestError(error, fallback = '操作失败') {
  const data = error && error.response && error.response.data
  const status = error && error.response && error.response.status
  if (data && typeof data === 'object' && typeof data.detail === 'string' && data.detail) {
    return `${fallback}：${data.detail}`
  }
  if (status === 403) return `${fallback}：没有权限执行此操作`
  if (status === 401) return `${fallback}：登录已过期，请重新登录`
  if (status === 429) return `${fallback}：尝试过于频繁，请稍后再试`
  if (typeof data === 'string' && data) return `${fallback}：${data}`
  if (status) return `${fallback}：HTTP ${status}`
  return `${fallback}：网络异常，请稍后重试`
}
