/**
 * lim/填空线样本加载（blankLine.test.mjs 与 lim_real_samples.mjs 共用）。
 *
 * - 本地开发：优先读取 _work/review/lim_samples.json（生产库导出，含题库原文，不入库）；
 * - 公开仓库 / CI：没有 _work 目录，回退到随仓库提交的合成样本 tests/fixtures/lim_samples.json
 *   （同样的字段结构与题号 188/189/190/192/208，只含合成题干，不含生产题库内容）。
 */
import fs from 'node:fs'

const REAL = new URL('../../_work/review/lim_samples.json', import.meta.url)
const FIXTURE = new URL('./fixtures/lim_samples.json', import.meta.url)

export function limSamplesSource() {
  return fs.existsSync(REAL) ? 'local _work export' : 'fixture'
}

export function loadLimSamples() {
  const target = fs.existsSync(REAL) ? REAL : FIXTURE
  return JSON.parse(fs.readFileSync(target, 'utf-8'))
}
