<template>
  <div class="page-container">
    <el-card class="paper-card">
      <template #header>
        <div class="header-row">
          <span class="page-title">每日试卷</span>
          <el-tag v-if="retestMode" type="success" effect="dark" size="small" class="retest-tag">重练卷</el-tag>
          <div class="header-actions">
            <el-date-picker
              v-model="selectedDate"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="选择日期"
              :clearable="false"
              style="width: 160px"
              @change="onDateChange"
            />
            <el-button v-if="currentPaper && answeredCount > 0" @click="openReportDialog">反馈报告</el-button>
            <el-button :loading="loading" @click="loadAll">刷新</el-button>
            <el-button
              v-if="isAdmin"
              type="primary"
              :loading="generating"
              @click="handleGenerate"
            >
              生成今日试卷
            </el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="loginHint"
        title="请先登录后再操作，管理员账号可执行生成试卷等管理操作。"
        type="warning"
        show-icon
        :closable="false"
        class="hint-alert"
      />
      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        class="hint-alert"
        @close="errorMessage = ''"
      />

      <!-- 题库不足提示 -->
      <el-alert
        v-if="statusInfo && !statusInfo.can_generate && !currentPaper"
        type="warning"
        show-icon
        :closable="false"
        class="hint-alert"
      >
        <template #title>
          题库不足，无法生成完整 20 题试卷
        </template>
        <template #default>
          <div v-if="statusInfo" class="insufficient-detail">
            <span>{{ statusInfo.message }}</span>
            <div class="difficulty-stats">
              <span>简单：{{ statusInfo.by_difficulty['1'].fresh_candidates }} 道未重复 / {{ statusInfo.by_difficulty['1'].available }} 道可用</span>
              <span>中等：{{ statusInfo.by_difficulty['2'].fresh_candidates }} 道未重复 / {{ statusInfo.by_difficulty['2'].available }} 道可用</span>
              <span>困难：{{ statusInfo.by_difficulty['3'].fresh_candidates }} 道未重复 / {{ statusInfo.by_difficulty['3'].available }} 道可用</span>
              <span>题库总计：{{ statusInfo.total_available }} 道（目标 20 道）</span>
            </div>
          </div>
        </template>
      </el-alert>

      <!-- 6.9.12 学科切换：只显示当天已出卷的学科 -->
      <div v-if="isToday && subjectTabs.length" class="subject-tabs">
        <el-tabs v-model="activeSubject" type="card" @tab-change="onSubjectChange">
          <el-tab-pane
            v-for="tab in subjectTabs"
            :key="String(tab.id)"
            :label="tab.name"
            :name="String(tab.id)"
          />
        </el-tabs>
      </div>

      <!-- 题量不足的学科：单列提示，不影响其他学科出卷 -->
      <el-alert
        v-if="isToday && insufficientSubjects.length"
        type="info"
        show-icon
        :closable="false"
        class="hint-alert"
      >
        <template #title>部分学科题目不足，今日未出卷</template>
        <template #default>
          <div class="insufficient-list">
            <span v-for="item in insufficientSubjects" :key="item.subject_id">
              {{ item.subject_name }}：approved {{ item.available }} 道 &lt; 20
            </span>
          </div>
        </template>
      </el-alert>

      <!-- 6.9.63 P3：首屏加载骨架屏（已有试卷后不再显示） -->
      <ViewSkeleton v-if="loading && !currentPaper" :rows="8" />

      <!-- 试卷内容 -->
      <template v-if="currentPaper">
        <!-- 6.9.47 桌面端：整卷平铺，只显示题干与作答区，整份试卷提交一次 -->
        <div v-if="!isNarrow" class="paper-sheet">
          <div class="sheet-toolbar">
            <div class="sheet-toolbar-left">
              <span class="sheet-date">{{ currentPaper.paper_date }}</span>
              <span v-if="currentPaper.subject_name" class="sheet-subject">{{ currentPaper.subject_name }}</span>
              <span class="sheet-count">共 {{ currentPaper.question_count }} 题</span>
            </div>
            <div class="sheet-toolbar-right">
              <el-tag :type="isUnlocked ? 'success' : 'warning'" effect="plain">
                {{ isUnlocked ? '答案已解锁' : '答案锁定中' }}
              </el-tag>
              <span v-if="!isUnlocked && currentPaper.answer_unlock_at" class="unlock-countdown">
                剩余 {{ remainingLabel }}
              </span>
              <el-button link type="primary" :loading="loadingAnswers" @click="tryLoadAnswers">刷新状态</el-button>
            </div>
          </div>
          <div v-if="answerLockedInfo && !isUnlocked" class="sheet-lock-hint">
            {{ answerLockedInfo.detail }}
          </div>

          <div class="exam-sheet">
            <section
              v-for="(item, idx) in currentPaper.items"
              :key="item.question_id"
              class="exam-question"
            >
              <div class="exam-q-main">
                <div class="exam-q-no">{{ idx + 1 }}.</div>
                <div class="exam-q-content">
                  <div class="exam-q-stem"><MathText :text="item.snapshot.content" /></div>

                  <!-- 填空/解答题：自评对错 -->
                  <div v-if="isSelfJudged(item)" class="options-block exam-options self-judge-block">
                    <el-radio-group
                      v-model="userSelfJudgments[item.question_id]"
                      :disabled="paperSubmitted"
                      class="self-judge-group exam-self-judge"
                    >
                      <el-radio-button :value="true">我答对了</el-radio-button>
                      <el-radio-button :value="false">我答错了</el-radio-button>
                    </el-radio-group>
                  </div>
                  <!-- 选择题 -->
                  <div
                    v-else-if="item.snapshot.options && item.snapshot.options.length"
                    class="options-block exam-options"
                  >
                    <template v-if="isMultipleChoice(item)">
                      <el-checkbox-group
                        v-model="userSelections[item.question_id]"
                        :disabled="paperSubmitted"
                      >
                        <div
                          v-for="opt in item.snapshot.options"
                          :key="opt.label"
                          class="option-row"
                        >
                          <el-checkbox :value="opt.label">{{ opt.label }}. <MathText :text="opt.content" inline /></el-checkbox>
                        </div>
                      </el-checkbox-group>
                    </template>
                    <template v-else>
                      <el-radio-group
                        v-model="userSelections[item.question_id]"
                        :disabled="paperSubmitted"
                      >
                        <div
                          v-for="opt in item.snapshot.options"
                          :key="opt.label"
                          class="option-row"
                        >
                          <el-radio :value="opt.label">{{ opt.label }}. <MathText :text="opt.content" inline /></el-radio>
                        </div>
                      </el-radio-group>
                    </template>
                  </div>
                  <!-- 其他文本题型兼容 -->
                  <div v-else class="options-block exam-options">
                    <el-input
                      v-model="userTexts[item.question_id]"
                      type="textarea"
                      :rows="3"
                      :disabled="paperSubmitted"
                      placeholder="请输入你的答案"
                    />
                  </div>
                </div>
                <div class="exam-q-actions">
                  <el-button
                    text
                    type="primary"
                    size="small"
                    :icon="DocumentCopy"
                    class="exam-copy-btn"
                    @click="handleCopy(item)"
                  >复制</el-button>
                  <el-tooltip
                    :content="isAuthenticated ? '题目有问题？点此反馈' : '请先登录后再反馈'"
                    placement="top"
                  >
                    <el-button
                      text
                      type="warning"
                      size="small"
                      :icon="Warning"
                      :disabled="!isAuthenticated"
                      class="exam-report-btn"
                      @click="openReport(item.question_id)"
                    >报错</el-button>
                  </el-tooltip>
                </div>
              </div>

              <!-- 解锁后的答案与解析：随题目内联显示 -->
              <div v-if="isUnlocked && answerForQuestion(item.question_id)" class="exam-answer-block">
                <div class="exam-answer-row">
                  <span class="exam-answer-label">答案</span>
                  <span class="exam-answer-value">
                    <MathText :text="formatAnswerText(answerForQuestion(item.question_id).answer)" inline />
                  </span>
                </div>
                <div class="exam-answer-row">
                  <span class="exam-answer-label">{{ isSelfJudged(item) ? '自评' : '作答' }}</span>
                  <span
                    class="exam-answer-value"
                    :class="answerForQuestion(item.question_id).is_correct ? 'is-correct' : 'is-wrong'"
                  >
                    {{ answerForQuestion(item.question_id).submitted
                      ? (answerForQuestion(item.question_id).is_correct ? '✔ 正确' : '✘ 错误')
                      : '未作答' }}
                  </span>
                </div>
                <div class="exam-answer-row">
                  <span class="exam-answer-label">解析</span>
                  <span class="exam-answer-value">
                    <MathText :text="cleanExplanation(answerForQuestion(item.question_id).explanation) || '（无）'" inline />
                  </span>
                </div>
              </div>
            </section>
          </div>

          <!-- 整卷一次提交 -->
          <div class="paper-submit-bar">
            <div class="paper-submit-info">
              <span class="paper-progress">已答 {{ answeredCount }} / {{ detailCount }} 题</span>
              <span v-if="paperSubmitted" class="paper-submitted-flag">试卷已提交</span>
              <span v-else class="paper-submit-tip">整份试卷只需提交一次，提交后仍可修改</span>
            </div>
            <div class="paper-submit-actions">
              <template v-if="paperSubmitted">
                <el-button size="large" @click="paperSubmitted = false">修改作答</el-button>
                <el-button type="success" size="large" disabled>已提交</el-button>
              </template>
              <el-button
                v-else
                type="primary"
                size="large"
                class="paper-submit-btn"
                :loading="submitting"
                @click="handleSubmit"
              >提交试卷</el-button>
            </div>
          </div>
        </div>

        <!-- 移动端：保持卡片列表 + 答题弹窗 -->
        <template v-else>
          <div class="mobile-paper-list">
            <div
              v-for="row in currentPaper.items"
              :key="row.question_id"
              class="mobile-paper-card"
              @click="openDetail(row)"
            >
              <div class="mobile-card-head">
                <span class="mobile-card-no">{{ row.order + 1 }}.</span>
              </div>
              <div class="mobile-card-content"><MathText :text="row.snapshot.content" /></div>
              <div class="mobile-card-action">
                <el-button size="small" :icon="DocumentCopy" @click.stop="handleCopy(row)">复制</el-button>
                <el-button type="primary" size="small" @click.stop="openDetail(row)">作答/详情</el-button>
              </div>
            </div>
          </div>
        </template>
      </template>

      <!-- 空态：有试卷容量但当前日期无试卷 -->
      <el-empty
        v-else-if="!loading"
        :description="emptyDescription"
      />
    </el-card>

    <!-- 历史试卷列表 -->
    <el-card class="history-card">
      <template #header>
        <span class="page-title">历史试卷</span>
      </template>
      <el-table :data="papers" border stripe style="width: 100%" @row-click="onHistoryClick">
        <el-table-column label="试卷日期" min-width="140">
          <template #default="{ row }">
            <el-link type="primary" @click="onHistoryClick(row)">{{ row.paper_date }}</el-link>
          </template>
        </el-table-column>
        <el-table-column label="题目数量" width="120" align="center">
          <template #default="{ row }">{{ row.question_count }} 题</template>
        </el-table-column>
        <el-table-column label="生成时间" min-width="180">
          <template #default="{ row }">{{ formatTime(row.generated_at) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 'ready' ? 'success' : 'info'" size="small">
              {{ row.status === 'ready' ? '已生成' : row.status }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="papers.length === 0 && !loading" description="暂无历史试卷" :image-size="60" />
    </el-card>

    <!-- 题目详情 / 答题弹窗 -->
    <el-dialog v-model="detailVisible" class="answer-dialog" title="答题与解析" width="min(680px, 94vw)">
      <template v-if="detailItem">
        <!-- 题号导航：弹窗内直接切题，无需关闭重开 -->
        <div class="question-nav">
          <div class="nav-summary">
            <span class="nav-position">第 {{ detailIndex + 1 }} / {{ detailCount }} 题</span>
            <span class="nav-progress">已答 {{ answeredCount }}/{{ detailCount }}</span>
            <span v-if="isSubmitted(detailItem.question_id)" class="nav-submitted">本题已提交</span>
            <span v-if="paperSubmitted" class="nav-submitted">
              试卷已提交
              <el-button link type="primary" size="small" @click="paperSubmitted = false">修改作答</el-button>
            </span>
          </div>
          <div class="nav-grid">
            <button
              v-for="(item, idx) in detailItems"
              :key="item.question_id"
              type="button"
              class="nav-num"
              :class="{
                'is-current': idx === detailIndex,
                'is-answered': hasAnswer(item.question_id),
                'is-submitted': isSubmitted(item.question_id),
              }"
              :title="`第 ${idx + 1} 题：${isSubmitted(item.question_id) ? '已提交' : hasAnswer(item.question_id) ? '已作答' : '未作答'}`"
              @click="goToQuestion(idx)"
            >{{ idx + 1 }}</button>
          </div>
          <div class="nav-legend">
            <span><i class="legend-dot dot-current"></i>当前</span>
            <span><i class="legend-dot dot-submitted"></i>已提交</span>
            <span><i class="legend-dot dot-answered"></i>已答</span>
            <span><i class="legend-dot dot-blank"></i>未答</span>
          </div>
        </div>

        <!-- 解锁状态条 -->
        <div class="unlock-bar">
          <el-tag :type="isUnlocked ? 'success' : 'warning'" size="small">
            {{ isUnlocked ? '答案已解锁' : '答案锁定中' }}
          </el-tag>
          <span class="unlock-countdown">
            {{ currentPaper?.answer_unlock_at ? `剩余 ${remainingLabel}` : '未设置解锁时间' }}
          </span>
          <el-button link type="primary" :loading="loadingAnswers" @click="tryLoadAnswers">刷新状态</el-button>
        </div>

        <!-- 手机端也只显示题干（不再展示难度/题型/知识点等元信息） -->
        <div class="dialog-stem-block">
          <div class="stem-with-report">
            <div class="dialog-stem"><MathText :text="detailItem.snapshot.content" /></div>
            <div class="dialog-stem-actions">
              <el-button
                text
                type="primary"
                size="small"
                :icon="DocumentCopy"
                class="copy-btn"
                @click="handleCopy(detailItem)"
              >复制</el-button>
              <el-tooltip
                :content="isAuthenticated ? '题目有问题？点此反馈' : '请先登录后再反馈'"
                placement="top"
              >
                <el-button
                  text
                  type="warning"
                  size="small"
                  :icon="Warning"
                  :disabled="!isAuthenticated"
                  class="report-btn"
                  @click="openReport(detailItem.question_id)"
                >报错</el-button>
              </el-tooltip>
            </div>
          </div>
        </div>

        <!-- 6.9.46 填空/解答题：无需填写答案，由作答人自评对错 -->
        <div v-if="isSelfJudged(detailItem)" class="options-block self-judge-block">
          <div class="section-label">作答（请选择自评结果，无需填写答案）</div>
          <el-radio-group
            v-model="userSelfJudgments[detailItem.question_id]"
            :disabled="paperSubmitted"
            class="self-judge-group"
          >
            <el-radio-button :value="true">我答对了</el-radio-button>
            <el-radio-button :value="false">我答错了</el-radio-button>
          </el-radio-group>
          <div class="self-judge-hint">
            请自行判断对错，提交后按你的选择记录对错并沉淀错题本。
          </div>
        </div>
        <!-- 答题区（选项来自脱敏快照，不含正确标记） -->
        <div v-else-if="detailItem.snapshot.options && detailItem.snapshot.options.length" class="options-block">
          <template v-if="isMultipleChoice(detailItem)">
            <div class="section-label">作答（可多选，再点一次可取消）</div>
            <el-checkbox-group v-model="userSelections[detailItem.question_id]" :disabled="paperSubmitted">
              <div
                v-for="opt in detailItem.snapshot.options"
                :key="opt.label"
                class="option-row"
              >
                <el-checkbox :value="opt.label">{{ opt.label }}. <MathText :text="opt.content" inline /></el-checkbox>
              </div>
            </el-checkbox-group>
          </template>
          <template v-else>
            <div class="section-label">作答（选择一项）</div>
            <el-radio-group v-model="userSelections[detailItem.question_id]" :disabled="paperSubmitted">
              <div
                v-for="opt in detailItem.snapshot.options"
                :key="opt.label"
                class="option-row"
              >
                <el-radio :value="opt.label">{{ opt.label }}. <MathText :text="opt.content" inline /></el-radio>
              </div>
            </el-radio-group>
          </template>
        </div>
        <div v-else class="options-block">
          <div class="section-label">作答（输入答案）</div>
          <el-input
            v-model="userTexts[detailItem.question_id]"
            type="textarea"
            :rows="3"
            :disabled="paperSubmitted"
            placeholder="请输入你的答案"
          />
        </div>

        <!-- 锁定期间无法恢复已保存作答的明确提示（不绕过答案锁） -->
        <div v-if="!isUnlocked" class="restore-notice">
          答案锁定期间无法查看或恢复已保存作答；解锁后点击「刷新状态」可回填你此前提交的答案。未提交的选择仅在本次页面会话中保留，重新打开试卷会清空。
        </div>

        <!-- 解锁后的答案与解析 -->
        <div v-if="isUnlocked && answerForQuestion(detailItem.question_id)" class="answer-block">
          <div class="section-label">标准答案与解析（已解锁）</div>
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="正确答案">
              <MathText :text="formatAnswerText(answerForQuestion(detailItem.question_id).answer)" inline />
            </el-descriptions-item>
            <el-descriptions-item :label="isSelfJudged(detailItem) ? '你的自评' : '你的作答'">
              {{ answerForQuestion(detailItem.question_id).submitted
                ? (answerForQuestion(detailItem.question_id).is_correct ? '✔ 正确' : '✘ 错误')
                : '未作答' }}
            </el-descriptions-item>
            <el-descriptions-item label="解析">
              <MathText :text="cleanExplanation(answerForQuestion(detailItem.question_id).explanation) || '（无）'" inline />
            </el-descriptions-item>
          </el-descriptions>
        </div>
        <div v-else-if="answerLockedInfo" class="lock-hint">
          {{ answerLockedInfo.detail || '答案尚未解锁' }}
          <span v-if="answerLockedInfo.remaining_seconds">
            （约 {{ Math.ceil(answerLockedInfo.remaining_seconds / 60) }} 分钟后）
          </span>
        </div>
      </template>
      <template #footer>
        <div class="dialog-footer">
          <!-- 6.9.47：整份试卷只需提交一次（提交已作答的全部题目） -->
          <el-button
            type="primary"
            class="submit-row footer-submit"
            :loading="submitting"
            :disabled="paperSubmitted"
            @click="handleSubmit"
          >{{ paperSubmitted ? '已提交' : '提交试卷' }}</el-button>
          <el-button @click="detailVisible = false">关闭</el-button>
          <div class="footer-nav">
            <el-button :disabled="detailIndex <= 0" @click="goToQuestion(detailIndex - 1)">← 上一题</el-button>
            <el-button :disabled="detailIndex >= detailCount - 1" @click="goToQuestion(detailIndex + 1)">下一题 →</el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 6.9.18 题目报错弹窗 -->
    <ReportDialog v-model="reportVisible" :question-id="reportQuestionId" />
    <!-- 6.9.56 提交后的试卷反馈报告（完成情况 / 对错 / 需要补习的知识点） -->
    <PaperReportDialog v-model="paperReportVisible" :paper-id="reportPaperId" />
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Warning, DocumentCopy } from '@element-plus/icons-vue'
import MathText from '../components/MathText.vue'
import ViewSkeleton from '../components/ViewSkeleton.vue'
import { cleanExplanation } from '../utils/textClean.js'
import ReportDialog from '../components/ReportDialog.vue'
import PaperReportDialog from '../components/PaperReportDialog.vue'
import { formatQuestionText, copyTextToClipboard } from '../utils/questionCopy.js'
import { isRetestRoute } from '../utils/wrongBook'
import { MOBILE_MEDIA_QUERY } from '../utils/breakpoint.js'
import {
  getPaperStatus,
  getTodayPaper,
  getPapers,
  getPaper,
  generatePaper,
  getPaperAnswers,
  submitPaperAnswers,
} from '../api/paper'
import { extractApiErrorMessage, isAuthError } from '../utils/apiError'
import { useAuth } from '../stores/auth'

const { isAdmin, isAuthenticated } = useAuth()

// 6.9.26 重练卷：?paper=<id>&from=retest 时按 ID 加载现有卷，
// 复用同一套答题/提交/解锁组件，只额外显示来源标记。
const route = useRoute()
const retestMode = computed(() => isRetestRoute(route.query))
const retestPaperId = computed(() => route.query.paper)

// 6.9.18 报错弹窗状态
const reportVisible = ref(false)
const reportQuestionId = ref(null)
function openReport(qid) {
  if (!isAuthenticated.value) {
    ElMessage.warning('请先登录后再反馈')
    return
  }
  reportQuestionId.value = qid
  reportVisible.value = true
}

// 6.9.56 提交反馈报告弹窗（与题目报错弹窗 reportVisible 区分）
const paperReportVisible = ref(false)
const reportPaperId = ref(null)
function openReportDialog() {
  if (!currentPaper.value?.id) return
  reportPaperId.value = currentPaper.value.id
  paperReportVisible.value = true
}

// 6.9.56 题目一键复制：题干 + 选项按原样复制为纯文本
async function handleCopy(item) {
  const text = formatQuestionText(item)
  if (!text) {
    ElMessage.warning('没有可复制的题目内容')
    return
  }
  const copied = await copyTextToClipboard(text)
  if (copied) ElMessage.success('已复制题目')
  else ElMessage.error('复制失败，请手动选择文本复制')
}

const loading = ref(false)
const generating = ref(false)
const errorMessage = ref('')
const loginHint = ref(false)

const papers = ref([])
const statusInfo = ref(null)
const selectedDate = ref(formatDate(new Date()))
// 6.9.12：当天已出卷的学科；'legacy' 代表历史综合卷（subject=NULL）
const subjectTabs = ref([])
const activeSubject = ref('')
const currentPaper = ref(null)
const detailVisible = ref(false)
const detailItem = ref(null)
const detailIndex = ref(0)      // 弹窗内当前题号索引（0 起）
const submittedIds = ref([])    // 本次会话已成功提交的 question_id，锁定态下也能标记
// 6.9.2-E 答题与解锁状态
const answerData = ref(null)          // 解锁后的答案接口响应
const answerLockedInfo = ref(null)    // 未解锁信息（含 remaining_seconds）
const userSelections = ref({})        // { question_id: 'A' } 单选/判断；{ question_id: ['A','C'] } 多选
const userTexts = ref({})             // { question_id: '文本' } 仅保留给未知文本题型兼容
const userSelfJudgments = ref({})     // 6.9.46：{ question_id: true/false } 填空/解答题自评对错
const submitting = ref(false)
const paperSubmitted = ref(false)      // 6.9.47：整份试卷已提交（每卷只需提交一次，可点「修改作答」后再提交）
const loadingAnswers = ref(false)
const nowTs = ref(Date.now())         // 用于倒计时刷新

// 6.9.29 P0-B 修复：窄屏把提交按钮交给弹窗 footer（滚动体之外），桌面仍留在内容流中。
// 6.9.63 P2：断点常量统一来自 utils/breakpoint.js（移动端 <= 768px）
const NARROW_QUERY = MOBILE_MEDIA_QUERY
const isNarrow = ref(typeof window !== 'undefined' && window.matchMedia(NARROW_QUERY).matches)
let narrowMedia = null
function onNarrowChange(event) { isNarrow.value = event.matches }

const isToday = computed(() => selectedDate.value === formatDate(new Date()))
const insufficientSubjects = computed(() =>
  (statusInfo.value?.subjects || []).filter(s => !s.paper_id && !s.can_generate)
)
const emptyDescription = computed(() => {
  if (!isToday.value) return `${selectedDate.value} 没有试卷`
  if (subjectTabs.value.length) return '当前日期没有可显示的试卷'
  if (insufficientSubjects.value.length) return '该学科题目不足，今日未出卷'
  return '今日暂未出卷'
})
const detailItems = computed(() => currentPaper.value?.items || [])
const detailCount = computed(() => detailItems.value.length)
const answeredCount = computed(() => detailItems.value.filter(i => hasAnswer(i.question_id)).length)

function formatDate(d) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function formatTime(value) {
  if (!value) return '-'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleString('zh-CN', { hour12: false })
}

function difficultyLabel(d) {
  return { 1: '简单', 2: '中等', 3: '困难' }[d] || `难度${d}`
}

// 是否为多选题：多选题使用多选交互与数组答案，其余题型保持原行为
function isMultipleChoice(item) {
  return item?.snapshot?.question_type === 'multiple'
}

// 6.9.46：填空题 / 解答题不填答案文本，由作答人自评对错
function isSelfJudged(item) {
  const type = item?.snapshot?.question_type
  return type === 'fill' || type === 'short_answer'
}

// 答案统一转成可显示的文本：选择型给出正确选项，填空/简答保留原文（含 LaTeX）
function formatAnswerText(answer) {
  if (answer === null || answer === undefined) return '（无）'
  if (Array.isArray(answer)) return answer.join('、')
  if (typeof answer !== 'object') return String(answer)
  const labels = Object.keys(answer).filter((k) => answer[k] === true)
  if (labels.length) return `正确选项：${labels.join('、')}`
  if (answer.text) return String(answer.text)
  return JSON.stringify(answer)
}

// 题号导航状态：只读取现有作答数据，不改变任何提交/判分逻辑
function questionType(qid) {
  return detailItems.value.find(i => i.question_id === qid)?.snapshot?.question_type
}

function hasAnswer(qid) {
  const type = questionType(qid)
  if (!type) return false
  if (type === 'multiple') {
    const sel = userSelections.value[qid]
    return Array.isArray(sel) && sel.length > 0
  }
  if (type === 'single' || type === 'judgment') return !!userSelections.value[qid]
  if (type === 'fill' || type === 'short_answer') {
    return typeof userSelfJudgments.value[qid] === 'boolean'
  }
  const txt = userTexts.value[qid]
  return typeof txt === 'string' && txt.trim().length > 0
}

function isSubmitted(qid) {
  if (submittedIds.value.includes(qid)) return true
  const ans = answerForQuestion(qid)
  return !!ans && ans.submitted === true
}

// 6.9.47：试卷加载后为全部题目初始化答题状态（桌面端整卷平铺作答，不再逐题弹窗）
function initPaperAnswerState() {
  for (const row of (currentPaper.value?.items || [])) initAnswerState(row)
}

/** 试卷就绪：初始化全部作答状态，并拉取一次答案状态（已解锁则回填此前提交的作答） */
function onPaperLoaded() {
  initPaperAnswerState()
  if (currentPaper.value?.id) tryLoadAnswers()
}

function initAnswerState(row) {
  const qid = row.question_id
  if (isMultipleChoice(row)) {
    if (!Array.isArray(userSelections.value[qid])) userSelections.value[qid] = []
  } else if (typeof userSelections.value[qid] !== 'string') {
    userSelections.value[qid] = ''
  }
  if (!isSelfJudged(row) && typeof userTexts.value[qid] !== 'string') {
    userTexts.value[qid] = ''
  }
}

// 弹窗内切题：只换当前题，不清除任何已选/已输入答案
function goToQuestion(index) {
  if (index < 0 || index >= detailCount.value) return
  detailIndex.value = index
  detailItem.value = detailItems.value[index]
  initAnswerState(detailItem.value)
}

function formatTs(value) {
  if (!value) return '—'
  return formatTime(value)
}

// 解锁倒计时（服务端时间为准：用响应里的 server_now 与本地时间估算偏移，不信任客户端时钟）
const serverOffsetMs = ref(0)
const remainingLabel = computed(() => {
  if (!currentPaper.value?.answer_unlock_at) return '—'
  const unlock = new Date(currentPaper.value.answer_unlock_at).getTime()
  const remain = Math.max(0, unlock - (nowTs.value + serverOffsetMs.value))
  if (remain === 0) return '已解锁'
  const s = Math.floor(remain / 1000)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  return h > 0 ? `${h}小时${m}分${sec}秒` : `${m}分${sec}秒`
})
const isUnlocked = computed(() => {
  if (!currentPaper.value?.answer_unlock_at) return false
  const unlock = new Date(currentPaper.value.answer_unlock_at).getTime()
  return nowTs.value + serverOffsetMs.value >= unlock
})

async function loadRetestPaper() {
  loading.value = true
  errorMessage.value = ''
  try {
    currentPaper.value = await getPaper(retestPaperId.value)
    resetAnswerState()
    onPaperLoaded()
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载重练卷失败')
  } finally {
    loading.value = false
  }
}

let tickTimer = null
onMounted(() => {
  if (retestMode.value) loadRetestPaper()
  else loadAll()
  tickTimer = setInterval(() => { nowTs.value = Date.now() }, 1000)
  window.addEventListener('keydown', onGlobalKeydown)
  narrowMedia = window.matchMedia(NARROW_QUERY)
  isNarrow.value = narrowMedia.matches
  narrowMedia.addEventListener('change', onNarrowChange)
})

// 键盘切题：←/→ 切题，Esc 只关闭弹窗（绝不触发提交）
function onGlobalKeydown(event) {
  if (!detailVisible.value) return
  if (event.key === 'Escape') {
    detailVisible.value = false
    return
  }
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  const target = event.target
  const tag = target?.tagName?.toLowerCase()
  // 输入框内保留光标移动语义，不劫持方向键
  if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return
  event.preventDefault()
  if (event.key === 'ArrowLeft') goToQuestion(detailIndex.value - 1)
  else goToQuestion(detailIndex.value + 1)
}

function openDetail(row) {
  const idx = detailItems.value.findIndex(i => i.question_id === row.question_id)
  detailIndex.value = idx >= 0 ? idx : (row.order || 0)
  detailItem.value = row
  answerData.value = null
  answerLockedInfo.value = null
  // 只初始化当前题的作答状态，不整体清空，避免切换题目时丢失其他题未提交答案。
  // 多选题用数组；单选/判断用字符串；填空用文本。
  initAnswerState(row)
  detailVisible.value = true
  tryLoadAnswers()
}

/**
 * 从答案接口响应回填「当前用户已保存作答」。
 * 仅在答案已解锁（接口返回 items 且含 user_answer）时调用；
 * 锁定态 409 不返回 user_answer，因此锁定期间不恢复，也不通过其他接口绕过。
 */
function restoreSavedAnswers(res) {
  if (!res || !Array.isArray(res.items)) return
  if (res.items.some(it => it.submitted === true)) paperSubmitted.value = true
  const itemMap = {}
  for (const item of (currentPaper.value?.items || [])) itemMap[item.question_id] = item
  for (const it of res.items) {
    const saved = it.user_answer
    if (!saved || typeof saved !== 'object') continue
    const qitem = itemMap[it.question_id]
    if (!qitem) continue
    const qid = it.question_id
    if (isMultipleChoice(qitem)) {
      userSelections.value[qid] = Object.keys(saved).filter(k => saved[k] === true)
    } else if (qitem.snapshot?.question_type === 'single' || qitem.snapshot?.question_type === 'judgment') {
      userSelections.value[qid] = Object.keys(saved).find(k => saved[k] === true) || ''
    } else if (isSelfJudged(qitem)) {
      // 6.9.46 自评记录回填；历史文本作答记录按服务端判分结果回填自评状态
      if (typeof saved.self_correct === 'boolean') userSelfJudgments.value[qid] = saved.self_correct
      else if (typeof it.is_correct === 'boolean') userSelfJudgments.value[qid] = it.is_correct
    } else {
      if (typeof saved.text === 'string') userTexts.value[qid] = saved.text
    }
  }
}

function answerForQuestion(qid) {
  if (!answerData.value?.items) return null
  return answerData.value.items.find(i => i.question_id === qid) || null
}

async function tryLoadAnswers() {
  if (!currentPaper.value?.id) return
  loadingAnswers.value = true
  try {
    const res = await getPaperAnswers(currentPaper.value.id)
    answerData.value = res
    answerLockedInfo.value = null
    // 答案已解锁：回填当前用户此前保存的作答（多选数组 / 单选字符串 / 填空文本）
    restoreSavedAnswers(res)
    // 校准服务端时间偏移
    if (res.server_now) {
      serverOffsetMs.value = new Date(res.server_now).getTime() - Date.now()
    }
  } catch (error) {
    answerData.value = null
    if (error.response?.status === 409 && error.response.data?.code === 'ANSWER_LOCKED') {
      answerLockedInfo.value = error.response.data
      if (error.response.data.server_now) {
        serverOffsetMs.value = new Date(error.response.data.server_now).getTime() - Date.now()
      }
    } else if (isAuthError(error)) {
      // 答案为受保护接口：提示登录管理后台
      answerLockedInfo.value = { detail: '查看答案需先登录管理后台' }
    } else {
      answerLockedInfo.value = { detail: extractApiErrorMessage(error, '答案暂不可用') }
    }
  } finally {
    loadingAnswers.value = false
  }
}

function collectAnswers() {
  const items = currentPaper.value?.items || []
  const out = []
  for (const item of items) {
    const qid = item.question_id
    const qtype = item.snapshot.question_type
    if (qtype === 'single' || qtype === 'judgment') {
      // 单选/判断：保持原有单选项格式
      const sel = userSelections.value[qid]
      if (sel) out.push({ question_id: qid, answer: { [sel]: true } })
    } else if (qtype === 'multiple') {
      // 多选：发送完整选项集合 {"A":true,"C":true}；数组为空则不提交该题
      const sel = userSelections.value[qid]
      if (Array.isArray(sel) && sel.length) {
        const answer = {}
        for (const key of sel) answer[key] = true
        out.push({ question_id: qid, answer })
      }
    } else if (isSelfJudged(item)) {
      // 6.9.46：填空/解答题提交自评对错（无需填写答案文本）
      const selfCorrect = userSelfJudgments.value[qid]
      if (typeof selfCorrect === 'boolean') {
        out.push({ question_id: qid, answer: { self_correct: selfCorrect } })
      }
    } else {
      // 其他文本题型兼容：保持原有文本格式
      const txt = userTexts.value[qid]
      if (txt && String(txt).trim()) out.push({ question_id: qid, answer: { text: txt } })
    }
  }
  return out
}

/**
 * 提交前校验多选题答案格式：必须为非空的 label 字符串数组。
 * 返回 { ok, message }，不合法时阻止提交，避免空选项或错误结构入库。
 */
function validateSelections() {
  const items = currentPaper.value?.items || []
  for (const item of items) {
    if (item.snapshot.question_type !== 'multiple') continue
    const sel = userSelections.value[item.question_id]
    if (sel === undefined || sel === null || sel === '') continue // 未作答，允许
    if (!Array.isArray(sel)) {
      return { ok: false, message: `第 ${item.order + 1} 题（多选）答案格式错误，请重新选择` }
    }
    if (sel.length && sel.some(k => typeof k !== 'string' || !k)) {
      return { ok: false, message: `第 ${item.order + 1} 题（多选）含空选项，请重新选择` }
    }
  }
  return { ok: true }
}

async function handleSubmit() {
  if (!currentPaper.value?.id || submitting.value) return
  const valid = validateSelections()
  if (!valid.ok) {
    ElMessage.warning(valid.message)
    return
  }
  const payload = collectAnswers()
  if (!payload.length) {
    ElMessage.warning('请至少作答一道题')
    return
  }
  const unanswered = detailCount.value - payload.length
  if (unanswered > 0) {
    try {
      await ElMessageBox.confirm(
        `还有 ${unanswered} 道题未作答。每份试卷只需提交一次，提交后仍可修改作答，确认提交整份试卷吗？`,
        '提交试卷',
        { confirmButtonText: '确认提交', cancelButtonText: '继续作答', type: 'warning' }
      )
    } catch {
      return
    }
  }
  submitting.value = true
  errorMessage.value = ''
  try {
    const res = await submitPaperAnswers(currentPaper.value.id, payload)
    // 仅在提交成功后标记，供题号导航显示「已提交」；不影响后端判分与解锁逻辑
    for (const entry of payload) {
      if (!submittedIds.value.includes(entry.question_id)) submittedIds.value.push(entry.question_id)
    }
    if (!res.saved) {
      const detail = res.rejected?.[0]?.detail || '没有可保存的作答'
      errorMessage.value = `提交失败：${detail}`
      ElMessage.error(errorMessage.value)
      return
    }
    paperSubmitted.value = true
    const rejectedCount = res.rejected?.length || 0
    ElMessage.success(
      `已提交试卷：保存 ${res.saved} 道作答${rejectedCount ? `，${rejectedCount} 道未通过校验` : ''}，对错将在解锁后显示`
    )
    if (isUnlocked.value) tryLoadAnswers()
    // 6.9.56 提交成功后自动弹出本次试卷的反馈报告
    openReportDialog()
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '提交试卷失败')
    ElMessage.error(errorMessage.value)
  } finally {
    submitting.value = false
  }
}

/** 切换学科/日期时清空答题态：不同试卷的作答与解锁状态互不串用。 */
function resetAnswerState() {
  detailVisible.value = false
  detailItem.value = null
  detailIndex.value = 0
  answerData.value = null
  answerLockedInfo.value = null
  userSelections.value = {}
  userTexts.value = {}
  userSelfJudgments.value = {}
  submittedIds.value = []
  paperSubmitted.value = false
  serverOffsetMs.value = 0
}

/** 用状态接口构建当天学科 tab；历史综合卷放在最后。 */
function buildSubjectTabs(status) {
  if (!isToday.value) {
    subjectTabs.value = []
    activeSubject.value = ''
    return
  }
  const tabs = []
  for (const item of (status?.subjects || [])) {
    if (item.paper_id) {
      tabs.push({
        id: String(item.subject_id),
        name: item.subject_name,
        paperId: item.paper_id,
      })
    }
  }
  const legacy = papers.value.find(
    p => p.paper_date === selectedDate.value && p.subject_id === null
  )
  if (legacy) {
    tabs.push({ id: 'legacy', name: '综合卷（历史）', paperId: legacy.id })
  }
  subjectTabs.value = tabs
  if (!tabs.some(t => t.id === activeSubject.value)) {
    activeSubject.value = tabs.length ? tabs[0].id : ''
  }
}

async function onSubjectChange() {
  await loadPaperForDate(selectedDate.value, statusInfo.value)
}

async function loadAll() {
  loading.value = true
  errorMessage.value = ''
  loginHint.value = false
  try {
    // 并行加载历史列表 + 当前日期状态（6.9.62：brief 轻量状态，不做逐学科整卷预演）
    const [paperList, status] = await Promise.all([
      getPapers(),
      getPaperStatus(selectedDate.value, { brief: true }),
    ])
    papers.value = Array.isArray(paperList) ? paperList : []
    statusInfo.value = status
    buildSubjectTabs(status)
    await loadPaperForDate(selectedDate.value, status)
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载试卷失败')
  } finally {
    loading.value = false
  }
}

async function loadPaperForDate(dateStr, status) {
  currentPaper.value = null
  resetAnswerState()

  // 当天已出卷：按学科 tab 用 ?subject=<id> 取单卷，历史综合卷走旧接口
  if (isToday.value && subjectTabs.value.length) {
    const tab = subjectTabs.value.find(t => t.id === activeSubject.value)
      || subjectTabs.value[0]
    try {
      currentPaper.value = tab.id === 'legacy'
        ? await getTodayPaper()
        : await getTodayPaper(tab.id)
      onPaperLoaded()
    } catch (error) {
      errorMessage.value = extractApiErrorMessage(error, '加载试卷详情失败')
    }
    return
  }

  // 非当天（历史查询）：沿用原有按 paper_id 取详情逻辑
  let paperId = status?.paper_id
  if (!paperId) {
    const matched = papers.value.find(p => p.paper_date === dateStr)
    paperId = matched?.id
  }
  if (!paperId) return
  try {
    currentPaper.value = await getPaper(paperId)
    onPaperLoaded()
  } catch (error) {
    errorMessage.value = extractApiErrorMessage(error, '加载试卷详情失败')
  }
}

async function onDateChange() {
  await loadAll()
}

function onHistoryClick(row) {
  selectedDate.value = row.paper_date
  loadAll()
}

async function handleGenerate() {
  generating.value = true
  errorMessage.value = ''
  loginHint.value = false
  try {
    const result = await generatePaper()
    if (result.created) {
      ElMessage.success('今日试卷生成成功')
    } else {
      ElMessage.info('今日试卷已存在，未重复生成')
    }
    selectedDate.value = formatDate(new Date())
    await loadAll()
  } catch (error) {
    if (isAuthError(error)) {
      loginHint.value = true
      errorMessage.value = extractApiErrorMessage(error, '生成试卷失败')
    } else if (error.response?.status === 409) {
      const data = error.response.data
      const report = data.report?.by_difficulty || {}
      const parts = Object.entries(report)
        .filter(([, v]) => v.available < { 1: 6, 2: 10, 3: 4 }[v.difficulty || 1])
        .map(([k, v]) => `${difficultyLabel(Number(k))}可用 ${v.available} 道`)
      errorMessage.value = data.detail || '题库不足，无法生成试卷'
      if (parts.length) errorMessage.value += `（${parts.join('，')}）`
    } else {
      errorMessage.value = extractApiErrorMessage(error, '生成试卷失败')
    }
  } finally {
    generating.value = false
  }
}

onUnmounted(() => {
  if (tickTimer) clearInterval(tickTimer)
  window.removeEventListener('keydown', onGlobalKeydown)
  if (narrowMedia) narrowMedia.removeEventListener('change', onNarrowChange)
})
</script>

<style scoped>
/* 6.9.18 题干旁报错按钮 */
.stem-with-report {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.stem-with-report .report-btn {
  flex-shrink: 0;
  margin: -4px -6px -4px 0;
}
.stem-with-report .dialog-stem-actions {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
}
.stem-with-report .dialog-stem-actions .copy-btn {
  margin: -4px -6px 0 0;
}

/* 手机端答题弹窗：题目只显示题干 */
.dialog-stem-block {
  margin-bottom: 14px;
}

.dialog-stem {
  flex: 1;
  min-width: 0;
  font-size: 16px;
  line-height: 1.8;
  color: #1f2329;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.page-title {
  font-size: 20px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
}
.retest-tag {
  margin-left: 10px;
}

.page-container {
  width: 100%;
}

.header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.hint-alert {
  margin-bottom: 16px;
}

.subject-tabs {
  margin-bottom: 16px;
}

.insufficient-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 13px;
  line-height: 1.7;
}

.history-card {
  margin-top: 20px;
}

.insufficient-detail {
  font-size: 13px;
  line-height: 1.8;
}

.difficulty-stats {
  display: flex;
  flex-direction: column;
  margin-top: 6px;
  color: #606266;
}

.options-block {
  margin-top: 20px;
}

.section-label {
  font-weight: 600;
  margin-bottom: 8px;
  color: #303133;
}

.option-row {
  padding: 6px 0;
  min-height: 32px;
  border-bottom: 1px solid #ebeef5;
  /* 6.9.22：含 ∫/π∫ 的选项行盒较高，1.6 会让上下两行视觉重叠 */
  line-height: 1.9;
  overflow: visible;
}

/* 6.9.29 P0-B：在 6.9.22 的公式不裁切规则之上叠加触控尺寸（后写覆盖） */
.option-row {
  display: flex;
  align-items: center;
  min-height: 44px;
  padding: 0;
  margin-bottom: 12px;
  font-size: 14px;
  line-height: 1.7;
}

.option-row:last-child {
  margin-bottom: 0;
}

/* Element Plus 的 radio/checkbox group 默认 inline-flex 横排会让选项行重叠，
   这里改为纵向占满宽度，配合 .option-row 的 margin-bottom 得到 12px 行距 */
.options-block :deep(.el-radio-group),
.options-block :deep(.el-checkbox-group) {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  width: 100%;
}

/* 6.9.46 填空/解答题自评：按钮组保持横排，给出说明文字 */
.options-block.self-judge-block :deep(.el-radio-group) {
  display: inline-flex;
  flex-direction: row;
  align-items: center;
  width: auto;
}

.self-judge-hint {
  margin-top: 10px;
  font-size: 13px;
  line-height: 1.6;
  color: #909399;
}

/* el-radio / el-checkbox 本身就是 label：撑满整行，点空白处也能选中 */
.option-row :deep(.el-radio),
.option-row :deep(.el-checkbox) {
  flex: 1;
  width: 100%;
  min-height: 44px;
  height: auto;
  margin: 0;
  padding: 8px 10px;
  align-items: center;
  box-sizing: border-box;
}

.option-row :deep(.el-radio__label),
.option-row :deep(.el-checkbox__label) {
  flex: 1;
  line-height: 1.7;
  overflow: visible;
  white-space: normal;
  overflow-wrap: anywhere;
  vertical-align: middle;
}

.unlock-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
  padding: 8px 12px;
  background: #f5f7fa;
  border-radius: 4px;
}

.unlock-countdown {
  font-size: 13px;
  color: #606266;
}

.submit-row {
  margin-top: 16px;
}

.answer-block {
  margin-top: 20px;
  padding-top: 12px;
  border-top: 1px solid #ebeef5;
}

.lock-hint {
  margin-top: 16px;
  font-size: 13px;
  color: #909399;
}

.restore-notice {
  margin-top: 14px;
  padding: 8px 12px;
  font-size: 12px;
  line-height: 1.6;
  color: #909399;
  background: #f5f7fa;
  border-radius: 4px;
}

/* 题号导航 */
.question-nav {
  margin-bottom: 14px;
  padding: 10px 12px;
  background: #f5f7fa;
  border-radius: 4px;
}

.nav-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  font-size: 13px;
  color: #606266;
}

.nav-position {
  font-weight: 600;
  color: #303133;
}

.nav-submitted {
  font-weight: 600;
  color: #67c23a;
}

.nav-grid {
  display: grid;
  grid-template-columns: repeat(10, minmax(0, 1fr));
  gap: 6px;
}

.nav-num {
  position: relative;
  min-width: 0;
  height: 30px;
  padding: 0;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
  background: #fff;
  color: #606266;
  font-size: 13px;
  cursor: pointer;
}

.nav-num:hover {
  border-color: #409eff;
  color: #409eff;
}

.nav-num.is-answered {
  border-color: #e6a23c;
  color: #e6a23c;
}

.nav-num.is-submitted {
  border-color: #67c23a;
  color: #67c23a;
}

.nav-num.is-current {
  background: #409eff;
  border-color: #409eff;
  color: #fff;
}

.nav-num.is-submitted::after {
  content: '✓';
  position: absolute;
  top: -7px;
  right: -4px;
  font-size: 10px;
  line-height: 1;
  color: #67c23a;
  background: #fff;
  border-radius: 50%;
}

.nav-num.is-current.is-submitted::after {
  color: #409eff;
}

.nav-legend {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 8px;
  font-size: 12px;
  color: #909399;
}

.legend-dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  margin-right: 3px;
  border-radius: 2px;
  vertical-align: middle;
}

.dot-current { background: #409eff; }
.dot-submitted { background: #67c23a; }
.dot-answered { background: #e6a23c; }
.dot-blank { background: #dcdfe6; }

.dialog-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.footer-nav {
  display: flex;
  gap: 8px;
}

.el-table :deep(.el-table__row) {
  cursor: pointer;
}

/* ===== 6.9.47 桌面端：整卷平铺视图（显示更大、只留题干、整卷一次提交） ===== */
.paper-sheet {
  max-width: 1120px;
  margin: 0 auto;
}

.sheet-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 2px 2px 16px;
  border-bottom: 1px solid #ebeef5;
}

.sheet-toolbar-left {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}

.sheet-date {
  font-size: 20px;
  font-weight: 600;
  color: #303133;
}

.sheet-subject {
  font-size: 18px;
  font-weight: 600;
  color: #409eff;
}

.sheet-count {
  font-size: 15px;
  color: #909399;
}

.sheet-toolbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.sheet-toolbar-right .unlock-countdown {
  font-size: 15px;
}

.sheet-lock-hint {
  margin: 10px 2px 0;
  font-size: 13px;
  color: #909399;
}

.exam-sheet {
  padding: 4px 0 8px;
}

.exam-question {
  padding: 26px 0;
  border-bottom: 1px solid #f0f2f5;
}

.exam-question:last-child {
  border-bottom: none;
}

.exam-q-main {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.exam-q-no {
  flex: 0 0 36px;
  font-size: 18px;
  font-weight: 700;
  line-height: 1.9;
  color: #303133;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.exam-q-content {
  flex: 1;
  min-width: 0;
}

.exam-q-stem {
  font-size: 18px;
  line-height: 1.9;
  color: #1f2329;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.exam-q-main .exam-report-btn {
  flex: 0 0 auto;
  margin-top: 6px;
  padding: 2px 6px;
  color: #c0c4cc;
  font-size: 13px;
}

.exam-q-main .exam-report-btn:hover {
  color: #e6a23c;
}

/* 6.9.56 题侧操作列：复制 + 报错，纵向排列不挤题干 */
.exam-q-actions {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}

.exam-q-actions .exam-report-btn,
.exam-q-actions .exam-copy-btn {
  margin-top: 0;
  padding: 2px 6px;
  font-size: 13px;
  color: #a8abb2;
}

.exam-q-actions .exam-copy-btn:hover {
  color: #409eff;
}

.exam-q-actions .exam-report-btn:hover {
  color: #e6a23c;
}

/* 选项区放大：字号/行高/点击区域都比原表格大 */
.exam-options {
  margin-top: 12px;
}

.exam-options .option-row {
  min-height: 46px;
  padding: 4px 10px;
  margin-bottom: 8px;
  font-size: 17px;
  line-height: 1.9;
  border-bottom: none;
  border-radius: 6px;
}

.exam-options .option-row:hover {
  background: #f5f7fa;
}

.exam-options .option-row :deep(.el-radio),
.exam-options .option-row :deep(.el-checkbox) {
  min-height: 42px;
  padding: 4px 6px;
}

.exam-self-judge :deep(.el-radio-button__inner) {
  height: auto;
  padding: 10px 24px;
  font-size: 16px;
}

/* 解锁后答案与解析：随题目内联展示 */
.exam-answer-block {
  margin: 14px 0 0 46px;
  padding: 14px 18px;
  background: #f7f9fc;
  border-left: 3px solid #67c23a;
  border-radius: 6px;
}

.exam-answer-row {
  display: flex;
  gap: 12px;
  padding: 3px 0;
  font-size: 16px;
  line-height: 1.9;
}

.exam-answer-label {
  flex: 0 0 48px;
  font-weight: 600;
  color: #909399;
}

.exam-answer-value {
  flex: 1;
  min-width: 0;
  color: #303133;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.exam-answer-value.is-correct {
  color: #67c23a;
  font-weight: 600;
}

.exam-answer-value.is-wrong {
  color: #f56c6c;
  font-weight: 600;
}

/* 整卷提交栏 */
.paper-submit-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-top: 8px;
  padding: 20px 4px 6px;
  border-top: 1px solid #ebeef5;
}

.paper-submit-info {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.paper-progress {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}

.paper-submit-tip {
  font-size: 13px;
  color: #909399;
}

.paper-submitted-flag {
  font-size: 14px;
  font-weight: 600;
  color: #67c23a;
}

.paper-submit-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.paper-submit-btn {
  min-width: 148px;
  font-size: 16px;
}

@media (min-width: 769px) {
  .paper-card :deep(.el-card__body) {
    padding: 24px 32px 28px;
  }
}

/* 移动端卡片列表：默认隐藏，仅窄屏显示 */
.mobile-paper-list {
  display: none;
}

.mobile-paper-card {
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px 14px;
  margin-bottom: 12px;
  cursor: pointer;
  background: #fff;
  overflow: hidden; /* P1-B：行内长公式溢出时由外层卡片兜底，避免撑破页面 */
}

.mobile-paper-card:active {
  background: #f5f7fa;
}

.mobile-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.mobile-card-no {
  font-size: 16px;
  font-weight: 700;
  line-height: 1.6;
  color: #303133;
  font-variant-numeric: tabular-nums;
}

.mobile-card-content {
  font-size: 15px;
  line-height: 1.8;
  color: #1f2329;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.mobile-card-action {
  margin-top: 10px;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}

@media (max-width: 768px) {
  /* P0-B：重练标记缩到 12px 并允许换行，不挤标题 */
  .header-row {
    gap: 8px;
  }

  .retest-tag {
    margin-left: 0;
    font-size: 12px;
  }

  .retest-tag :deep(.el-tag__content) {
    font-size: 12px;
  }

  /* 窄屏只显示卡片列表（桌面端整卷平铺视图由 isNarrow 切换） */
  .mobile-paper-list {
    display: block;
  }

  /* 窄屏导航改为 5 列，按钮加大便于点按；底部分页按钮不挤出视口 */
  .nav-grid {
    grid-template-columns: repeat(5, minmax(0, 1fr));
  }

  .nav-num {
    height: 36px;
  }

  .dialog-footer {
    justify-content: flex-start;
  }

  /* 窄屏提交按钮占满一行，紧随其上是关闭，末行是上一题/下一题 */
  .dialog-footer :deep(.footer-submit) {
    flex: 1 1 100%;
    margin-left: 0 !important;
  }

  .footer-nav {
    flex: 1 1 100%;
    justify-content: space-between;
  }

  .footer-nav .el-button {
    flex: 1;
    margin-left: 0 !important;
  }
}
</style>

<!-- 弹窗被 teleport 到 body，scoped 对根元素不生效，用非 scoped 样式处理响应式宽度 -->
<style>
/* 6.9.32 B：所有宽度都用「header/footer 固定 + body 内部滚动」，
   否则桌面长内容会把 footer 的上一题/下一题顶出视口（P0-B 只覆盖了窄屏）。 */
.answer-dialog.el-dialog {
  display: flex;
  flex-direction: column;
  /* 覆盖 Element Plus 默认 margin:15vh auto 50px，否则 92vh 高度仍会被顶出视口 */
  margin: 4vh auto 0 !important;
  max-height: 92vh;
  overflow: hidden;
}

.answer-dialog .el-dialog__header,
.answer-dialog .el-dialog__footer {
  flex: 0 0 auto;
}

.answer-dialog .el-dialog__body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
}

@media (max-width: 768px) {
  /* 6.9.63 P2：窄屏答题弹窗全屏（铺满视口，header/footer 固定、body 内部滚动） */
  .answer-dialog.el-dialog {
    width: 100vw !important;
    max-width: 100vw !important;
    height: 100vh !important;
    height: 100dvh !important;
    max-height: 100dvh !important;
    margin: 0 !important;
    border-radius: 0 !important;
  }

  .answer-dialog .el-dialog__body {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    /* 6.9.29 修复：提交按钮已移入 footer（滚动体之外），不再需要底部留白补偿 */
    padding: 16px;
  }

  /* P1-B：长公式 display 块默认按 min-content 撑开描述表，会把 label 列压成竖排。
     固定表格布局 + 内容 cell 收缩，让公式在 cell 内 overflow-x 横滑，label 保持 76px 单行。 */
  .answer-dialog .el-descriptions__table {
    table-layout: fixed;
    width: 100%;
  }

  .answer-dialog .el-descriptions__content {
    overflow: hidden;
  }

  /* 6.9.29 修复：footer 在滚动体之外，按钮天然位于选项之后，不再用 sticky/order/margin hack。
     安全区内边距移到 footer，避免真机 Home Indicator 遮挡提交按钮。 */
  .answer-dialog .el-dialog__footer {
    flex: 0 0 auto;
    padding-bottom: calc(12px + env(safe-area-inset-bottom));
  }
}
</style>
