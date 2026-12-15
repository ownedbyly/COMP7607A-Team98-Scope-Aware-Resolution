# Team 98 · R4.1 Windows 交接

## 现在只做这一项

在 Windows 11 解压到新文件夹，不覆盖 R3。进入能看到 `RUN_DEV12.ps1` 的目录，在 PowerShell 运行以下命令。建议使用已有 Python 3.13 的 Anaconda PowerShell，最低 3.10，只需标准库。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\RUN_DEV12.ps1 -ReviewAndRun
```

先显示 `OFFLINE PASS`，随后显示模型、授权指纹和 195 次请求上限。此时尚未发出请求。确认本地账户、额度和本次范围后，只在同意完整付费开发实验时输入 `APPROVE R4 DEV12`，直接回车取消。脚本沿用当前进程的 `AIHUBMIX_API_KEY`，未设置时隐藏输入。不要把密钥写入脚本或发给他人。若 Python 未找到，可在命令末尾加 `-PythonExe "完整的 python.exe 路径"`。

成功会看到 `VERIFIED clean new calls 195 decisions 48`，随后显示 `Results:` 和 ZIP 路径。技术验收不要求模型全答对。把自动生成的 `runs\clean_*.zip` 回传。保留同名原始目录供后续冻结使用。失败时同样保留已写入的记录，出现 FAILED 或 INCOMPLETE 时回传该次包，不要自动重跑。若在授权前因文件缺失而停止，原样重新解压即可。强制关闭进程可能只留下目录，请保留整个目录。

## 为何建议从头运行

| 路径 | 新请求 | 解释 |
|---|---:|---|
| 继续使用第 132 次原始回复 | 63 | 已含旧预检。还差 3 份摘要、45 次提取、15 个决策。只适合探索。 |
| 重新请求失败摘要后继续 | 64 | 同上另加 1 次重取。违反原无重试约定，可能改变三个条件的共同输入，未启用。 |
| 完整 R4 开发运行 | 195 | 1 次预检、12 份摘要、134 次提取、48 个决策。可进入正式冻结。 |

上次的 33 个决策不会被并入新实验。摘要原文可无损取回，旧记录仍按当时约定记失败。建议直接选完整路径，避免先花 63 次再重做。R4 的校验规则在看过故障后才确定，完整运行能使所有样本从开始就使用同一规则。

## 其他入口

以下命令彼此独立，无需按顺序执行。

- 仅验证文件和历史回放，不读密钥、不连接模型。运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\RUN_DEV12.ps1`。两份启动器都默认离线。
- 若只做探索，可在第一条付费命令末尾加 `-Recover`，控制台另需 `APPROVE R4 RECOVERY`。成功显示 `VERIFIED recover new calls 63 decisions 48`。这里的 48 是混合来源的完整诊断视图。每次模型调用有 `origin`，旧调用也保留原时间和原始响应。重放阶段的程序耗时不能当作历史延迟。此模式不能解锁独立评估。
- 复测全部离线用例可从根目录执行下方命令。

```powershell
Push-Location .\CURRENT_PROJECT
python -X utf8 -B -m unittest discover -s tests -v
Pop-Location
```

## 后续独立评估

现在不要运行。先审阅完整开发结果并确认结束调试。保留本机旧 R3 的原始封存目录，不要把它复制到本包。只有单独批准封存字段、代码冻结、支出范围及本次评估后才可继续。以下两个变量均指向本机目录，按实际位置替换。

```powershell
$dev = ".\runs\clean_完整运行目录名"
$sealed = "..\Team98_DEV12_R3\data\heldout"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\RUN_HELDOUT36.ps1 -DevRun $dev -SealedDir $sealed -ReviewAndRun
```

只有输入独立口令 `APPROVE R4 HELDOUT36` 才可放行。先复核完整开发目录、原始请求、评分和实现指纹，拒绝旧 R3、探索结果、残缺或修改记录。封存清单与五份文件逐字节校验。离线准备阶段单独创建批准副本，只改审阅状态，不回写封存源。生成函数只用题面和指纹，关闭原始输出后才评分。预期 `VERIFIED heldout new calls 594 decisions 144`。涉及封存内容的完整运行目录只保存在 Windows，不自动压缩回传。不得在之后根据答案改提示词。

所有运行均无自动重试、无充值、无真实邮件。任何新执行都生成独立目录并要求新授权。改变代码、提示、参数、脚本或数据后须重新发布和验证，不能沿用旧冻结。不要使用 src 下为历史回归保留的旧入口。
