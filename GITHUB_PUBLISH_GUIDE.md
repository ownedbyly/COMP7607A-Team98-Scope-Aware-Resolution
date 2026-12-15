# GitHub 发布指南（Windows 11）

这份工程包已经准备好 Git 发布脚本。**不要把 ZIP
文件本身作为单个文件上传**；先解压，再把解压后的项目目录作为 Git
仓库提交。

## 1. 下载并解压

下载 `Team98_R4_WORK_PACKAGE.zip`，例如解压到：

``` text
D:\HKU\COMP7607A-Team98-R4\Team98_R4_WORK_PACKAGE
```

确认该目录下能看到
`README.md`、`CURRENT_PROJECT_R4_3`、`reports`、`audit` 等内容。

## 2. 在 GitHub 创建一个空仓库

登录 GitHub，打开：

https://github.com/new

建议设置：

- Repository name：`COMP7607A-Team98-Scope-Aware-Resolution`
- Description：`HKU COMP7607A Team 98 — Scope-aware constraint resolution after context compaction`
- Visibility：先选 **Private**
- **不要**勾选 Add a README file
- **不要**添加 `.gitignore`
- **不要**选择 License

创建后，仓库应当是空的。这样脚本可以安全地推送第一个 `main` 分支。

GitHub 连接账户当前识别的用户名是
`ownedbyly`。如果你使用同一个账户，Remote URL 应为：

``` text
https://github.com/ownedbyly/COMP7607A-Team98-Scope-Aware-Resolution.git
```

## 3. 确认 Git 已安装

打开 PowerShell：

``` powershell
git --version
```

如果显示版本号即可继续。如果提示找不到 `git`，先安装 Git for
Windows，再重新打开 PowerShell。

## 4. 执行发布脚本

``` powershell
cd "D:\HKU\COMP7607A-Team98-R4\Team98_R4_WORK_PACKAGE"
Set-ExecutionPolicy -Scope Process Bypass
.\tools/GITHUB_PUBLISH.ps1 -RemoteUrl "https://github.com/ownedbyly/COMP7607A-Team98-Scope-Aware-Resolution.git"
```

脚本会： 1. 检查 Git 和项目目录； 2. 扫描常见 API Key、GitHub
Token、Bearer Token 和私钥格式； 3. 检查远程仓库是否为空； 4. 初始化本地
`main` 分支； 5. 添加文件并展示待提交清单； 6. 等待你输入 `y` 确认； 7.
创建首次 commit 并推送到 GitHub。

首次推送时，如果 Git Credential Manager 弹出浏览器登录窗口，请使用你的
GitHub 账户完成授权。**不要把密码、Personal Access Token 或 API Key
粘贴进脚本或提交到仓库。**

## 5. 发布后验证

打开：

https://github.com/ownedbyly/COMP7607A-Team98-Scope-Aware-Resolution

确认页面中能看到： - `README.md` - `CURRENT_PROJECT_R4_3/` -
`reports/Final_Report.md` - `audit/HELDOUT_RUN_AUDIT.md` -
`R4_3_STATUS.md`

如果仓库仍为
Private，老师或助教默认无法查看。若需要提交仓库链接，请按课程要求决定公开仓库，或把指定老师/助教添加为
collaborator。不要在未确认课程规定前直接公开。

## 6. 报告里的 GitHub 链接

仓库创建并成功推送后，才能确定真实 GitHub
URL。届时再把链接加入最终报告；在此之前不要写入一个尚未验证的链接。
