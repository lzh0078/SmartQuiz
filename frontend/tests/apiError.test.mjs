/**
 * 6.9.67 统一 API 错误信息提取（utils/apiError.js）回归。
 * 覆盖超时 / 网络不可达 / 各类 HTTP 状态码与权限判断辅助。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  extractApiErrorMessage,
  isAuthError,
  shouldRefreshAfterError,
} from '../src/utils/apiError.js'

const httpError = (status, data) => ({
  response: { status, data },
  message: 'Request failed',
})

test('超时错误与网络不可达分开提示', () => {
  const timeout = { code: 'ECONNABORTED', message: 'timeout of 10000ms exceeded', request: {} }
  assert.equal(extractApiErrorMessage(timeout, '加载失败'), '加载失败：请求超时，请稍后重试')

  const timeoutByMessage = { message: 'timeout of 10000ms exceeded', request: {} }
  assert.equal(extractApiErrorMessage(timeoutByMessage, '加载失败'), '加载失败：请求超时，请稍后重试')

  const offline = { request: {}, message: 'Network Error' }
  assert.equal(offline && extractApiErrorMessage(offline, '加载失败'), '加载失败：连接失败，请检查网络或后端服务是否运行')

  const setupError = { message: 'Invalid URL' }
  assert.equal(extractApiErrorMessage(setupError, '加载失败'), '加载失败：Invalid URL')
})

test('400 校验错误：detail / 字段名 / 兜底文案', () => {
  assert.equal(
    extractApiErrorMessage(httpError(400, { detail: '参数非法' }), '保存失败'),
    '保存失败：参数非法',
  )
  assert.equal(
    extractApiErrorMessage(httpError(400, { username: ['不能为空'] }), '保存失败'),
    '保存失败（username）：不能为空',
  )
  assert.equal(
    extractApiErrorMessage(httpError(400, { code: 'BAD', foo: 'bar' }), '保存失败'),
    '保存失败（foo）：bar',
  )
  assert.equal(
    extractApiErrorMessage(httpError(400, {}), '保存失败'),
    '保存失败：提交的数据未通过校验',
  )
})

test('403 / 404 / 409 / 5xx 文案', () => {
  assert.equal(
    extractApiErrorMessage(httpError(403, {}), '操作'),
    '操作：当前账号没有此操作权限',
  )
  assert.equal(
    extractApiErrorMessage(httpError(404, {}), '加载'),
    '加载：目标数据不存在，可能已被删除，列表将自动刷新',
  )
  assert.equal(
    extractApiErrorMessage(httpError(409, { detail: '今天已生成' }), '生成'),
    '生成：今天已生成',
  )
  assert.equal(
    extractApiErrorMessage(httpError(409, { code: 'ANSWER_LOCKED' }), '生成'),
    '生成：ANSWER_LOCKED',
  )
  assert.equal(
    extractApiErrorMessage(httpError(409, {}), '生成'),
    '生成：资源正在被使用',
  )
  assert.equal(
    extractApiErrorMessage(httpError(503, {}), '加载'),
    '加载：服务器错误，请稍后重试',
  )
})

test('其他状态与字符串响应', () => {
  assert.equal(extractApiErrorMessage(httpError(418, 'teapot'), '请求'), '请求：teapot')
  assert.equal(extractApiErrorMessage(httpError(302, {}), '请求'), '请求：HTTP 302')
  assert.equal(extractApiErrorMessage({ response: {} }, '请求'), '请求：HTTP 未知')
})

test('权限与刷新判断辅助', () => {
  assert.equal(isAuthError(httpError(401, {})), true)
  assert.equal(isAuthError(httpError(403, {})), true)
  assert.equal(isAuthError(httpError(400, {})), false)
  assert.equal(isAuthError({}), false)
  assert.equal(shouldRefreshAfterError(httpError(404, {})), true)
  assert.equal(shouldRefreshAfterError(httpError(400, {})), false)
})
