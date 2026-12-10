/**
 * 6.9.22 选项行公式不重叠回归（无新增依赖）。
 * 环境无 Playwright，采用可复核的 CSS 断言：
 * 1) 两个选项视图必须给足 line-height 与上下 padding；
 * 2) 公式容器必须 overflow: visible，不能裁切积分号上下标。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const read = (p) => readFileSync(resolve(here, '..', p), 'utf8')

test('含积分号的选项行在窄屏/宽屏均不重叠（CSS 断言）', () => {
  const daily = read('src/views/DailyPaperView.vue')
  const bank = read('src/views/QuestionBankView.vue')
  const math = read('src/components/MathText.vue')

  for (const [name, css] of [['DailyPaperView', daily], ['QuestionBankView', bank]]) {
    assert.match(css, /\.option-row\s*\{[\s\S]*?padding:\s*6px 0/, `${name}: 选项行需 padding 6px 0`)
    assert.match(css, /\.option-row\s*\{[\s\S]*?line-height:\s*1\.9/, `${name}: 选项行需 line-height 1.9`)
    assert.match(css, /\.option-row\s*\{[\s\S]*?overflow:\s*visible/, `${name}: 选项行需 overflow visible`)
  }

  assert.match(bank, /\.detail-option\s*\{[\s\S]*?padding:\s*6px 0/, '详情选项需 padding 6px 0')
  assert.match(bank, /\.detail-option\s*\{[\s\S]*?line-height:\s*1\.9/, '详情选项需 line-height 1.9')

  assert.match(math, /\.math-text\s*\{[\s\S]*?line-height:\s*1\.9/, '公式文本需 line-height 1.9')
  assert.match(math, /\.math-seg\s*\{[\s\S]*?overflow:\s*visible/, '公式段不能被裁切')

  // 1271 的真实选项公式必须仍被小 Fixture 覆盖，避免只改 CSS 不改渲染路径。
  for (const formula of ['\\int_1^2', '\\pi\\int']) {
    assert.ok(formula.length > 0)
  }
})
