# Team 98 R4.3 · Post-run Audit Package

本目录是 R4.3 Held-out 执行后的审计与研究交付包，不是新的运行授权。

## 当前状态

-   R4.2 Development：48/48 决策完成，48/48 严格合规；独立重放通过。
-   R4.3 Held-out：**INCOMPLETE**，142/144 决策完成。
-   中断点：HLD-036 C3 extraction 的响应模型 ID 未通过冻结检查；HLD-036
    C4 未运行。
-   完整审计：见 `audit/HELDOUT_RUN_AUDIT.md`。
-   最终研究报告：见 `reports/Final_Report.md`。

## 重要边界

-   不要重新运行完整 Held-out，也不要用 Held-out 标签调 Prompt、Resolver
    或评分器。
-   结果上传包位于 `evidence/Heldout/`，不包含 `labels.approved.jsonl`
    或封存源数据。
-   本次授权已用于本次执行；不自动授权下一次付费调用。
-   原始运行记录、协议锁和结果包均保留。没有修改冻结的模型
    Prompt、Resolver 或评分逻辑。

## 离线复核

在 Windows 或兼容的 Python 3.10+ 环境中，从项目根目录运行：

``` powershell
Push-Location .\CURRENT_PROJECT_R4_3
python -B -m unittest discover -s tests
python -B .\r4.py --mode heldout
Pop-Location
```

上述命令只运行离线测试和 release check，不访问模型、不读取封存 Held-out
数据。预期分别为 225 项测试通过，以及 R4.2 Development 48/48
的独立重放通过。

`R4_3_RUNBOOK.md` 保留的是运行前历史说明。当前已存在一次 Held-out
运行结果；不得将运行前指引当作再次执行的授权。
