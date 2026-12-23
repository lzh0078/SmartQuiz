/**
 * 6.9.56 题目一键复制：题目文本格式化 + 剪贴板写入（无 Vue/DOM 依赖可单测）。
 *
 * - 题干与选项按原样（保留 LaTeX/公式文本）拼接为可粘贴的纯文本；
 * - 兼容两种题目结构：试卷 item（snapshot 内）与错题/题库项（顶层字段）；
 * - 剪贴板优先 navigator.clipboard，失败或非安全上下文（局域网 http）自动降级
 *   到 textarea + execCommand('copy')。
 */

/**
 * 把一道题格式化为可复制文本。
 * @param {object} item 试卷题目（snapshot）或带 content/options 的题目对象
 * @param {{ number?: number|string|null }} [options] 题号（默认取 item.order + 1）
 * @returns {string}
 */
export function formatQuestionText(item, options = {}) {
  const snap = (item && item.snapshot) || item || {}
  const content = String(snap.content || '').trim()
  let number = options.number !== undefined && options.number !== null ? options.number : null
  if (number === null) {
    if (item && typeof item.order === 'number') number = item.order + 1
    else if (typeof snap.order === 'number') number = snap.order + 1
  }
  const lines = []
  if (content) lines.push(number !== null ? `${number}. ${content}` : content)
  const opts = Array.isArray(snap.options) ? [...snap.options] : []
  opts.sort((a, b) => (a?.sort_order || 0) - (b?.sort_order || 0))
  for (const opt of opts) {
    const label = String((opt && opt.label) || '').trim()
    const text = String((opt && opt.content) || '').trim()
    if (!label && !text) continue
    lines.push(label ? `${label}. ${text}` : text)
  }
  return lines.join('\n')
}

/**
 * 写入剪贴板；返回是否成功。
 * @param {string} text
 * @returns {Promise<boolean>}
 */
export async function copyTextToClipboard(text) {
  const value = String(text ?? '')
  if (!value) return false
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value)
      return true
    } catch (error) {
      // 权限被拒或非安全上下文：继续走降级方案
    }
  }
  if (typeof document === 'undefined' || typeof document.createElement !== 'function') {
    return false
  }
  try {
    const area = document.createElement('textarea')
    area.value = value
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.top = '-9999px'
    area.style.left = '-9999px'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.focus()
    area.select()
    if (typeof area.setSelectionRange === 'function') {
      area.setSelectionRange(0, value.length)
    }
    const ok = typeof document.execCommand === 'function' ? document.execCommand('copy') : false
    document.body.removeChild(area)
    return !!ok
  } catch (error) {
    return false
  }
}
