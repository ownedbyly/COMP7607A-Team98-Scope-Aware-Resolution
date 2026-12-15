# Team 98 · R4.3 项目状态

更新时间：2026-12-15（Held-out 运行后审计）

## 当前结论

**R4.2 Development 已完成并通过独立重放；R4.3 Held-out
已执行，但运行状态为 INCOMPLETE。** 本包已完成证据完整性审计和 Final
Report 更新。没有发起新的 API 请求。

  ---------------------------------------------------------------------------------------------
  阶段                    状态                    证据
  ----------------------- ----------------------- ---------------------------------------------
  Proposal                完成                    `reports/Final_Report.md`
  与四条件研究问题                                

  DEV-001--012            完成                    `data/development/approval_ledger.json`
  故事方向批准                                    

  R4.2 Development        完成                    48/48 决策，48/48 严格合规

  R4.2 Development        通过                    195
  独立重放                                        个逻辑模型调用；原始请求/响应与评分重建一致

  R4.3 Held-out owner     已记录                  结果包 `owner.json` 中的授权与锁定指纹匹配
  approval                                        

  R4.3 Held-out 模型运行  **INCOMPLETE**          142/144 决策；HLD-036 C3 提取时发生模型 ID
                                                  不匹配，C4 未运行

  Held-out 结果审计       完成                    `audit/HELDOUT_RUN_AUDIT.md`

  Offline regression      通过                    225/225

  R4.3 release check      通过                    基线清单、锁定代码和 R4.2 Development gate
                                                  已核验

  Final Report            已更新                  `reports/Final_Report.md`

  GitHub / 最终提交整理   待处理                  需按课程提交要求决定公开材料
  ---------------------------------------------------------------------------------------------

## Held-out 核心结果

  条件      完成   合规   完成样本 ACR
  ------ ------- ------ --------------
  C1       36/36     33          91.7%
  C2       36/36     34          94.4%
  C3       35/36     35           100%
  C4       35/36     35           100%

在四条件均完成的 35 个 Episode 上：C1 为 32/35，C2 为 33/35，C3 和 C4
均为 35/35。C3--C4 的 35 个完整配对全部打平；17 个完整匹配 Family
也全部打平，平均差异 0.0 个百分点。

因此，目前证据支持"保留约束事件可能改善本测试集中的行动合规"，但**没有证明
Resolver 相较于 Raw Events 带来额外的行动准确率收益**。

## 运行中断与边界

-   HLD-036 的 C3 extraction 收到 HTTP 200，但返回的 model ID 与冻结的
    expected response model 不一致，严格检查拒绝该响应。
-   HLD-036 的 C4 因 C3 失败而未运行；两项均不计入行动准确率。
-   HLD-028 有一次摘要 `finish_reason=length`，按冻结规则进行了唯一一次
    768-token 补救并成功。
-   共记录 588 个新请求（含 preflight），745,458
    tokens。归档没有可核验的实际 CNY 账单。
-   Held-out 上传包不含 `labels.approved.jsonl` 或封存源数据。
-   不要把本次结果描述为 36/36 完整实验，也不要自动重跑全套 Held-out。

## 执行约束

本次 `APPROVE R4.3 HELDOUT36` 已绑定到本次锁定、Development
证据和封存清单并实际使用。它不是下一次运行的通用授权。任何 HLD-036
后续执行都必须作为单独的执行决定；不得更改
Prompt、Resolver、评分规则或用 Held-out 标签调参。

## 交付文件

-   `reports/Final_Report.md`：更新后的研究报告。
-   `audit/HELDOUT_RUN_AUDIT.md`：运行、绑定、完整性与结果审计。
-   `evidence/Heldout/heldout_20261215T131529Z_b28d5b9c_UPLOAD.zip`：不含封存标签的
    Held-out 结果包。
-   `HANDOFF_CN.md`：中文交接说明。
-   `R4_3_PACKAGE.sha256` 与 `SHA256SUMS.txt`：更新后的文件清单。
