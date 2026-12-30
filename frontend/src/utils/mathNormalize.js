/**
 * 6.9.18 公式归一化：把题库里的「伪 LaTeX」写法转成 KaTeX 可正确渲染的 LaTeX。
 *
 * 纯字符串处理，只读输入、不改数据、不碰后端。规则严格按任务书 §2.2 的顺序执行：
 * 先处理带括号的复合写法，再处理单字符，避免互相破坏。
 *
 * 设计要点：
 *  - 已是合法 LaTeX（如 \sqrt{1+x}、\sqrt[4]{x+5}）不含下列 Unicode 标记，原样返回；
 *  - Unicode 上标 / 根指数映射表独立，便于单测与后续扩充；
 *  - 每条规则是表驱动对象 { id, re, to }，to 可为替换串或函数。
 */

// Unicode 上标 → 普通上标内容
const SUPERSCRIPT = {
  '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
  '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
  '⁺': '+', '⁻': '-',
}

// n 次根的根指数字符 → LaTeX 根指数（数字直接沿用）
const ROOT_INDEX = {
  'n': 'n',
  '⁴': '4', '⁵': '5', '⁶': '6',
}

/**
 * 归一化规则表（顺序敏感，勿调整顺序）。
 *  - re: 全局正则
 *  - to: 字符串（$1/$2 反向引用）或 (match, ...groups) => string
 */
const NORMALIZE_RULES = [
  // 1. n 次根：⁴√(x+5) / 3√(x) / n√(...) → \sqrt[n]{...}
  {
    id: 1,
    re: /([n⁴⁵⁶0-9])√\(([^()]*)\)/g,
    to: (match, idx, body) => `\\sqrt[${ROOT_INDEX[idx] || idx}]{${body}}`,
  },
  // 2. 根号带括号：√(1+x) → \sqrt{1+x}
  { id: 2, re: /√\(([^()]*)\)/g, to: '\\sqrt{$1}' },
  // 3. 根号单字符：√x → \sqrt{x}
  { id: 3, re: /√([A-Za-z0-9])/g, to: '\\sqrt{$1}' },
  // 4. 定积分上下限：∫_0^3 → \int_{0}^{3}
  { id: 4, re: /∫_([^\s^]+)\^([^\s]+)/g, to: '\\int_{$1}^{$2}' },
  // 5. 不定积分：∫ → \int{}（规则 4 之后，剩余的裸积分号）
  // 命令后加空组 {} 断词，避免与后续字母粘连（如 \intx 被当成新宏）
  { id: 5, re: /∫/g, to: '\\int{}' },
  // 6. 极限：lim_(...) / lim(...) → \lim_{...}
  {
    id: 6,
    re: /lim_\(([^)]*)\)|lim\(([^)]*)\)/g,
    to: (match, withUnderscore, plain) => {
      // lim_(...) 显式下划线 → 一定是趋近条件
      if (withUnderscore !== undefined) return `\\lim_{${withUnderscore}}`
      // lim(...) 只在括号里含 → 时才是趋近条件（如 lim(x→0)）；
      // 否则括号是函数参数（如 lim(2x)/(3x²+mx)），不能当下标，保持 \lim + 原括号。
      if (/[→]/.test(plain || '')) return `\\lim_{${plain}}`
      return `\\lim{}(${plain})`
    },
  },
  // 6b. 裸 lim（无括号无下划线）：lim f(x) / lim 2/(3x+m) / lim g(x) → \lim{}
  //     真实题库里大量这种写法（实测 283 条记录），此前只处理 lim_(...) 与 lim(...)，
  //     裸 lim 留在数学模式里会被 KaTeX 当成三个斜体字母 l·i·m。
  //     用占位符先保护已生成的 \lim，避免重复替换；不用 lookbehind 以兼容旧移动端浏览器。
  {
    id: 61,
    re: /lim/g,
    to: (match, offset, whole) => {
      const prev = offset > 0 ? whole[offset - 1] : ''
      const next = whole[offset + 3] || ''
      if (prev === '\\') return match // 已是 \lim
      if (/[A-Za-z]/.test(prev)) return match // 单词内（slim / xlim）
      if (/[A-Za-z]/.test(next)) return match // limit / lime
      return '\\lim{}'
    },
  },
  // 7. 箭头：→ → \to{}（空组断词，如 x→y 不会拼成 \toy）
  { id: 7, re: /→/g, to: '\\to{}' },
  // 8. 无穷：∞ → \infty{}
  { id: 8, re: /∞/g, to: '\\infty{}' },
  // 9. 正负：± → \pm{}（空组断词，避免 a±b 拼成 \pmb）
  { id: 9, re: /±/g, to: '\\pm{}' },
  // 10. Unicode 上标：⁰¹²³…⁺⁻ → ^{0}^{1}…^{+}^{-}
  { id: 10, re: /[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]/g, to: (ch) => `^{${SUPERSCRIPT[ch]}}` },
  // 11. 带括号的指数：e^(x²) → e^{x²}（规则 10 之后，² 已是 ^{2}）
  { id: 11, re: /([A-Za-z0-9)])\^\(([^)]*)\)/g, to: '$1^{$2}' },
  // 12. 单字符上标补花括号：x^2 → x^{2}
  { id: 12, re: /([A-Za-z])\^([A-Za-z0-9])/g, to: '$1^{$2}' },
  // 13. 下标缺下划线：F(x2)-F(x1) → F(x_{2})-F(x_{1})
  //     录入时 OCR 常把 x_2 写成 x2，同一题答案与解析写法不一致，这里统一成下标。
  //     只匹配「左括号 + 单个字母 + 单个数字」的形式，f(2x) 这类不会被误改。
  { id: 13, re: /\(([A-Za-z])(\d)\)/g, to: '($1_{$2})' },
  // 15. 填空空格线：________ / ＿＿＿＿ → \underline{\hspace{2.5em}}
  // 题库用连续 3+ 下划线表示填空；裸 _ 会让 KaTeX 报 "Expected group after '_'"，
  // 导致整段公式降级为纯文本（用户反馈 #8 / 题号 208）。
  // 必须放规则表最后：前面规则会生成下标（如 F(x_{2})），最后再统一处理残留的连续下划线。
  // 只匹配连续 3+：x_{1} / x_1 / a_{n+1} 的单个下划线不受影响；
  // 字符类同时覆盖全角 ＿（U+FF3F），满足「设＿＿＿为常数」这类输入。
  { id: 15, re: /[_＿]{3,}/g, to: '\\underline{\\hspace{2.5em}}' },
  // 16. 函数名 max/min 转正体（6.9.55 反馈题 1235）：max(2−x,x) 原样进 KaTeX 会排成
  //     m·a·x 斜体乘积，和书上的正体 max 不一致；已带反斜杠的 \max 不受影响。
  {
    id: 16,
    re: /(^|[^A-Za-z\\])(max|min)(?=\s*\()/g,
    to: (match, prefix, fn) => `${prefix}\\${fn}`,
  },
]

/**
 * 把伪 LaTeX 片段归一化为 LaTeX。纯函数：同样的输入永远得到同样的输出。
 *
 * @param {string} src 待归一化的片段（通常是已判定需要数学渲染的片段）
 * @returns {string} 归一化后的字符串
 */
export function normalizePseudoLatex(src) {
  if (src === null || src === undefined) return ''
  let out = String(src)
  for (const rule of NORMALIZE_RULES) {
    out = out.replace(rule.re, rule.to)
  }
  return out
}

/**
 * 数学标记识别（6.9.18 扩展）。
 * 原版只认 \\ ^ _{，导致裸 √/∫/→ 等被当纯文本、根号显示成对号。
 * 这里补齐归一化规则涉及的全部 Unicode 标记，使这些题进入渲染分支。
 * 注意：lim 只在后接 ( 或 _ 时才算标记，避免误伤普通英文单词（如 limit）。
 */
/**
 * 6.9.55：拆分 `$...$` 行内公式定界符（题库 12-20 批次导入的 219 道题带 markdown 式 `$`，
 * 之前整段送进 KaTeX 会因 `$` 报错而降级为源码，用户看到 `$\\begin{cases}` 误以为「编码错误」）。
 *
 * 纯函数、无正则回溯风险：
 *  - 只识别**单个** `$`（不与相邻 `$` 连成 run），`$$$$a$bcde$$$$` 这类 C 代码字符串不当作公式；
 *  - 不跨换行配对；未闭合的 `$` 原样留在文本里；
 *  - 返回 token 列表：命中公式 → { type:'math', value, raw, display:false }，
 *    其余 → { type:'text', value }；没有任何公式时只返回一个 text token。
 */
export function splitDollarMath(src) {
  const text = src === null || src === undefined ? '' : String(src)
  const tokens = []
  let i = 0
  let textStart = 0
  while (i < text.length) {
    if (text[i] !== '$') { i += 1; continue }
    const prev = i > 0 ? text[i - 1] : ''
    const next = i + 1 < text.length ? text[i + 1] : ''
    // 成串 `$`（含 `$$...$$` 与代码里的 "$$$$a$bcde$$$$"）不当作定界符
    if (prev === '$' || next === '$' || next === '' || next === '\n') { i += 1; continue }
    let close = -1
    for (let j = i + 1; j < text.length; j += 1) {
      if (text[j] === '\n') break
      if (text[j] === '$') {
        const p = text[j - 1]
        const n = j + 1 < text.length ? text[j + 1] : ''
        if (p !== '$' && n !== '$') { close = j; break }
      }
    }
    if (close === -1) { i += 1; continue }
    const inner = text.slice(i + 1, close)
    if (!inner.trim()) { i = close + 1; continue }
    if (i > textStart) tokens.push({ type: 'text', value: text.slice(textStart, i) })
    tokens.push({ type: 'math', value: inner.trim(), raw: text.slice(i, close + 1), display: false })
    i = close + 1
    textStart = i
  }
  if (tokens.length === 0) return [{ type: 'text', value: text }]
  if (textStart < text.length) tokens.push({ type: 'text', value: text.slice(textStart) })
  return tokens
}

/** 是否存在成对的 `$...$` 行内公式（与 splitDollarMath 同一判定口径）。 */
export function hasDollarMath(src) {
  if (src === null || src === undefined) return false
  const text = String(src)
  if (text.indexOf('$') === -1) return false
  return splitDollarMath(text).some((token) => token.type === 'math')
}

/**
 * 数学标记识别（6.9.18 扩展，6.9.55 增补 `$...$`）。
 * 原版只认 \\ ^ _{，导致裸 √/∫/→ 等被当纯文本、根号显示成对号。
 * 这里补齐归一化规则涉及的全部 Unicode 标记，使这些题进入渲染分支。
 * 注意：lim 只在后接 ( 或 _ 时才算标记，避免误伤普通英文单词（如 limit）。
 */
const MATH_MARK_RE = /\\|\^|_{|[√∫→∞±⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]|lim[(_]|\blim(?![A-Za-z])|[A-Za-z]\s*\([^)]{0,30}\)\s*[=+\-<>]/

export function hasMathMark(s) {
  if (s === null || s === undefined) return false
  const text = String(s)
  return MATH_MARK_RE.test(text) || hasDollarMath(text)
}

/**
 * 6.9.65：切出 LaTeX 环境块（\begin{env}...\end{env}）。
 * cases 等环境内可能含中文（如「其他」），MathText 按 CJK 边界切段时若把环境块拆开，
 * \begin{...} 与 \end{...} 分离会导致 KaTeX 解析失败。本函数把环境块整体切出，
 * 其余文本保持原样。未闭合的 \begin 按普通文本保留。
 * 返回 [{ type: 'text' | 'env', value }]；没有任何环境块时返回单个 text token。
 */
export function splitEnvBlocks(src) {
  const text = src === null || src === undefined ? '' : String(src)
  const re = /\\begin\{([A-Za-z*]+)\}[\s\S]*?\\end\{\1\}/g
  const tokens = []
  let last = 0
  let m = re.exec(text)
  while (m) {
    if (m.index > last) tokens.push({ type: 'text', value: text.slice(last, m.index) })
    tokens.push({ type: 'env', value: m[0] })
    last = m.index + m[0].length
    m = re.exec(text)
  }
  if (last < text.length) tokens.push({ type: 'text', value: text.slice(last) })
  if (tokens.length === 0) return [{ type: 'text', value: text }]
  return tokens
}

export { NORMALIZE_RULES }
