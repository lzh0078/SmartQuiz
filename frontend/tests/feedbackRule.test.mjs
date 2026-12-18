import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildReportPatchPayload,
  buildRulePayload,
  countTotals,
  createEmptyRuleDraft,
  difficultyLabel,
  extractErrorDetail,
  extractFieldErrors,
  formatDateTime,
  normalizeWorkflow,
  previewDifficultyRows,
  previewTypeRows,
  questionTypeLabel,
  reasonLabel,
  reportFormFromDetail,
  ruleDraftFromRule,
  statusMeta,
  summarizeRuleChange,
  toNonNegativeInt,
  validateReportForm,
  validateRuleDraft,
} from '../src/utils/feedback.js'

test('normalizeWorkflow 兼容新旧状态值', () => {
  assert.equal(normalizeWorkflow('new'), 'pending')
  assert.equal(normalizeWorkflow('fixed'), 'resolved')
  assert.equal(normalizeWorkflow('ignored'), 'rejected')
  assert.equal(normalizeWorkflow('processing'), 'processing')
  assert.equal(normalizeWorkflow('resolved'), 'resolved')
  assert.equal(normalizeWorkflow(''), 'pending')
  assert.equal(normalizeWorkflow(undefined), 'pending')
})

test('statusMeta 返回标签与 tagType，未知值安全降级', () => {
  assert.equal(statusMeta('fixed').label, '已解决')
  assert.equal(statusMeta('fixed').tagType, 'success')
  assert.equal(statusMeta('ignored').label, '已驳回')
  assert.equal(statusMeta('weird').label, 'weird')
  assert.equal(statusMeta('weird').tagType, 'info')
})

test('标签函数：reason / questionType / difficulty 未命中时降级', () => {
  assert.equal(reasonLabel('suggestion'), '其他建议')
  assert.equal(reasonLabel('unknown'), 'unknown')
  assert.equal(reasonLabel(''), '—')
  assert.equal(questionTypeLabel('multiple'), '多选题')
  assert.equal(questionTypeLabel('x'), 'x')
  assert.equal(difficultyLabel(2), '中等')
  assert.equal(difficultyLabel(null), '—')
  assert.equal(difficultyLabel(9), '9')
})

test('formatDateTime 格式化有效时间，非法值原样返回', () => {
  assert.equal(formatDateTime(''), '—')
  assert.equal(formatDateTime(null), '—')
  assert.equal(formatDateTime('不是时间'), '不是时间')
  assert.match(formatDateTime('2026-12-18T12:42:11Z'), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/)
})

test('reportFormFromDetail 映射旧状态并保留文本', () => {
  const form = reportFormFromDetail({
    status: 'fixed',
    admin_reply: '已修正',
    internal_note: '内部记录',
  })
  assert.deepEqual(form, { status: 'resolved', admin_reply: '已修正', internal_note: '内部记录' })
  assert.deepEqual(reportFormFromDetail(null), { status: 'pending', admin_reply: '', internal_note: '' })
})

test('buildReportPatchPayload 去首尾空白并规范化状态', () => {
  assert.deepEqual(
    buildReportPatchPayload({ status: 'ignored', admin_reply: '  已处理  ', internal_note: ' 备注 ' }),
    { status: 'rejected', admin_reply: '已处理', internal_note: '备注' },
  )
  assert.deepEqual(buildReportPatchPayload({}), {
    status: 'pending',
    admin_reply: '',
    internal_note: '',
  })
})

test('validateReportForm 校验长度上限', () => {
  assert.deepEqual(validateReportForm({ status: 'pending', admin_reply: '', internal_note: '' }), [])
  const errors = validateReportForm({
    status: 'resolved',
    admin_reply: 'a'.repeat(1001),
    internal_note: 'b'.repeat(1001),
  })
  assert.equal(errors.length, 2)
  assert.ok(errors[0].includes('公开处理意见'))
  assert.ok(errors[1].includes('内部备注'))
})

test('createEmptyRuleDraft 默认值完整', () => {
  const draft = createEmptyRuleDraft(3)
  assert.equal(draft.subject, '3')
  assert.equal(draft.total_questions, 20)
  assert.deepEqual(draft.type_counts, { single: 0, multiple: 0, judgment: 0, fill: 0, short_answer: 0 })
  assert.deepEqual(draft.difficulty_counts, { '1': 0, '2': 0, '3': 0 })
  assert.equal(draft.version, null)
})

test('ruleDraftFromRule 补齐缺失键并保留版本号', () => {
  const draft = ruleDraftFromRule({
    subject_id: 2,
    name: '数学规则',
    total_questions: 10,
    type_counts: { single: 6, fill: 4 },
    difficulty_counts: { '1': 4, '2': 6 },
    is_enabled: false,
    effective_from: '2026-12-01T00:00:00',
    effective_until: null,
    note: '备注',
    version: 3,
  })
  assert.equal(draft.subject, '2')
  assert.equal(draft.name, '数学规则')
  assert.deepEqual(draft.type_counts, { single: 6, multiple: 0, judgment: 0, fill: 4, short_answer: 0 })
  assert.deepEqual(draft.difficulty_counts, { '1': 4, '2': 6, '3': 0 })
  assert.equal(draft.is_enabled, false)
  assert.equal(draft.version, 3)
})

test('toNonNegativeInt 仅接受非负整数', () => {
  assert.equal(toNonNegativeInt(''), 0)
  assert.equal(toNonNegativeInt(null), 0)
  assert.equal(toNonNegativeInt('12'), 12)
  assert.equal(toNonNegativeInt(0), 0)
  assert.ok(Number.isNaN(toNonNegativeInt('-1')))
  assert.ok(Number.isNaN(toNonNegativeInt('1.5')))
  assert.ok(Number.isNaN(toNonNegativeInt('abc')))
  assert.ok(Number.isNaN(toNonNegativeInt(-2)))
  assert.ok(Number.isNaN(toNonNegativeInt(1.2)))
})

test('validateRuleDraft 合法草稿无错误', () => {
  const draft = createEmptyRuleDraft(1)
  draft.total_questions = 6
  draft.type_counts = { single: 3, multiple: 1, judgment: 1, fill: 1, short_answer: 0 }
  draft.difficulty_counts = { '1': 2, '2': 3, '3': 1 }
  assert.deepEqual(validateRuleDraft(draft), {})
  assert.deepEqual(countTotals(draft).typeTotal, 6)
  assert.deepEqual(countTotals(draft).difficultyTotal, 6)
})

test('validateRuleDraft 拦截合计不一致', () => {
  const draft = createEmptyRuleDraft(1)
  draft.total_questions = 6
  draft.type_counts = { single: 3, multiple: 0, judgment: 0, fill: 0, short_answer: 0 }
  draft.difficulty_counts = { '1': 6, '2': 0, '3': 0 }
  const errors = validateRuleDraft(draft)
  assert.equal(errors.type_counts, '题型数量合计 3 与每日总题数 6 不一致')
  assert.equal(errors.difficulty_counts, undefined)
})

test('validateRuleDraft 拦截非法总题数/学科/名称', () => {
  const draft = createEmptyRuleDraft('')
  draft.name = '   '
  draft.total_questions = 0
  const errors = validateRuleDraft(draft)
  assert.ok(errors.name)
  assert.ok(errors.subject)
  assert.ok(errors.total_questions)
  draft.total_questions = 501
  assert.ok(validateRuleDraft(draft).total_questions.includes('500'))
})

test('validateRuleDraft 拦截非法计数与时间窗', () => {
  const draft = createEmptyRuleDraft(1)
  draft.total_questions = 2
  draft.type_counts.single = -1
  draft.difficulty_counts['1'] = 2
  draft.effective_from = '2026-12-10T00:00:00'
  draft.effective_until = '2026-12-09T00:00:00'
  draft.note = 'n'.repeat(501)
  draft.change_note = 'c'.repeat(501)
  const errors = validateRuleDraft(draft)
  assert.ok(errors.type_counts)
  assert.ok(errors.effective_until.includes('晚于'))
  assert.ok(errors.note)
  assert.ok(errors.change_note)
})

test('buildRulePayload 创建不带 version，更新携带 version', () => {
  const draft = createEmptyRuleDraft(5)
  draft.name = ' 规则 '
  draft.total_questions = 2
  draft.type_counts.single = 2
  draft.difficulty_counts['1'] = 2
  draft.effective_from = '2026-12-01T00:00:00'
  draft.change_note = ' 首次配置 '
  const createPayload = buildRulePayload(draft, { includeVersion: false })
  assert.equal('version' in createPayload, false)
  assert.equal(createPayload.subject, 5)
  assert.equal(createPayload.name, '规则')
  assert.equal(createPayload.effective_until, null)
  assert.equal(createPayload.change_note, '首次配置')
  assert.deepEqual(createPayload.type_counts, { single: 2, multiple: 0, judgment: 0, fill: 0, short_answer: 0 })
  draft.version = 4
  const updatePayload = buildRulePayload(draft)
  assert.equal(updatePayload.version, 4)
})

test('extractFieldErrors 与 extractErrorDetail 解析后端校验错误', () => {
  const error = {
    response: {
      status: 400,
      data: {
        status: ['状态非法'],
        admin_reply: '处理意见过长',
        code: 'IGNORED',
        detail: '不应作为字段',
      },
    },
  }
  assert.deepEqual(extractFieldErrors(error), { status: '状态非法', admin_reply: '处理意见过长' })
  assert.ok(extractErrorDetail(error, '保存失败').includes('不应作为字段'))
  const fieldOnly = { response: { status: 400, data: { admin_reply: '处理意见过长' } } }
  assert.ok(extractErrorDetail(fieldOnly, '保存失败').includes('处理意见过长'))
  assert.ok(extractErrorDetail({ response: { status: 409, data: { code: 'RULE_VERSION_CONFLICT', detail: '版本冲突' } } }, '保存失败').includes('版本冲突'))
  assert.ok(extractErrorDetail({ request: {} }, '保存失败').includes('连接失败'))
})

test('previewTypeRows / previewDifficultyRows 按固定顺序补齐缺失项', () => {
  const preview = {
    by_type: { single: { label: '单选题', target: 2, available: 1, used_excluded: 3, selected: 1, missing: 1 } },
    by_difficulty: { '2': { label: '中等', target: 2, available: 2, used_excluded: 0, selected: 2, missing: 0 } },
  }
  const types = previewTypeRows(preview)
  assert.equal(types.length, 5)
  assert.equal(types[0].label, '单选题')
  assert.equal(types[0].missing, 1)
  assert.equal(types[4].key, 'short_answer')
  assert.equal(types[4].target, 0)
  const diffs = previewDifficultyRows(preview)
  assert.deepEqual(diffs.map((r) => r.key), ['1', '2', '3'])
  assert.equal(diffs[1].selected, 2)
})

test('summarizeRuleChange 生成可读差异', () => {
  const before = {
    name: '旧规则',
    total_questions: 20,
    type_counts: { single: 10, multiple: 0, judgment: 0, fill: 10, short_answer: 0 },
    difficulty_counts: { '1': 10, '2': 10, '3': 0 },
    is_enabled: true,
    effective_from: null,
    effective_until: null,
    note: '',
  }
  const after = {
    ...before,
    name: '新规则',
    total_questions: 25,
    type_counts: { ...before.type_counts, single: 15 },
    difficulty_counts: { ...before.difficulty_counts, '3': 5 },
    is_enabled: false,
    note: '调整难度',
  }
  const lines = summarizeRuleChange(before, after)
  assert.ok(lines.some((line) => line.includes('每日总题数：20 → 25')))
  assert.ok(lines.some((line) => line.includes('单选题：10 → 15')))
  assert.ok(lines.some((line) => line.includes('困难难度：0 → 5')))
  assert.ok(lines.some((line) => line.includes('启用状态：启用 → 停用')))
  assert.ok(lines.some((line) => line.includes('调整难度')))
  assert.deepEqual(summarizeRuleChange(before, before), [])
  assert.deepEqual(summarizeRuleChange(null, null), [])
})
