# 题目导入流水线

把 PDF 教材变成数据库里的题，分四段，每段独立、可重跑、幂等。

```
PDF ──a_render──> PNG 页图 ──b_ocr──> 每页 OCR 文本
                                          │
                    c_structure <─────────┘   （+ 答案册、栏目台账）
                          │
                    JSONL ──d_import/import_questions──> SQLite
```

## 1. 渲染 `a_render.py`

```bash
python scripts/extract/a_render.py --pdf book.pdf --pages 1-50 --dpi 200
```

- 输出 `_work/pages/<书>/pNNN.png` 与 `manifest.json`
- 幂等：已渲染的页默认跳过，`--force` 重渲染
- 只做渲染，不做识别 —— 换 OCR 引擎不用改后面几段

## 2. OCR `b_ocr.py`

```bash
python scripts/extract/b_ocr.py --pages _work/pages --out _work/ocr --dpi 200
```

- 输出 `pNNN.json`：`{"pdf": ..., "page": N, "dpi": ..., "lines": [{"text":..., "box":[...], "conf": 0.97}]}`
- 这是**段落契约**：结构层只依赖这个格式，不关心用的哪个 OCR

## 3. 结构化 `c_structure.py`

```bash
python scripts/extract/c_structure.py --pdf book.pdf --subject 数学 \
    --pages _work/ocr --answers-file answers.json --out out.jsonl
```

关键设计：

- **按栏目切题**：教材每个栏目题号从 1 重新开始，答案册也按栏目编号；跨页时用栏目台账（`sections.json`）继承；
- **答案来源**：优先答案速查表（按题号），其次答案册详解；`--answers-pages` 限定答案页码范围避免串味；
- **质量闸门**（宁缺毋滥）：
  - `single` 答案字母必须在该题 4 个选项内
  - 选项 label 不能重复、不能为空
  - 题干不能过短、不能是纯符号
  - 低置信度的进 `_noanswer.jsonl` 而不是硬塞答案
- **默认不猜**：页内题号与答案册题号不同源时，宁可标为缺答案，不用「页内序号」硬套

## 4. 导入 `d_import.py` / `import_questions`

```bash
python backend/manage.py import_questions --file out.jsonl --dry-run
python backend/manage.py import_questions --file out.jsonl --batch-name "..." --chunk-size 50
```

- `content_hash` 幂等：同一题重复导入判为 `duplicate`，不会产生副本
- `--chunk-size`：每 N 题一个事务，失败只回滚该批
- 自动挂知识点（`kp_rules.json` 规则匹配）
- `--dry-run` 只校验不写库，输出 `total / success / duplicate / failed`

## 踩过的坑（写进代码的注释里）

| 坑 | 现象 | 处理 |
|---|---|---|
| 页内序号当答案题号 | 大批答案张冠李戴 | 只按「栏目内题号」对齐，跨页用台账 |
| OCR 双栏交错 | 答案与题干错位 | 答案只从「答案页」取，不从题册页猜 |
| 判断题被标成 `short_answer` | 前端显示文本框而非对/错 | 导入前按答案文本二次判定题型，补 `T/F` 选项 |
| `status` 未同步 | 审了却抽不到 | 审批时同时置 `status='published'` |
| 难度默认全为 2 | 组卷凑不出 6/10/4 | 抽取阶段就写 `difficulty`（填空1 / 单选2 / 解答3） |
| 解析混入录入备注 | 学员看到「答案见P175」 | 导入与展示两侧都清洗 |
