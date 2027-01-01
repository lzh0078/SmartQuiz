/**
 * 统一的 API 错误信息提取。
 * 返回可直接展示给用户的中文字符串。
 */
export function extractApiErrorMessage(error, fallback) {
  const status = error.response?.status
  const data = error.response?.data

  if (!error.response) {
    // 6.9.67：请求超时（axios ECONNABORTED / timeout）与网络不可达分开提示，避免误导为后端未启动
    const isTimeout = error.code === 'ECONNABORTED' || /timeout/i.test(error.message || '')
    if (isTimeout) {
      return `${fallback}：请求超时，请稍后重试`
    }
    if (error.request) {
      return `${fallback}：连接失败，请检查网络或后端服务是否运行`
    }
    return `${fallback}：${error.message}`
  }

  if (status === 400) {
    if (data && typeof data === 'object') {
      if (data.detail) {
        return `${fallback}：${data.detail}`
      }
      const field = Object.keys(data).find((key) => key !== 'code')
      if (field) {
        const value = data[field]
        const text = Array.isArray(value) ? value.join('；') : String(value)
        return `${fallback}（${field}）：${text}`
      }
    }
    return `${fallback}：提交的数据未通过校验`
  }

  if (status === 403) {
    return `${fallback}：当前账号没有此操作权限`
  }

  if (status === 404) {
    return `${fallback}：目标数据不存在，可能已被删除，列表将自动刷新`
  }

  if (status === 409) {
    const detail = data?.detail || data?.code || '资源正在被使用'
    return `${fallback}：${detail}`
  }

  if (status >= 500) {
    return `${fallback}：服务器错误，请稍后重试`
  }

  if (typeof data === 'string') {
    return `${fallback}：${data}`
  }

  return `${fallback}：HTTP ${status || '未知'}`
}

/**
 * 404 时后端资源可能已被删除，需要刷新列表。
 */
export function shouldRefreshAfterError(error) {
  return error.response?.status === 404
}

/**
 * 403/401 属于登录态或权限问题。
 */
export function isAuthError(error) {
  return error.response?.status === 401 || error.response?.status === 403
}
