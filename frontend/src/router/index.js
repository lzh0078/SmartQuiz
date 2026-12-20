import { createRouter, createWebHistory } from 'vue-router'
import MainLayout from '../layouts/MainLayout.vue'
import { useAuth } from '../stores/auth'

const routes = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('../views/LoginView.vue'),
    meta: { public: true },
  },
  {
    // 6.9.25：注册页公开可见；是否真正开放由后端 registration-info 决定
    path: '/register',
    name: 'Register',
    component: () => import('../views/RegisterView.vue'),
    meta: { public: true },
  },
  {
    path: '/',
    component: MainLayout,
    children: [
      {
        path: '',
        name: 'Dashboard',
        component: () => import('../views/DashboardView.vue'),
      },
      {
        path: 'daily-paper',
        name: 'DailyPaper',
        component: () => import('../views/DailyPaperView.vue'),
        meta: { requiresAuth: true },
      },
      {
        // 6.9.26 错题本（登录用户可见）
        path: 'wrong-book',
        name: 'WrongBook',
        component: () => import('../views/WrongBookView.vue'),
        meta: { requiresAuth: true },
      },
      {
        // 6.9.52 专项练习：组卷页 + 逐题作答页（登录用户可见）
        path: 'practice',
        name: 'Practice',
        component: () => import('../views/PracticeView.vue'),
        meta: { requiresAuth: true },
      },
      {
        // 6.9.53 学习统计：正确率趋势 / 薄弱知识点 / 错题重练进度
        path: 'stats',
        name: 'Stats',
        component: () => import('../views/StatsView.vue'),
        meta: { requiresAuth: true },
      },
      {
        path: 'practice/:id(\\d+)',
        name: 'PracticeRun',
        component: () => import('../views/PracticeRunView.vue'),
        meta: { requiresAuth: true },
      },
      {
        // 6.9.42 我的反馈：普通用户查看本人反馈处理进度
        path: 'my-feedback',
        name: 'MyFeedback',
        component: () => import('../views/MyFeedbackView.vue'),
        meta: { requiresAuth: true },
      },
      {
        // 6.9.42 管理员：反馈管理
        path: 'feedback-management',
        name: 'FeedbackManagement',
        component: () => import('../views/FeedbackManagementView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
      },
      {
        // 6.9.43 管理员：每日出卷规则
        path: 'paper-rules',
        name: 'PaperRuleManagement',
        component: () => import('../views/PaperRuleManagementView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'questions',
        name: 'QuestionBank',
        component: () => import('../views/QuestionBankView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'subjects',
        name: 'SubjectManagement',
        component: () => import('../views/SubjectManagementView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'knowledge-points',
        name: 'KnowledgePoint',
        component: () => import('../views/KnowledgePointView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'imports',
        name: 'ImportManagement',
        component: () => import('../views/ImportManagementView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'api-test',
        name: 'ApiTest',
        component: () => import('../views/ApiTestView.vue'),
        meta: { requiresAuth: true, requiresAdmin: true },
      },
    ],
  },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
  scrollBehavior() {
    return { top: 0 }
  },
})

/**
 * 路由守卫：等待认证状态初始化完成，避免刷新时错误跳转。
 * 后端权限是最终边界；此处仅做前端菜单/页面级拦截。
 */
router.beforeEach(async (to, from, next) => {
  const { initAuth, isAuthenticated, isAdmin } = useAuth()
  if (!useAuth().initialized.value) {
    await initAuth()
  }

  if (to.meta && to.meta.public) {
    // 已登录用户访问登录页，直接回首页。
    if (to.name === 'Login' && isAuthenticated.value) {
      next({ path: '/' })
      return
    }
    next()
    return
  }

  if (to.meta && to.meta.requiresAuth && !isAuthenticated.value) {
    next({ path: '/login', query: { redirect: to.fullPath } })
    return
  }

  if (to.meta && to.meta.requiresAdmin && !isAdmin.value) {
    // 普通用户访问管理页：拦截回首页，不泄露管理入口。
    next({ path: '/' })
    return
  }

  next()
})

export default router
