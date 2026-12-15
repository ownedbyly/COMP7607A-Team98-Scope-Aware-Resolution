# Team 98 R4 · 中文交接

## 一句话状态

**Development 已完整通过；Held-out 已真实运行，但因 HLD-036 的模型 ID
校验失败而停在 142/144。审计和报告更新已经完成。**

## 已核验事实

### R4.2 Development

-   12 个 Development Episode × 4 个条件，共 48/48 决策。
-   48/48 严格行动合规。
-   195 个逻辑模型调用；历史请求回放和下游评分已独立重建。
-   C3/C4 完整配对 12/12，差异 0.0 个百分点。
-   DEV-002、DEV-012
    的事件/状态表示错误仍然保留；不能因为最终动作正确就忽略。

### R4.3 Held-out

-   36 个 Episode、18 个匹配 Family。
-   C1：36/36 完成，33/36 合规。
-   C2：36/36 完成，34/36 合规。
-   C3：35/36 完成，35/35 已完成决策合规。
-   C4：35/36 完成，35/35 已完成决策合规。
-   在 35 个四条件共同完成的 Episode 上：C1 32/35、C2 33/35、C3/C4
    35/35。
-   C3/C4 的 35 个完整配对全部打平；17 个完整 Family 全部打平，C4−C3 为
    0.0 个百分点。
-   HLD-036 C3 extraction 的 HTTP 200 响应返回了不符合冻结协议的 model
    ID，程序拒绝该响应，随后 HLD-036 C4 未运行。
-   共 588 个新请求（含 preflight），745,458
    tokens。归档未提供实际账单金额。

## 审计与交付

-   两个原始 ZIP 均保留；Held-out 结果包已放入 `evidence/Heldout/`。
-   R4.2 Development 独立重放通过。
-   R4.3 Offline Tests：225/225。
-   R4.3 release check 通过。
-   Held-out 上传包不含封存标签和原始封存数据。
-   `reports/Final_Report.md` 已按实际结果更新。
-   `audit/HELDOUT_RUN_AUDIT.md`
    记录哈希、审批绑定、调用、失败和统计结果。

## 研究结论

目前数据支持：在这套脚本化邮件任务中，保留约束事件比仅使用 Full History
或普通 Summary 更有帮助。

但没有证据证明 C4 的 Deterministic Resolver 在行动准确率上优于 C3 的 Raw
Events。C3/C4 全部完整配对打平。这个负结果应如实报告，不应再通过调整
Held-out Prompt 来追求 C4 胜出。

## 后续边界

-   不要重新运行整个 Held-out。
-   不要使用 Held-out 标签调参。
-   不要将 35/35 写成 36/36。
-   本次一次性授权已经使用，不是下一次运行的通用授权。
-   如果未来决定补做 HLD-036，必须作为单独执行决定处理；不能绕过模型 ID
    检查或把失败响应当成有效结果。
-   GitHub 与课程最终提交材料整理仍待处理。
