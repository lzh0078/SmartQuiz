// 6.9.29 移动端验证共用：Playwright(msedge) + 前端 API mock（不连后端、不写库）
const { chromium } = require('C:/Users/29804/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright')

const BASE = 'http://127.0.0.1:5173'

function localDate(d = new Date()) {
  const p = n => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

function fixtures() {
  const today = localDate()
  const generatedAt = new Date(Date.now() - 60000).toISOString()
  const unlockedAt = new Date(Date.now() - 30000).toISOString()
  const question = {
    id: 101,
    subject: 1,
    subject_name: '数学',
    content: '设函数 y=y(x) 由方程 x²+y²=1 确定，求 dy/dx。',
    question_type: 'single',
    difficulty: 2,
    status: 'published',
    review_status: 'approved',
    answer: { B: true },
    explanation: '两边对 x 求导。',
    knowledge_points: [{ id: 1, name: '导数与微分' }],
    options: [
      { id: 1, label: 'A', content: 'x/y' },
      { id: 2, label: 'B', content: '-x/y' },
      { id: 3, label: 'C', content: 'y/x' },
      { id: 4, label: 'D', content: '-y/x' },
    ],
    created_at: generatedAt,
    updated_at: generatedAt,
  }
  const paper = {
    id: 9,
    paper_date: today,
    generated_at: generatedAt,
    answer_unlock_at: unlockedAt,
    question_count: 2,
    status: 'ready',
    source: 'daily',
    subject_id: 1,
    subject_name: '数学',
    owner: null,
    selection_report: { profile: 'math_shanxi_exam_19', total_reused: 0 },
    papers: [{ id: 9, paper_date: today, question_count: 2, status: 'ready', subject_id: 1 }],
    items: [
      {
        question_id: 101,
        order: 0,
        difficulty: 2,
        snapshot: {
          question_id: 101,
          content: question.content,
          question_type: 'single',
          knowledge_points: [{ id: 1, name: '导数与微分' }],
          options: question.options.map(o => ({ label: o.label, content: o.content })),
        },
      },
      {
        question_id: 102,
        order: 1,
        difficulty: 1,
        snapshot: {
          question_id: 102,
          content: '填空： dy/dx 的表达式为 ____。',
          question_type: 'fill',
          knowledge_points: [{ id: 1, name: '导数与微分' }],
          options: [],
        },
      },
    ],
  }
  return { today, question, paper }
}

async function newMobilePage(browser, viewport, isAdmin = true) {
  const ctx = await browser.newContext({ viewport, ignoreHTTPSErrors: true })
  const page = await ctx.newPage()
  const errors = []
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', e => errors.push('PAGEERROR: ' + e.message))

  const { question, paper } = fixtures()
  // 必须锚定 /api/ 前缀：否则 /src/api/request.js 也会被误当接口拦截
  await page.route(/^http:\/\/127\.0\.0\.1:5173\/api\//, async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    let status = 200
    let body
    if (path === '/api/auth/csrf/') body = { detail: 'ok' }
    else if (path === '/api/auth/me/') {
      body = { user: { id: 1, username: isAdmin ? 'admin' : 'reader', is_staff: isAdmin } }
    } else if (path === '/api/questions/') body = [question]
    else if (path === '/api/questions/101/') body = question
    else if (path === '/api/subjects/') body = [
      { id: 1, name: '数学', description: '', is_active: true },
    ]
    else if (path === '/api/knowledge-points/') body = [
      { id: 1, name: '导数与微分', subject: 1, subject_name: '数学', parent: null },
    ]
    else if (path === '/api/papers/status/') {
      body = {
        paper_date: paper.paper_date,
        has_paper: true,
        paper_id: paper.id,
        can_generate: true,
        message: 'ok',
        total_available: 100,
        by_difficulty: {
          '1': { available: 40, fresh_candidates: 40, history_candidates: 0 },
          '2': { available: 40, fresh_candidates: 40, history_candidates: 0 },
          '3': { available: 20, fresh_candidates: 20, history_candidates: 0 },
        },
        subjects: [{
          subject_id: 1, subject_name: '数学', available: 100,
          can_generate: true, has_paper: true, paper_id: paper.id, reason: '',
          by_difficulty: {},
        }],
      }
    } else if (path === '/api/papers/today/' || path === '/api/papers/9/') body = paper
    else if (path === '/api/papers/') body = paper.papers
    else if (path === '/api/papers/9/answers/') {
      body = {
        server_now: new Date().toISOString(),
        items: [
          { question_id: 101, answer: { B: true }, submitted: false, is_correct: false, explanation: '' },
        ],
      }
    } else if (path === '/api/wrong-book/summary/') {
      body = {
        total: 2, unmastered_total: 1, mastered_total: 1,
        groups: [{
          knowledge_point_id: 1, knowledge_point_name: '导数与微分',
          subject_name: '数学', total: 2, unmastered: 1, mastered: 1,
          last_wrong_at: new Date().toISOString(),
        }],
      }
    } else if (path === '/api/wrong-book/items/') {
      body = {
        count: 1,
        results: [{
          id: 1, question_id: 101, content: question.content,
          answer: { B: true }, user_answer: { A: true }, explanation: '两边对 x 求导。',
          wrong_count: 2, correct_streak: 0, is_mastered: false,
        }],
      }
    } else if (path === '/api/imports/') body = { count: 0, results: [] }
    else if (path === '/api/question-reports/') body = []
    else body = {}
    await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  })
  return { ctx, page, errors }
}

module.exports = { chromium, BASE, localDate, newMobilePage }
