/**
 * 6.9.56 试卷反馈报告工具与页面集成单测。
 * 运行：cd frontend && node --test tests/paperReport.test.mjs
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import {
  resultLabel,
  resultTagType,
  formatTutoringPoint,
  formatRemainingSeconds,
  buildReportSummary,
  normalizePaperReport,
} from '../src/utils/paperReport.js'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(resolve(here, rel), 'utf8').replace(/\r\n/g, '\n')
const daily = read('../src/views/DailyPaperView.vue')
const dialog = read('../src/components/PaperReportDialog.vue')
const practice = read('../src/views/PracticeRunView.vue')
const wrongBook = read('../src/views/WrongBookView.vue')

test('结果文案与标签类型', () => {
  assert.equal(resultLabel('correct'), '正确')
  assert.equal(resultLabel('wrong'), '错误')
  assert.equal(resultLabel('unanswered'), '未作答')
  assert.equal(resultLabel('unknown'), '未作答')
  assert.equal(resultTagType('correct'), 'success')
  assert.equal(resultTagType('wrong'), 'danger')
  assert.equal(resultTagType('unanswered'), 'info')
})

test('需要补习知识点文案', () => {
  assert.equal(
    formatTutoringPoint({ knowledge_point_name: '极限与连续', wrong_count: 2, question_numbers: [2, 5] }),
    '极限与连续：答错 2 题（第 2、5 题）',
  )
  assert.equal(
    formatTutoringPoint({ knowledge_point_name: '', wrong_count: 1, question_numbers: [] }),
    '未分类知识点：答错 1 题',
  )
  assert.equal(formatTutoringPoint(null), '未分类知识点：答错 0 题')
})

test('解锁倒计时文案', () => {
  assert.equal(formatRemainingSeconds(null), '未设置解锁时间')
  assert.equal(formatRemainingSeconds(undefined), '未设置解锁时间')
  assert.equal(formatRemainingSeconds(0), '已到解锁时间')
  assert.equal(formatRemainingSeconds(-3), '已到解锁时间')
  assert.equal(formatRemainingSeconds(45), '约 45 秒后解锁')
  assert.equal(formatRemainingSeconds(125), '约 2 分 05 秒后解锁')
})

test('normalizePaperReport 未解锁：仅完成情况，不外泄对错', () => {
  const report = normalizePaperReport({
    paper_id: 9,
    paper_date: '2026-12-23',
    subject_name: '数学',
    source_label: '日常卷',
    is_unlocked: false,
    remaining_seconds: 300,
    completion: {
      total: 5,
      answered: 3,
      unanswered: 2,
      completion_rate: 60,
      unanswered_items: [{ order: 3, number: 4, question_id: 14 }, { order: 4, number: 5, question_id: 15 }],
      submitted: true,
    },
    result: null,
    tutoring: null,
  })
  assert.equal(report.isUnlocked, false)
  assert.equal(report.result, null)
  assert.deepEqual(report.tutoring, [])
  assert.equal(report.completion.completionRateText, '60%')
  assert.deepEqual(report.completion.unansweredNumbers, [4, 5])
  assert.equal(report.summary, '已答 3/5 题，未答 2 题，答案尚未解锁')
})

test('normalizePaperReport 已解锁：逐题结果、正确率与补习知识点', () => {
  const report = normalizePaperReport({
    paper_id: 9,
    paper_date: '2026-12-23',
    subject_name: '数学',
    source_label: '重练卷',
    is_unlocked: true,
    remaining_seconds: 0,
    completion: {
      total: 3,
      answered: 2,
      unanswered: 1,
      completion_rate: 66.7,
      unanswered_items: [{ order: 2, number: 3, question_id: 13 }],
      submitted: true,
    },
    result: {
      correct: 1,
      wrong: 1,
      answered: 2,
      accuracy: 50,
      items: [
        { order: 0, number: 1, question_id: 11, result: 'correct', knowledge_points: [{ id: 1, name: '极限' }] },
        { order: 1, number: 2, question_id: 12, result: 'wrong', knowledge_points: [{ id: 1, name: '极限' }, { id: 2, name: '积分' }] },
        { order: 2, number: 3, question_id: 13, result: 'unanswered', knowledge_points: [] },
      ],
    },
    tutoring: [
      { knowledge_point_id: 1, knowledge_point_name: '极限', wrong_count: 1, question_numbers: [2] },
    ],
  })
  assert.equal(report.isUnlocked, true)
  assert.equal(report.result.accuracyText, '50%')
  assert.equal(report.result.items[0].resultLabel, '正确')
  assert.equal(report.result.items[0].tagType, 'success')
  assert.deepEqual(report.result.items[1].knowledgePointNames, ['极限', '积分'])
  assert.equal(report.result.items[2].tagType, 'info')
  assert.equal(report.result.items[2].resultLabel, '未作答')
  assert.equal(report.tutoring[0].text, '极限：答错 1 题（第 2 题）')
  assert.equal(report.summary, '已答 2/3 题，未答 1 题，答对 1 题，答错 1 题，正确率 50%')
})

test('buildReportSummary 空数据防御', () => {
  assert.equal(buildReportSummary(null), '')
  assert.equal(buildReportSummary({}), '')
  assert.equal(
    buildReportSummary({
      completion: { total: 2, answered: 2, unanswered: 0 },
      result: { correct: 0, wrong: 2, accuracy: 0 },
    }),
    '已答 2/2 题，答对 0 题，答错 2 题，正确率 0%',
  )
})

test('页面集成：提交后自动打开报告弹窗，且提供反馈报告入口', () => {
  assert.match(daily, /PaperReportDialog/)
  assert.match(daily, /const res = await submitPaperAnswers\(currentPaper\.value\.id, payload\)/)
  assert.match(daily, /function openReportDialog\(\)/)
  assert.match(daily, /paperReportVisible\.value = true/)
  // handleSubmit 成功路径里调用 openReportDialog（在提交消息/刷新答案之后）
  assert.match(daily, /if \(isUnlocked\.value\) tryLoadAnswers\(\)\n\s*\/\/ 6\.9\.56 提交成功后自动弹出本次试卷的反馈报告\n\s*openReportDialog\(\)/)
  assert.match(daily, />反馈报告<\/el-button>/)
  assert.match(dialog, /需要补习的部分/)
  assert.match(dialog, /逐题明细/)
  assert.match(dialog, /未作答题目/)
  assert.match(dialog, /答案尚未解锁/)
})

test('页面集成：每日卷/专项练习/错题本均有复制题目入口', () => {
  assert.match(daily, /class="exam-copy-btn"[\s\S]*?>复制<\/el-button>/)
  assert.match(daily, /class="mobile-card-action"[\s\S]*?@click\.stop="handleCopy\(row\)"/)
  assert.match(daily, /handleCopy\(detailItem\)/)
  assert.match(daily, /copyTextToClipboard\(text\)/)
  assert.match(practice, /复制题目<\/el-button>/)
  assert.match(practice, /copyTextToClipboard\(text\)/)
  assert.match(wrongBook, /复制题目<\/el-button>/)
  assert.match(wrongBook, /copyTextToClipboard\(text\)/)
})
