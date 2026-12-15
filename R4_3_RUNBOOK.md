# Team 98 · R4.3 Held-out 一次性运行指南

## 本轮目标

在不重新运行 Development、不调参、不读取 Held-out 内容进行开发的前提下，使用已冻结的 R4.2 实验设置，对 36 条封存案例执行 C1–C4 独立评估。

- Development：R4.2，12 条 × 4 条件，48/48 决策完整。
- Held-out：36 条 × 4 条件，144 个最终决策。
- 基础请求计划：594 次（1 preflight + 36 summaries + 413 extractions + 144 final decisions）。
- 摘要规则：512 tokens 初始上限；只有 `finish_reason=length` 时，允许同一案例再请求一次 768 tokens。
- 绝对请求上限：630 次。每个案例最多一次摘要补救。
- 不对网络错误、未知 POST 结果或其他模型错误自动重试。
- 不使用 Ollama，不连接真实邮箱，所有邮件工具仍是本地模拟器。

## 包内内容

- `R4_2_DEV_EVIDENCE.zip`：固定的 R4.2 Development 证据包，已在本包内固定 SHA-256。
- `CURRENT_PROJECT_R4_3/`：R4.3 独立评估代码；R4.1 原项目保留在 `CURRENT_PROJECT/`，不应修改。
- `protocol/R4_3_LOCK.json`：R4.3 代码、Prompt、模型、设置、摘要补救规则及 Development 证据锁。
- `RUN_HELDOUT_R4_3.ps1`：唯一推荐的 Windows 启动入口。

**不要运行旧的 `RUN_HELDOUT36.ps1`、`RUN_DEV12.ps1` 或 `R4_Launcher.ps1`。** 它们属于历史 R4.1 工程，不是本轮入口。

## 你需要准备的唯一外部目录

找到之前 `NLP_PHASE23_READY` 中的 Held-out 封存目录。目录必须直接包含：

- `episodes.jsonl`
- `ground_truth.jsonl`
- `coverage_matrix.csv`
- `SHA256SUMS.txt`

程序会逐字节验证这些文件与封存清单一致。不要修改、重命名或重新生成它们。R4.3 包本身不包含 Held-out 对话或标签。

## Windows 操作

1. 将本 ZIP 完整解压到一个新目录，例如 `D:\HKU\R4_3`。
2. 打开 Anaconda PowerShell Prompt，进入解压目录。
3. 运行下面这一条命令，把引号中的路径换成你本机 Held-out 封存目录：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\RUN_HELDOUT_R4_3.ps1 -SealedDir "D:\你的路径\heldout"
```

4. 程序先运行 225 项离线回归测试，再核验基线文件和嵌入的 R4.2 Development 证据。此阶段不请求 API Key、不访问模型、不产生 API 费用。
5. 只有所有离线检查通过，才会显示本轮审批范围。确认要运行一次完整 Held-out 时，在本机 PowerShell 输入：

```text
APPROVE R4.3 HELDOUT36
```

6. 随后按提示在本机隐藏输入 AIHubMix API Key。输入不会显示字符。不要把 Key 发到聊天中。

## 审批代表什么

这条审批同时表示：

- 接受已完成独立来源核验的 36 条 Held-out Ground Truth 字段；
- 冻结 R4.2 Development 所用模型、Prompt、Resolver、评分逻辑及 R4.3 摘要补救规则；
- 授权仅运行一次 Held-out 生成与评估。

此前 `audit/HELDOUT_INTEGRITY.md` 记录了 36 条样本、36 份草稿标签及 18 组配对结构的独立核验，未发现需要项目所有者裁决的语义冲突。但这不等于双人盲标，也不能报告人类标注一致率。若你不愿意批准这些字段，不要输入审批短语。

## 结果与回传

成功或失败都会保留本轮运行目录。程序另外生成一个 `*_UPLOAD.zip`：

- 包含原始模型调用、评分、配对结果、诊断、状态和上传清单；
- **不包含** `labels.approved.jsonl`，也不包含 Held-out 封存源文件；
- 不包含 API Key。

将 `*_UPLOAD.zip` 上传回来即可。不要上传整个 Held-out 封存目录，也不要重新运行第二次来覆盖第一次结果。

若发生中断，保留整个运行目录和 `*_UPLOAD.zip`，先回传证据，不要自行改代码或重跑。
