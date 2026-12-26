import request from './request'

/**
 * 首页四卡片汇总（登录用户，只读）。
 * 6.9.61：一次返回题目/学科总数、我的作答（最近 30 份可见非练习卷中已解锁卷的
 * 作答数与答对数）、今日试卷信息；替代旧版「全量题目 + 试卷列表 + 逐卷答案」。
 */
export function getDashboardSummary() {
  return request.get('/dashboard/summary/')
}
