/**
 * 6.9.63 D2/D3 前端性能与移动端适配回归（源码级断言，零额外依赖）。
 *
 * 运行：cd frontend && node --test tests/frontendPerf.test.mjs
 *
 * 覆盖：
 *  - KaTeX 懒加载：MathText 不再静态 import katex，改为动态 import JS + CSS，保留降级渲染；
 *  - 代码分割：main.js 按需注册 Element Plus 组件与图标（覆盖模板中全部 <el-*> 标签与菜单图标），
 *    App.vue 通过 el-config-provider 提供中文语言环境；
 *  - 断点统一：src 下所有 max-width 媒体查询均为 768px，JS 侧统一走 utils/breakpoint.js；
 *  - P2 弹窗全屏：styles/mobile.css 全局规则与各弹窗覆盖；
 *  - P3 骨架屏：ViewSkeleton 与四个主页面接入。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve, join, extname } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const srcRoot = resolve(here, '../src')
const read = (rel) => readFileSync(resolve(here, '..', rel), 'utf8')

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) walk(full, out)
    else out.push(full)
  }
  return out
}

const sourceFiles = walk(srcRoot).filter((f) => ['.vue', '.js', '.css'].includes(extname(f)))
const sourceText = sourceFiles.map((f) => readFileSync(f, 'utf8')).join('\n')

test('KaTeX 懒加载：MathText 动态 import JS/CSS，不进入首屏主包', () => {
  const mathText = read('src/components/MathText.vue')
  assert.doesNotMatch(mathText, /import\s+katex\s+from\s+'katex'/, '不得静态 import katex')
  assert.doesNotMatch(mathText, /import\s+'katex\/dist\/katex\.min\.css'/, '不得静态 import katex CSS')
  assert.match(mathText, /import\('katex'\)/)
  assert.match(mathText, /import\('katex\/dist\/katex\.min\.css'\)/)
  assert.match(mathText, /const katex = ref\(null\)/)
  assert.match(mathText, /katex\.value\.renderToString\(/)
  // 加载前/失败时 renderMath 返回 null，调用方按纯文本降级，绝不白屏
  assert.match(mathText, /if \(!source \|\| !katex\.value\) return null/)
  assert.match(mathText, /katexFailed\.value = true/)
  // 仅含数学标记才触发加载
  assert.match(mathText, /if \(!source \|\| !hasMathMark\(source\)\) return/)
})

test('代码分割：Element Plus 组件与图标按需注册，覆盖全部模板标签与菜单图标', () => {
  const main = read('src/main.js')
  assert.doesNotMatch(main, /import\s+ElementPlus\s+from\s+'element-plus'/, '不得整包引入 ElementPlus')
  assert.doesNotMatch(main, /import\s+\*\s+as\s+ElementPlusIconsVue/, '不得全量注册图标')
  assert.doesNotMatch(main, /element-plus\/dist\/index\.css/, '不得引入全量样式')

  // 模板中出现的每个 <el-xxx> 都必须在 main.js 的按需组件清单中
  const tags = [...new Set([...sourceText.matchAll(/<el-([a-z-]+)/g)].map((m) => m[1]))]
  assert.ok(tags.length >= 30, `模板组件标签应 >= 30，实际 ${tags.length}`)
  const pascal = (kebab) => 'El' + kebab.split('-').map((p) => p[0].toUpperCase() + p.slice(1)).join('')
  const missing = tags.filter((tag) => !main.includes(pascal(tag)))
  assert.deepEqual(missing, [], `以下标签未注册: ${missing.join(', ')}`)
  assert.match(main, /for \(const component of ELEMENT_COMPONENTS\) \{\s*app\.use\(component\)\s*\}/)

  // 菜单 icon 字段按名称动态渲染：全部菜单图标须全局注册
  const menu = read('src/utils/menu.js')
  const menuIcons = [...menu.matchAll(/icon:\s*'([A-Za-z0-9]+)'/g)].map((m) => m[1])
  assert.ok(menuIcons.length >= 13, `菜单图标数应 >= 13，实际 ${menuIcons.length}`)
  for (const name of [...menuIcons, 'More', 'ArrowRight', 'CircleCheckFilled', 'CircleCloseFilled']) {
    assert.ok(new RegExp(`\\b${name},`).test(main), `图标 ${name} 未在 main.js 注册`)
  }
  // 每个按需组件样式入口均以 style/css 引入
  assert.match(main, /import 'element-plus\/es\/components\/dialog\/style\/css'/)
  assert.match(main, /import 'element-plus\/es\/components\/message\/style\/css'/)
  assert.match(main, /import 'element-plus\/es\/components\/message-box\/style\/css'/)

  // 中文语言环境由根组件 ConfigProvider 提供
  const app = read('src/App.vue')
  assert.match(app, /import zhCn from 'element-plus\/es\/locale\/lang\/zh-cn'/)
  assert.match(app, /<el-config-provider :locale="zhCn">/)
})

test('断点统一：CSS 媒体查询全部为 768px，JS 判断统一走 utils/breakpoint.js', () => {
  const widths = [...sourceText.matchAll(/@media\s*\((min|max)-width:\s*(\d+)px\)/g)].map((m) => ({
    kind: m[1],
    width: Number(m[2]),
  }))
  assert.ok(widths.length >= 15, `媒体查询数量异常: ${widths.length}`)
  for (const { kind, width } of widths) {
    if (kind === 'max') assert.equal(width, 768, `存在未统一断点 max-width:${width}px`)
    else assert.equal(width, 769, `存在未统一断点 min-width:${width}px`)
  }
  const bp = read('src/utils/breakpoint.js')
  assert.match(bp, /export const MOBILE_BREAKPOINT = 768/)
  assert.match(bp, /MOBILE_MEDIA_QUERY = `\(max-width: \$\{MOBILE_BREAKPOINT\}px\)`/)
  assert.match(bp, /export function isMobileWidth/)
  const daily = read('src/views/DailyPaperView.vue')
  assert.match(daily, /import \{ MOBILE_MEDIA_QUERY \} from '\.\.\/utils\/breakpoint\.js'/)
  assert.match(daily, /const NARROW_QUERY = MOBILE_MEDIA_QUERY/)
  const feedback = read('src/views/FeedbackManagementView.vue')
  assert.match(feedback, /isMobileWidth\(viewportWidth\.value\)/)
})

test('P2 弹窗全屏：窄屏下 el-dialog 铺满视口，header/footer 固定、body 内部滚动', () => {
  const mobile = read('src/styles/mobile.css')
  assert.match(mobile, /@media \(max-width: 768px\)/)
  assert.match(mobile, /\.el-overlay-dialog\s*\{\s*overflow:\s*hidden;/)
  // 6.9.64：权重须高于组件内 `.xxx-dialog.el-dialog`（0,2,0），否则 margin: 4vh 会压过全局全屏规则
  assert.match(mobile, /\.el-overlay > \.el-overlay-dialog > \.el-dialog\s*\{[\s\S]*?width:\s*100vw !important;[\s\S]*?height:\s*100dvh !important;[\s\S]*?margin:\s*0 !important;[\s\S]*?display:\s*flex !important;/)
  assert.match(mobile, /\.el-overlay > \.el-overlay-dialog > \.el-dialog > \.el-dialog__body\s*\{[\s\S]*?flex:\s*1 1 auto;[\s\S]*?overflow-y:\s*auto;/)
  assert.match(mobile, /\.el-dialog > \.el-dialog__header,\s*\.el-overlay > \.el-overlay-dialog > \.el-dialog > \.el-dialog__footer\s*\{[\s\S]*?flex:\s*0 0 auto;/)
  // 真机底部安全区
  assert.match(mobile, /env\(safe-area-inset-bottom/)
  assert.ok(
    read('src/main.js').includes("import './styles/mobile.css'"),
    'main.js 需引入 styles/mobile.css',
  )
  // 各弹窗自身不再保留窄屏 92% 宽度 / 4vh 边距 / 68vh 高度限制
  const daily = read('src/views/DailyPaperView.vue')
  assert.match(daily, /\.answer-dialog\.el-dialog\s*\{[\s\S]*?width:\s*100vw !important;/)
  const qb = read('src/views/QuestionBankView.vue')
  assert.match(qb, /\.detail-dialog :deep\(\.el-dialog__body\)\s*\{\s*max-height:\s*none;/)
  const paperReport = read('src/components/PaperReportDialog.vue')
  // 4vh 上下边距仅限桌面端，窄屏固定 margin: 0（非 scoped，确保作用到 teleport 的 .el-dialog 根元素）
  assert.match(paperReport, /@media \(min-width: 769px\)\s*\{\s*\.paper-report-dialog\.el-dialog\s*\{\s*margin:\s*4vh auto 0 !important;/)
  assert.match(paperReport, /@media \(max-width: 768px\)\s*\{\s*\.paper-report-dialog\.el-dialog\s*\{\s*margin:\s*0 !important;/)
  // 窄屏逐题明细改卡片列表，表格隐藏，不再出现 5 列最小宽 488px 的横向裁切
  assert.match(paperReport, /class="report-items-mobile"/)
  assert.match(paperReport, /\.report-table\s*\{\s*display:\s*none;/)
  assert.match(paperReport, /\.report-item-row\s*\{[\s\S]*?overflow-wrap:\s*anywhere;/)
  const report = read('src/components/ReportDialog.vue')
  assert.doesNotMatch(report, /margin:\s*4vh auto 0 !important/)
})

test('P3 骨架屏：ViewSkeleton 组件与首页/每日试卷/题库/错题本接入', () => {
  const skeleton = read('src/components/ViewSkeleton.vue')
  assert.match(skeleton, /<el-skeleton[\s\S]*animated/)
  assert.match(skeleton, /aria-busy="true"/)
  assert.match(skeleton, /v-if="cards > 0"/)
  const checks = [
    ['src/views/DashboardView.vue', /<ViewSkeleton v-if="state === 'loading' && !summary" :rows="4" \/>/],
    ['src/views/DailyPaperView.vue', /<ViewSkeleton v-if="loading && !currentPaper" :rows="8" \/>/],
    ['src/views/QuestionBankView.vue', /<ViewSkeleton v-if="loading && !questions\.length" :rows="6" \/>/],
    ['src/views/WrongBookView.vue', /<ViewSkeleton v-if="loading && !groups\.length" :rows="4" \/>/],
  ]
  for (const [file, pattern] of checks) {
    const src = read(file)
    assert.match(src, pattern, `${file} 缺少骨架屏`)
    assert.match(src, /import ViewSkeleton from '\.\.\/components\/ViewSkeleton\.vue'/)
  }
  // 骨架屏出现时对应列表不再同时闪现空态
  assert.match(read('src/views/QuestionBankView.vue'), /<ViewSkeleton[\s\S]*?<el-table\s+v-else/)
  assert.match(read('src/views/WrongBookView.vue'), /v-show="!\(loading && !groups\.length\)"/)
})
