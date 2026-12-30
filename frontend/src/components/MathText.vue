<template>
  <span class="math-text" :class="{ 'math-text--display': displayMode }">
    <template v-if="segments.length">
      <template v-for="(seg, index) in segments" :key="index">
        <!-- 只有 katex.renderToString 的产物允许 v-html；普通文本一律用插值输出 -->
        <!-- eslint-disable-next-line vue/no-v-html -->
        <span v-if="seg.type === 'html'" class="math-seg" v-html="seg.value" />
        <span v-else>{{ seg.value }}</span>
      </template>
    </template>
    <!-- 无数学标记：原样输出，一个字符都不改 -->
    <template v-else>{{ plainText }}</template>
  </span>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { hasMathMark, normalizePseudoLatex, splitDollarMath, splitEnvBlocks } from '../utils/mathNormalize'

// 6.9.63 D2：KaTeX（JS / CSS / 字体）改为按需动态加载，不进入首屏主包与主样式。
// 仅当文本含数学标记时触发；加载完成前按纯文本降级显示（不白屏、不阻塞交互）。
let katexLoader = null
function loadKatex() {
  if (!katexLoader) {
    katexLoader = Promise.all([
      import('katex'),
      import('katex/dist/katex.min.css'),
    ]).then(([mod]) => mod.default || mod)
  }
  return katexLoader
}

const katex = ref(null)
const katexFailed = ref(false)

const props = defineProps({
  text: { type: [String, Number], default: '' },
  display: { type: Boolean, default: false },
  // 强制内联渲染：纯公式默认走 display（块级居中），
  // 但放在选项、答案、表格单元格里会与文字标签错位，这些场景要传 inline。
  inline: { type: Boolean, default: false },
})

// 中日韩字符（含日文假名、韩文、CJK 标点与全角符号）
const CJK_CLASS = '\\u3040-\\u30FF\\u3400-\\u4DBF\\u4E00-\\u9FFF\\uF900-\\uFAFF\\uAC00-\\uD7AF\\u3000-\\u303F\\uFF01-\\uFF60\\uFFE0-\\uFFE6'
const CJK_RE = new RegExp('[' + CJK_CLASS + ']', 'u')
const CJK_RUN_RE = new RegExp('([' + CJK_CLASS + ']+)', 'u')

// 数学段识别：由 mathNormalize 统一定义（含 √ ∫ → ∞ ± 与 Unicode 上标）
// hasMathMark 从 utils 导入。

const plainText = computed(() =>
  props.text === null || props.text === undefined ? '' : String(props.text),
)

// 出现数学标记时按需加载 KaTeX；加载完成后 segments 会自动重算为公式 HTML。
watch(
  plainText,
  (source) => {
    if (katex.value || katexFailed.value) return
    if (!source || !hasMathMark(source)) return
    loadKatex()
      .then((instance) => {
        katex.value = instance
      })
      .catch(() => {
        katexFailed.value = true
      })
  },
  { immediate: true },
)

// 纯公式：不含中日韩字符且带数学标记 → display 模式
const isPureFormula = computed(() =>
  plainText.value.length > 0 && hasMathMark(plainText.value) && !CJK_RE.test(plainText.value),
)
const displayMode = computed(() => props.display || (isPureFormula.value && !props.inline))

/**
 * 唯一允许产生 HTML 的入口。任何异常（非法 LaTeX、 KaTeX 内部错误）都吞掉并返回 null，
 * 由调用方退化为纯文本插值，保证绝不抛错、绝不白屏。
 */
function renderMath(source, display) {
  if (!source || !katex.value) return null
  // 6.9.18：只对将送入 KaTeX 的片段做归一化；纯文本分支（segments 为空）不会走到这里。
  // 已是合法 LaTeX 的片段不含归一化规则涉及的 Unicode 标记，原样通过。
  const normalized = normalizePseudoLatex(source)
  try {
    return katex.value.renderToString(normalized, {
      displayMode: display,
      throwOnError: true, // 非法公式抛错 → 走降级分支
      strict: false,
      trust: false, // 禁止 \href / \includegraphics 等可能引入风险的扩展
    })
  } catch (e) {
    return null
  }
}

/**
 * 6.9.18 起的切段逻辑：按中日韩字符边界切分，逐段判定是否含数学标记。
 * keepPlainText=true 时（$...$ 拆分后的普通文本片段）即使没有数学标记也原样输出文本段。
 * 6.9.65：\begin{...}...\end{...} 环境块整体渲染（块内可含中文，如 cases 的「其他」），
 * 不再被 CJK 边界拆成两半；环境块前紧跟的非 CJK 片段（如 f(x)=）并入同一公式。
 */
function renderTextPiece(piece) {
  if (CJK_RE.test(piece) || !hasMathMark(piece)) {
    return { type: 'text', value: piece }
  }
  const html = renderMath(piece, false)
  return { type: html ? 'html' : 'text', value: html || piece }
}

function buildMathSegments(source, keepPlainText) {
  if (!source) return []
  if (!hasMathMark(source)) {
    return keepPlainText ? [{ type: 'text', value: source }] : []
  }
  // 第一档：纯公式（6.9.47：inline 时按行内公式渲染，避免选项/答案里出现块级居中错位）
  if (!CJK_RE.test(source)) {
    const html = renderMath(source, !props.inline)
    return [{ type: html ? 'html' : 'text', value: html || source }]
  }
  // 第二档：中英混排，先保护环境块，其余按中日韩字符边界切段
  const tokens = splitEnvBlocks(source)
  const rawPieces = []
  for (const token of tokens) {
    if (token.type === 'env') {
      const prev = rawPieces[rawPieces.length - 1]
      if (prev && prev.type === 'text' && !CJK_RE.test(prev.value)) {
        rawPieces[rawPieces.length - 1] = { type: 'env', value: prev.value + token.value }
      } else {
        rawPieces.push({ type: 'env', value: token.value })
      }
      continue
    }
    for (const piece of token.value.split(CJK_RUN_RE)) {
      if (piece.length > 0) rawPieces.push({ type: 'text', value: piece })
    }
  }
  return rawPieces.map((piece) => {
    if (piece.type === 'env') {
      const html = renderMath(piece.value, false)
      return { type: html ? 'html' : 'text', value: html || piece.value }
    }
    return renderTextPiece(piece.value)
  })
}

const segments = computed(() => {
  const source = plainText.value
  if (!source || !hasMathMark(source)) return [] // 走模板里的原样纯文本分支

  // 6.9.55：先拆 `$...$` 行内公式（题库 12-20 批次带 markdown 定界符的题此前因 `$` 解析失败降级）
  const tokens = splitDollarMath(source)
  if (!tokens.some((token) => token.type === 'math')) {
    return buildMathSegments(source, false)
  }
  const out = []
  for (const token of tokens) {
    if (token.type === 'math') {
      const html = renderMath(token.value, token.display)
      // 渲染失败保留原始定界符文本，不吞内容
      out.push(html ? { type: 'html', value: html } : { type: 'text', value: token.raw })
    } else {
      out.push(...buildMathSegments(token.value, true))
    }
  }
  return out
})
</script>

<style scoped>
.math-text {
  display: inline;
  max-width: 100%;
  word-break: break-word;
  /* P1-B：行内公式容器允许任意处断行，避免长公式撑破卡片 */
  overflow-wrap: anywhere;
  /* 6.9.22：积分号/上下标的行盒高于普通文字，必须给足行高且不能被裁切 */
  line-height: 1.9;
  overflow: visible;
  vertical-align: baseline;
  /* 6.9.58：保留题干/选项/解析中的换行与缩进（C 语言多行程序代码不再被折叠成一行） */
  white-space: pre-wrap;
}

/* P1-B：display 模式（纯公式/整句公式）块级 + 横向滚动，宽度不超容器 */
.math-text--display {
  display: block;
  max-width: 100%;
  overflow-x: auto;
  overflow-y: visible;
}

/* P1-B：行内公式保持 inline，不用 inline-block（短公式会变成一个个小方块） */
.math-seg {
  display: inline;
  line-height: 1.9;
  overflow: visible;
  vertical-align: middle;
  /* 6.9.58：KaTeX 生成的 HTML 不继承 pre-wrap，避免公式内部空白被放大 */
  white-space: normal;
}

.math-seg :deep(.katex) {
  line-height: 1.9;
  overflow: visible;
}

.math-seg :deep(.katex-display) {
  margin: 0.35em 0;
  overflow-x: auto;
  overflow-y: visible;
  padding-bottom: 2px;
}

/* P1-B：窄屏 KaTeX 字号降到 0.95em；不加 -webkit-overflow-scrolling（现代浏览器默认惯性滚动） */
@media (max-width: 768px) {
  .math-text :deep(.katex) {
    font-size: 0.95em;
  }
}
</style>
