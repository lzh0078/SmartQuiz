/**
 * 6.9.21 展示层文本处理：只影响界面，不改数据。
 */

/**
 * 清理解析里不该给学员看的内容：
 *  - 内部来源备注："答案见数学答案册 P175…"、"P301答案册原图 (PDF p127)"、"答案文件解析："；
 *  - QC 备注行：【OCR/答案复核提示】【存疑】/【提示】；
 *  - 正文里的 "(PDF p127)" 与栏目名引号。
 * 数据侧已批量清理过一次（869 条），这里是兜底，防止后续导入再混进来。
 */
const LEADING = [
  /^答案见[^。；;]*[。；;]?\s*/,
  /^答案册\s*P\d+[^【]*【解析】\s*[A-D]?\s*[：:]?\s*/,
  /^【解析】\s*[A-D]?\s*[：:]?\s*/,
  /^P\d+\s*答案册[^:：。]*[。:：]?\s*/,
  /^见答案册[^。；;]*[。；;]?\s*/,
  /^答案文件解析[：:]\s*/,
]
const NOTE_LINE = /^\s*【\s*(OCR\/答案复核提示|存疑|提示|复核提示)\s*】/

export function cleanExplanation(text) {
  let s = String(text || '').trim()
  if (!s) return ''

  const kept = s.split('\n').filter((line) => !NOTE_LINE.test(line))
  const dropped = kept.length !== s.split('\n').length
  s = kept.join('\n').trim()

  let removed = dropped
  for (let round = 0; round < 3; round += 1) {
    let changed = false
    for (const re of LEADING) {
      if (re.test(s)) {
        s = s.replace(re, '')
        changed = true
        removed = true
      }
    }
    if (!changed) break
  }

  const before = s
  s = s
    .replace(/[（(]\s*PDF\s*p\d+\s*[）)]/gi, '')
    .replace(/[“"「]\s*刷(基础|提高|真题|要点|拔高)\s*[”"」]/g, '')
  if (s !== before) removed = true

  s = s.replace(/\n{3,}/g, '\n\n').replace(/[ \t]{2,}/g, ' ').trim()
  if (removed) s = s.replace(/^[\s;；。]+|[\s;；。]+$/g, '')
  return s
}

/** ISO 时间 → "YYYY-MM-DD HH:mm"（本地时区） */
export function formatTime(value) {
  if (!value) return '（无）'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 内容指纹只显示头尾，避免一长串 hash 撑满一行 */
export function shortHash(hash) {
  const s = String(hash || '')
  if (s.length <= 16) return s
  return `${s.slice(0, 10)}…${s.slice(-4)}`
}
