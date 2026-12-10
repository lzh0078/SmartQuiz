import test from 'node:test'
import assert from 'node:assert/strict'

import {
  canConfirmImport,
  describeRequestError,
  formatApplyResult,
  formatBatchRow,
  formatPreviewErrors,
  registrationUiState,
  validateRegisterForm,
} from '../src/utils/importRegistration.js'

// 1. closed 模式不显示注册入口，脚注保持原文案
test('registrationUiState: closed hides register link', () => {
  const state = registrationUiState({ mode: 'closed', need_invite: false, need_approval: false })
  assert.equal(state.showRegisterLink, false)
  assert.equal(state.needInvite, false)
  assert.equal(state.needApproval, false)
  assert.match(state.footnote, /不开放公开注册/)
})

// 2. invite 模式显示注册入口与邀请码字段
test('registrationUiState: invite needs invite code', () => {
  const state = registrationUiState({ mode: 'invite', need_invite: true, need_approval: false })
  assert.equal(state.showRegisterLink, true)
  assert.equal(state.needInvite, true)
  assert.equal(state.needApproval, false)
})

// 3. open 模式显示入口且提示需管理员启用；未知模式按 closed 兜底
test('registrationUiState: open needs approval, unknown falls back to closed', () => {
  const open = registrationUiState({ mode: 'open', need_invite: false, need_approval: true })
  assert.equal(open.showRegisterLink, true)
  assert.equal(open.needApproval, true)
  assert.match(open.footnote, /管理员启用/)
  assert.equal(registrationUiState(null).mode, 'closed')
  assert.equal(registrationUiState({ mode: 'weird' }).showRegisterLink, false)
})

// 4. 确认密码不一致必须拦截
test('validateRegisterForm: password confirmation mismatch', () => {
  const result = validateRegisterForm({
    username: 'abc_user', password: 'Strong_9527!', confirmPassword: 'different',
    inviteCode: 'code', needInvite: true,
  })
  assert.equal(result.ok, false)
  assert.match(result.message, /不一致/)
})

// 5. 邀请码只在 invite 模式必填；open 模式不要求
test('validateRegisterForm: invite code required only in invite mode', () => {
  const base = {
    username: 'abc_user', password: 'Strong_9527!', confirmPassword: 'Strong_9527!',
  }
  assert.equal(validateRegisterForm({ ...base, inviteCode: '', needInvite: true }).ok, false)
  assert.equal(validateRegisterForm({ ...base, inviteCode: '', needInvite: false }).ok, true)
  assert.equal(validateRegisterForm({ ...base, inviteCode: '  ', needInvite: true }).ok, false)
})

// 6. 预览未通过前禁止确认导入；导入中同样禁止
test('canConfirmImport: gates apply until preview succeeds', () => {
  const ready = { previewed: true, previewOk: true, importing: false, file: {}, subjectId: 3 }
  assert.equal(canConfirmImport(ready), true)
  assert.equal(canConfirmImport({ ...ready, previewed: false }), false)
  assert.equal(canConfirmImport({ ...ready, previewOk: false }), false)
  assert.equal(canConfirmImport({ ...ready, importing: true }), false)
  assert.equal(canConfirmImport({ ...ready, file: null }), false)
  assert.equal(canConfirmImport({ ...ready, subjectId: '' }), false)
})

// 7. 失败行渲染：行号/原因/题干前 40 字，不能把对象直接丢给界面
test('formatPreviewErrors: renders line, reason and truncated snippet', () => {
  const rows = formatPreviewErrors([
    { line: 7, reason: '答案选项不存在', snippet: 'x'.repeat(60) },
    null,
  ])
  assert.equal(rows.length, 2)
  assert.equal(rows[0].line, 7)
  assert.equal(rows[0].reason, '答案选项不存在')
  assert.ok(rows[0].sample.endsWith('…'))
  assert.equal(rows[0].sample.length, 41)
  assert.equal(rows[1].reason, '未知原因')
})

// 8. 导入结果卡片文案可读，batch_id 有占位
test('formatApplyResult: readable summary', () => {
  const result = formatApplyResult({ success: 12, duplicate: 3, failed: 1, batch_id: 42 })
  assert.deepEqual(
    { success: result.success, duplicate: result.duplicate, failed: result.failed, batchId: result.batchId },
    { success: 12, duplicate: 3, failed: 1, batchId: 42 },
  )
  assert.equal(result.text, '成功 12 / 重复 3 / 失败 1')
  assert.equal(formatApplyResult(null).batchId, '-')
})

// 9. 批次列表行：时间格式化、文件名回退、统计默认 0
test('formatBatchRow: stable display fields', () => {
  const row = formatBatchRow({
    id: 9, imported_at: '2026-12-10T14:20:31.123Z', source_filename: 'a.jsonl',
    subject_name: 'C程序设计', success_count: 5, failed_count: 0, status: 'success',
  })
  assert.equal(row.importedAt, '2026-12-10 14:20:31')
  assert.equal(row.filename, 'a.jsonl')
  assert.equal(row.subject, 'C程序设计')
  assert.equal(row.duplicate, 0)
  assert.equal(formatBatchRow({ file_name: 'legacy.jsonl' }).filename, 'legacy.jsonl')
})

// 10-12. 错误文案：不出 [object Object]，403/429 有人话，detail 优先
test('describeRequestError: never returns object string', () => {
  const text = describeRequestError({ response: { status: 400, data: { code: 'X' } } }, '导入失败')
  assert.ok(!text.includes('[object Object]'))
  assert.equal(text, '导入失败：HTTP 400')
})

test('describeRequestError: uses detail when available', () => {
  const text = describeRequestError(
    { response: { status: 400, data: { code: 'IMPORT_INVALID', detail: '文件超过 5 MB 上限' } } },
    '校验失败',
  )
  assert.equal(text, '校验失败：文件超过 5 MB 上限')
})

test('describeRequestError: permission and rate-limit messages', () => {
  assert.match(describeRequestError({ response: { status: 403 } }, '导入失败'), /没有权限/)
  assert.match(describeRequestError({ response: { status: 429 } }, '注册失败'), /频繁/)
  assert.match(describeRequestError({}, '操作失败'), /网络异常/)
})
