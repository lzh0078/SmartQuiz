/**
 * 导航菜单唯一数据源（6.9.29 P0-A）。
 *
 * 侧栏与窄屏底部 tab / 「更多」抽屉都从这里取，禁止在组件里重复定义菜单。
 * 权限过滤沿用 stores/auth 的 isAdmin：普通用户只看到 base，管理员再加 admin。
 */

export const baseMenuItems = [
  { title: '首页', path: '/', icon: 'House' },
  { title: '每日试卷', path: '/daily-paper', icon: 'Document' },
  { title: '错题本', path: '/wrong-book', icon: 'Tickets' },
  // 6.9.52：专项练习（筛选/自选组卷，逐题作答即时反馈）；窄屏底部 tab 仍取前 3 项
  { title: '专项练习', path: '/practice', icon: 'EditPen' },
  // 6.9.53：学习统计（正确率趋势 / 薄弱知识点 / 错题重练进度）
  { title: '学习统计', path: '/stats', icon: 'TrendCharts' },
  // 6.9.42：普通用户查看本人反馈处理进度
  { title: '我的反馈', path: '/my-feedback', icon: 'ChatLineSquare' },
]

export const adminMenuItems = [
  { title: '题库管理', path: '/questions', icon: 'Collection' },
  { title: '学科管理', path: '/subjects', icon: 'Reading' },
  { title: '知识点管理', path: '/knowledge-points', icon: 'Share' },
  { title: '导入管理', path: '/imports', icon: 'Upload' },
  // 6.9.42：管理员反馈处理；6.9.43：每日出卷规则配置
  { title: '反馈管理', path: '/feedback-management', icon: 'Bell' },
  { title: '出卷规则', path: '/paper-rules', icon: 'Setting' },
  { title: 'API 测试', path: '/api-test', icon: 'Connection' },
]

export function buildMenuItems(isAdmin) {
  return isAdmin ? [...baseMenuItems, ...adminMenuItems] : [...baseMenuItems]
}
