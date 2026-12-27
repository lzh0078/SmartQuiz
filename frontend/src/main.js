import { createApp } from 'vue'
import {
  ElAlert,
  ElButton,
  ElCard,
  ElCheckbox,
  ElCheckboxGroup,
  ElCol,
  ElConfigProvider,
  ElDatePicker,
  ElDescriptions,
  ElDescriptionsItem,
  ElDialog,
  ElDivider,
  ElDrawer,
  ElEmpty,
  ElForm,
  ElFormItem,
  ElIcon,
  ElInput,
  ElInputNumber,
  ElLink,
  ElMenu,
  ElMenuItem,
  ElOption,
  ElPagination,
  ElProgress,
  ElRadio,
  ElRadioButton,
  ElRadioGroup,
  ElRow,
  ElSelect,
  ElSkeleton,
  ElSwitch,
  ElTabPane,
  ElTabs,
  ElTable,
  ElTableColumn,
  ElTag,
  ElText,
  ElTimeline,
  ElTimelineItem,
  ElTooltip,
  ElUpload,
} from 'element-plus'
import {
  ArrowRight,
  Bell,
  ChatLineSquare,
  CircleCheckFilled,
  CircleCloseFilled,
  Collection,
  Connection,
  Document,
  EditPen,
  House,
  More,
  Reading,
  Setting,
  Share,
  Tickets,
  TrendCharts,
  Upload,
} from '@element-plus/icons-vue'
// 6.9.63 D2：按需引入 Element Plus 组件与图标样式（不再整包 app.use + 全量 index.css），
// 主包显著变小；中文语言环境由 App.vue 的 el-config-provider 提供。
import 'element-plus/es/components/base/style/css'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/card/style/css'
import 'element-plus/es/components/checkbox/style/css'
import 'element-plus/es/components/checkbox-group/style/css'
import 'element-plus/es/components/col/style/css'
import 'element-plus/es/components/date-picker/style/css'
import 'element-plus/es/components/descriptions/style/css'
import 'element-plus/es/components/descriptions-item/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/divider/style/css'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/icon/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/link/style/css'
import 'element-plus/es/components/menu/style/css'
import 'element-plus/es/components/menu-item/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/option/style/css'
import 'element-plus/es/components/pagination/style/css'
import 'element-plus/es/components/progress/style/css'
import 'element-plus/es/components/radio/style/css'
import 'element-plus/es/components/radio-button/style/css'
import 'element-plus/es/components/radio-group/style/css'
import 'element-plus/es/components/row/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/skeleton/style/css'
import 'element-plus/es/components/switch/style/css'
import 'element-plus/es/components/tab-pane/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import 'element-plus/es/components/tabs/style/css'
import 'element-plus/es/components/tag/style/css'
import 'element-plus/es/components/text/style/css'
import 'element-plus/es/components/timeline/style/css'
import 'element-plus/es/components/timeline-item/style/css'
import 'element-plus/es/components/tooltip/style/css'
import 'element-plus/es/components/upload/style/css'
import './style.css'
import './styles/mobile.css'
import App from './App.vue'
import router from './router'
import { setAuthHandlers } from './api/request'
import { useAuth } from './stores/auth'

const app = createApp(App)

// 6.9.63 D2：按需注册 Element Plus 组件（原先整体 app.use(ElementPlus) 会打进全部组件）。
const ELEMENT_COMPONENTS = [
  ElAlert,
  ElButton,
  ElCard,
  ElCheckbox,
  ElCheckboxGroup,
  ElCol,
  ElConfigProvider,
  ElDatePicker,
  ElDescriptions,
  ElDescriptionsItem,
  ElDialog,
  ElDivider,
  ElDrawer,
  ElEmpty,
  ElForm,
  ElFormItem,
  ElIcon,
  ElInput,
  ElInputNumber,
  ElLink,
  ElMenu,
  ElMenuItem,
  ElOption,
  ElPagination,
  ElProgress,
  ElRadio,
  ElRadioButton,
  ElRadioGroup,
  ElRow,
  ElSelect,
  ElSkeleton,
  ElSwitch,
  ElTabPane,
  ElTabs,
  ElTable,
  ElTableColumn,
  ElTag,
  ElText,
  ElTimeline,
  ElTimelineItem,
  ElTooltip,
  ElUpload,
]
for (const component of ELEMENT_COMPONENTS) {
  app.use(component)
}

// 6.9.63 D2：只注册实际用到的图标（菜单 icon 字段按名称动态渲染，故需全局注册）。
// 原先全量注册 @element-plus/icons-vue 的所有图标到全局组件，体积大且拖慢首屏。
const ICONS = [
  ArrowRight,
  Bell,
  ChatLineSquare,
  CircleCheckFilled,
  CircleCloseFilled,
  Collection,
  Connection,
  Document,
  EditPen,
  House,
  More,
  Reading,
  Setting,
  Share,
  Tickets,
  TrendCharts,
  Upload,
]
for (const icon of ICONS) {
  app.component(icon.name, icon)
}

const { clearUser } = useAuth()

// 注册认证响应处理器，避免 request.js 与 stores/auth.js 循环依赖。
// 401（会话过期）：清身份并跳转登录；不动 localStorage（本就不存凭据）。
// 403：权限拒绝或 CSRF 失败，均不清空有效会话，交由页面自行提示。
setAuthHandlers({
  onUnauthorized: () => {
    clearUser()
    if (router.currentRoute.value.name !== 'Login') {
      router.replace({
        path: '/login',
        query: { redirect: router.currentRoute.value.fullPath },
      })
    }
  },
  onForbidden: () => {
    // 不自动清会话；403 由具体页面按响应 code 处理。
  },
})

// 注册 Vue Router
app.use(router)
app.mount('#app')
