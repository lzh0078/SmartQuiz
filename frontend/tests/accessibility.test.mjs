/**
 * 6.9.67 无障碍与交互语义回归（源码级断言，零额外依赖）。
 *
 * 运行：cd frontend && node --test tests/accessibility.test.mjs
 *
 * 覆盖：
 *  - 文档语言/标题：index.html 为 zh-CN 与中文标题，含 viewport-fit=cover 与主题色；
 *  - 首页「今日试卷」卡片可键盘聚焦（role/tabindex/Enter/Space）且带可读 aria-label；
 *  - 学习统计趋势图：svg 不再是 role=img 吞掉子节点，圆点可聚焦、可回车/空格选中并播报；
 *  - 移动端底部导航与抽屉：当前页 aria-current、更多按钮 aria-expanded；
 *  - 顶栏品牌可回首页；MainLayout 有跳到主要内容链接与 #main-content 落点；
 *  - 全局尊重 prefers-reduced-motion。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(resolve(here, '..', rel), 'utf8')

test('index.html：中文语言、正式标题、主题色与安全区 viewport', () => {
  const html = read('index.html')
  assert.match(html, /<html lang="zh-CN">/)
  assert.match(html, /<title>SmartQuiz · 智能刷题系统<\/title>/)
  assert.doesNotMatch(html, /<title>frontend<\/title>/)
  assert.match(html, /<meta name="theme-color" content="#263445" \/>/)
  assert.match(html, /viewport-fit=cover/)
  assert.match(html, /<meta\s+name="description"/)
})

test('首页今日试卷卡片：可聚焦、键盘 Enter/Space 进入、带 aria-label', () => {
  const src = read('src/views/DashboardView.vue')
  assert.match(src, /class="[^"]*clickable-card[^"]*"[\s\S]*?role="link"[\s\S]*?tabindex="0"/)
  assert.match(src, /:aria-label="`今日试卷：\$\{cards\.today\.main\}，\$\{cards\.today\.sub\}，进入每日试卷`"/)
  assert.match(src, /@keydown\.enter\.prevent="\$router\.push\('\/daily-paper'\)"/)
  assert.match(src, /@keydown\.space\.prevent="\$router\.push\('\/daily-paper'\)"/)
  assert.match(src, /\.clickable-card:focus-visible\s*\{[\s\S]*?outline:\s*2px solid #409eff;/)
  // 6.9.68 首页艺术化改版：Hero 语义化 + 星轨装饰不进无障碍树 + 动效可降级 + 窄屏单列
  assert.match(src, /<section class="hero-panel" aria-labelledby="hero-title">/)
  assert.match(src, /<h2 id="hero-title" class="hero-title">/)
  assert.match(src, /\{\{ heroDate \}\}/, 'Hero 眉题日期应由 now 派生，不硬编码')
  assert.match(src, /class="[^"]*hero-cta[^"]*"[\s\S]*?去每日试卷/, 'Hero 主 CTA 应为「去每日试卷」')
  assert.match(
    src,
    /class="[^"]*hero-refresh[^"]*"\s+:loading="state === 'loading'"\s+@click="refreshAll"[\s\S]*?刷新/,
    'Hero 刷新按钮沿用 el-button，可访问名保持「刷新」',
  )
  assert.match(src, /<svg class="hero-orbit"[\s\S]*?aria-hidden="true"[\s\S]*?focusable="false"/)
  assert.match(src, /\.hero-orbit\s*\{[\s\S]*?pointer-events:\s*none;/)
  assert.match(
    src,
    /\.dashboard-page\s*\{[\s\S]*?container-type:\s*inline-size;/,
    '首页需提供容器查询上下文，避免新增 @media 宽度断点',
  )
  assert.match(
    src,
    /\.stat-grid\s*\{\s*display:\s*grid;\s*grid-template-columns:\s*repeat\(2, minmax\(0, 1fr\)\);\s*gap:\s*18px;/,
    '四卡网格基础 2×2',
  )
  assert.match(
    src,
    /@container \(min-width: 1000px\)\s*\{\s*\.stat-grid\s*\{\s*grid-template-columns:\s*repeat\(4, minmax\(0, 1fr\)\);/,
    '内容宽 ≥1000px 时放 4 列',
  )
  assert.ok(
    src.indexOf('@container (min-width: 1000px)') < src.indexOf('@media (max-width: 768px)'),
    '容器查询须写在移动端媒体查询之前，窄屏单列才能覆盖',
  )
  assert.match(
    src,
    /@media \(prefers-reduced-motion: reduce\)\s*\{[\s\S]*?\.clickable-card:hover\s*\{\s*transform:\s*none;/,
    '降低动效时关闭卡片位移',
  )
  assert.match(
    src,
    /@media \(max-width: 768px\)\s*\{[\s\S]*?\.hero-orbit\s*\{\s*display:\s*none;[\s\S]*?\.stat-grid\s*\{\s*grid-template-columns:\s*1fr;/,
    '窄屏隐藏星轨装饰且四卡单列',
  )
})

test('学习统计趋势图：圆点键盘可达并可使用 Enter/Space 选中', () => {
  const src = read('src/views/StatsView.vue')
  assert.match(src, /role="group"[\s\S]*?aria-label="每日正确率趋势图/)
  assert.doesNotMatch(src, /role="img"/)
  assert.match(src, /class="trend-point"[\s\S]*?role="button"[\s\S]*?tabindex="0"[\s\S]*?:aria-label="trendPointHint\(point\)"[\s\S]*?:aria-pressed="/)
  assert.match(src, /@keydown\.enter\.prevent="selectedPoint = point"/)
  assert.match(src, /@keydown\.space\.prevent="selectedPoint = point"/)
  assert.match(src, /@focus="selectedPoint = point"/)
  assert.match(src, /\.trend-point:focus-visible \.trend-dot\s*\{[\s\S]*?stroke:\s*#409eff;/)
  assert.match(src, /aria-live="polite"/)
  assert.match(src, /点按、悬停或键盘聚焦圆点可查看当日作答详情/)
})

test('移动端导航：主导航地标、当前页 aria-current、更多按钮展开状态', () => {
  const src = read('src/layouts/MainLayout.vue')
  assert.match(src, /<nav class="mobile-tabbar" aria-label="主导航">/)
  assert.match(src, /:aria-current="isActive\(item\.path\) \? 'page' : undefined"/)
  assert.match(src, /aria-label="更多功能"/)
  assert.match(src, /aria-haspopup="dialog"/)
  assert.match(src, /:aria-expanded="moreDrawerVisible"/)
  assert.match(src, /class="drawer-menu-item"[\s\S]*?:aria-current="isActive\(item\.path\) \? 'page' : undefined"/)
})

test('跳转主内容链接、主内容落点与品牌回首页', () => {
  const layout = read('src/layouts/MainLayout.vue')
  assert.match(layout, /<a class="skip-link" href="#main-content">跳到主要内容<\/a>/)
  assert.match(layout, /<main id="main-content" class="main-content" tabindex="-1">/)
  assert.match(layout, /\.skip-link:focus\s*\{[\s\S]*?top:\s*12px;/)
  const header = read('src/components/layout/AppHeader.vue')
  assert.match(header, /<router-link to="\/" class="header-brand" aria-label="SmartQuiz 智能刷题系统，返回首页">/)
  assert.match(header, /\.header-brand:focus-visible\s*\{[\s\S]*?outline:\s*2px solid #79bbff;/)
  // 窄屏顶栏：768px 断点内隐藏副标题/角色标签、用户名截断、退出按钮不收缩
  assert.match(header, /@media \(max-width: 768px\)\s*\{[\s\S]*?\.brand-description\s*\{\s*display:\s*none;[\s\S]*?\.role-tag\s*\{\s*display:\s*none;[\s\S]*?\.user-name\s*\{[\s\S]*?text-overflow:\s*ellipsis;[\s\S]*?\.header-right :deep\(\.el-button\)\s*\{[\s\S]*?flex-shrink:\s*0;/)
})

test('全局样式尊重 prefers-reduced-motion', () => {
  const css = read('src/style.css')
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)\s*\{[\s\S]*?animation-duration:\s*0\.01ms !important;[\s\S]*?transition-duration:\s*0\.01ms !important;/)
})

test('登录/注册页自动聚焦：注册页在配置返回、表单渲染后再聚焦', () => {
  const login = read('src/views/LoginView.vue')
  assert.match(login, /const usernameInput = ref\(null\)/)
  assert.match(login, /onMounted\([\s\S]*?nextTick\(\(\) => usernameInput\.value\?\.focus\?\.\(\)\)/)
  assert.match(login, /ref="usernameInput"/)
  assert.match(login, /role="alert"/)
  const register = read('src/views/RegisterView.vue')
  assert.match(register, /const usernameInput = ref\(null\)/)
  // 初始 ui.mode 为 closed 时表单不渲染，必须在 loadInfo 赋值后 await nextTick 再聚焦
  assert.match(register, /async function loadInfo\(\)[\s\S]*?ui\.value = registrationUiState\(await getRegistrationInfo\(\)\)[\s\S]*?await nextTick\(\)[\s\S]*?if \(ui\.value\.mode !== 'closed' && !submitted\.value\)\s*\{[\s\S]*?usernameInput\.value\?\.focus\?\.\(\)/)
  assert.match(register, /onMounted\(\(\) => \{\s*loadInfo\(\)\s*\}\)/)
  assert.match(register, /ref="usernameInput"/)
  assert.match(register, /role="status"/)
  assert.match(register, /role="alert"/)
})
