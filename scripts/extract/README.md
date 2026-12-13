# 6.9.11 题库抽取流水线（A → B → C → D）

> 目的：把「AI 逐页看图」换成「脚本流水线」，把剩余 153 页的抽取从 ~19 小时压到 **1–2 小时**。
> 分工：**A / C / D 由监督方实现（已完成）**，**B 段（本地 OCR）交给 Work Buddy**。

---

## 0. 四段分工

| 段 | 脚本 | 负责 | 状态 |
|---|---|---|---|
| **A 渲染** | `scripts/extract/a_render.py` | PDF → 逐页 PNG + manifest | ✅ 已完成 |
| **B 识别** | `scripts/extract/b_ocr.py`（**待 Work Buddy 实现**） | PNG → OCR 行（带坐标） | ⬜ 待实现 |
| **C 结构化** | `scripts/extract/c_structure.py` | OCR 行 → 题库 JSONL | ✅ 已完成 |
| **D 导入** | `scripts/extract/d_import.py` | JSONL → 数据库（幂等 + 模糊查重） | ✅ 已完成 |

所有命令都在**仓库根目录**执行，用项目 venv 的 python：

```powershell
$py = "D:\project_AI\SmartQuiz\backend\.venv\Scripts\python.exe"
```

---

## 1. B 段接口契约（**这是必须遵守的部分**）

对每一页，B 段输出 `_work/ocr/<pdf_stem>/p<NNN>.json`：

```json
{
  "pdf": "库课必刷2000 数学",
  "page": 122,
  "dpi": 200,
  "lines": [
    {"text": "12. 若 f(x) = x² + 1，则", "box": [100, 120, 1500, 180], "conf": 0.97},
    {"text": "A. 3  B. 5  C. 6  D. 9", "box": [100, 200, 1500, 250], "conf": 0.95}
  ]
}
```

要求：

- `pdf` 必须与 PDF 文件名一致（不含 `.pdf`），因为 C 段按目录名找。
- `page` 是**物理页序**（1 起），与 A 段渲染的页码一致。
- `lines` 按阅读顺序（上→下）。**有 `box` 时 C 段会按 y 再 x 重排**，所以 OCR 顺序不完美也能纠正。
- `text` 保留 OCR 原文即可，**不要做"美化"**（不要补全公式、不要改标点）——C 段负责切题与归一化。
- 宽松兜底：如果只出得来纯文本，允许写 `p<NNN>.txt`，一行一个 OCR 行（无坐标）。

---

## 2. A 段：渲染

```powershell
$py scripts\extract\a_render.py --pdf "库课必刷2000 数学.pdf" --pages 122-174
$py scripts\extract\a_render.py --all
```

- 产物：`_work/pages/<pdf_stem>/pNNN.png` + `pages/manifest.jsonl`
- 幂等：已存在的 PNG 跳过（`--force` 覆盖）
- **实测速度：2 页 0.8 秒 → 542 页约 3.6 分钟**

---

## 3. C 段：结构化

```powershell
# 1) 先解析答案册，导出答案映射（可选，便于人工核对）
$py scripts\extract\c_structure.py --answers-only `
    --pdf "数学答案" --pages 78-90 --out-answers _work\6.9.11\answers_math.json

# 2) 结构化题册页
$py scripts\extract\c_structure.py `
    --pdf "测试题册" --subject 数学 --pages 122 `
    --answer-pdf "测试答案" --answer-pages 90
```

产出：`_work/extracted/<学科>_<起>-<止>_ocr.jsonl`，字段与既有 100 题完全同构。

**C 段会做的判断**：

| 判断 | 规则 |
|---|---|
| 题号起点 | 行首 `数字.` / `数字、` |
| 选项 | `A.` / `A、` / `（A）`；支持**一行多选项**（已修 bug）与每选项一行 |
| 单选 | 选项 ≥ 2 |
| 填空 | 题干含 3 个以上下划线 `___` |
| 判断 | 题干以 `（ ）` 结尾且无选项 |
| 解答 | 其余 |
| 答案 | 从答案册**速查表**解析：`1-5 CABDB`、`12.C`、`1-5 √××√√` |
| 公式 | 含 `\ ^ _ ∫ ∑ √ ≤ ≥ π` 等符号 → 标 `needs_manual_fix`（OCR 给不出 LaTeX） |

### ⚠️ 答案映射：必须按栏目隔离（2026-12-06 实测后加固）

题库书**每个栏目（刷基础 / 刷提高 / 刷真题）的题号都从 1 重新编号**，而答案册的"答案速查"
也是按栏目分组的（实测：`p092 单项选择题 1-15 DBBBBA…`、`p096 单项选择题 1-12 BBCDA…`）。

因此**不能**拿答案页的页内题号直接匹配题册——同一 seq 会套到不同栏目、不同题上，
产生**大量错答案**（实测：102 题里 101 题被套上答案，其中绝大多数是错的）。
**错答案比缺答案更糟。**

加固后的行为：

- `--allow-inline-answers` **默认关闭**，默认不解析答案页的页内题号；
- 答案只从 **`--answers-file`（显式映射 JSON，`{"8": "A", "9": "C"}`）** 注入，由调用方**按栏目**准备；
- 缺答案的题照常产出，但 `answer={}`、`needs_manual_fix` 写明原因；
- D 段把缺答案的题分离到 `<文件>_noanswer.jsonl`，**不导入**，等答案映射补齐。

**推荐的生产方式（混合流水线）**：

1. OCR 批量产出「题干 + 选项」（快，且质量可接受）；
2. 答案映射由「人/AI 只读答案册的答案速查页」产出——**一页速查通常覆盖 40–50 道题**，成本极低；
3. C 段用 `--answers-file` 注入该栏目映射；
4. D 段导入，缺答案的单独留档。

**已知限制**（必须知道，否则会误判"脚本不行"）：

1. **题号口径**：`seq` 用书上的**页内题号**，答案册速查表也必须用同一口径。若书上不重新编号，用 `--seq-offset` 调。
2. **公式**：本地 OCR 出不了 LaTeX，C 段只标 `公式/符号需人工或专门工具转 LaTeX`，不瞎编。
3. **解析**：OCR 无法区分"解析文字"和"题干续行"，所以 C 段把 `explanation` 留空——这也符合"解答题不逐字转写、只记答案+页码"的省时策略。

---

## 4. D 段：导入（**重点：防止重复入库**）

```powershell
$py scripts\extract\d_import.py --dry-run    # 只看，不写库
$py scripts\extract\d_import.py --apply      # 正式导入
```

流程（每个文件）：**模糊查重 → dry-run → 正式导入 → 幂等复跑 → 记录**。

### 为什么必须有模糊查重

库内唯一约束是 `content_hash`（题干+选项+题型的指纹）。**选项里差一个空格或标点，指纹就不同**，于是同一道题会被当成新题插入。

实测：6 道已有题，用 OCR 线路重新结构后，导入命令报 `success=6 duplicate=0`（全部当新题），而模糊查重显示 **6/6 相似度 1.000** 且 5 题文字几乎一致。

因此 D 段默认：

- 相似度（去空白后 `difflib`）**≥ 0.90** → 判为疑似重复；
- 疑似重复的题**不导入**，生成 `_filtered.jsonl`（原文件不动）后只导剩余部分；
- 若**全部**被判疑似 → 该文件整体跳过，等人工核对；
- 需要强导时用 `--allow-fuzzy`。

> 阈值 `FUZZY_THRESHOLD = 0.90` 在脚本顶部，可按需调。

---

## 5. 端到端

```powershell
# 1) 渲染剩余页（A）
$py scripts\extract\a_render.py --pdf "库课必刷2000 数学.pdf" --pages 122-174
$py scripts\extract\a_render.py --pdf "库课必刷2000 C语言.pdf" --pages 55-154

# 2) 识别（B，Work Buddy 实现后）
$py scripts\extract\b_ocr.py --pdf "库课必刷2000 数学" --pages 122-174

# 3) 结构化（C）——按 10 页一段出文件，便于分批导入
$py scripts\extract\c_structure.py --pdf "库课必刷2000 数学" --subject 数学 `
    --pages 122-131 --answer-pdf "数学答案" --answer-pages 91-96

# 4) 导入（D）
$py scripts\extract\d_import.py --dry-run
$py scripts\extract\d_import.py --apply
```

---

## 6. 质量门槛（每批必查）

| 指标 | 阈值 | 怎么查 |
|---|---|---|
| 切题率 | 该页题目数 ≈ 人工目测数 | C 段输出 `题数` |
| 缺答案 | 0（或 <5% 且已标注） | C 段输出 `缺答案` |
| 选项异常 | 0 | C 段输出 `单选但选项不足` |
| 疑似重复 | 必须人工看 `fuzzy_samples` | D 段输出 |
| 公式待补 | 记录数量，数学页可能很高 | C 段输出 `公式待补` |

**任何一批切题率为 0 或选项异常 > 20%，说明 B 段输出不符合契约，停下来查，不要导库。**
