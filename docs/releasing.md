# Rosette 发布与升级

## 什么时候发布

- 日常开发提交到 main 后，GitHub Actions 执行后端测试、Windows 构建和桌面离线检查。只有正式发布才会触发客户端通知。
- 修复问题递增第三位，增加兼容功能递增第二位，不兼容变更递增第一位。每个版本只发布一次。1.0 和 1.1 沿用历史标签，此后使用三段式版本号。
- 如果某个版本已在本地发给用户，发布新构建时也要递增版本号，保证本地用户能收到更新。

## 准备版本

1. 在 `Engine/VERSION` 填写纯数字版本号，例如 `1.4.2`。客户端、程序清单、执行引擎、安装包和便携包都读取这里的版本号。
2. 新建 `docs/v1.4.2.md`。第一段写用户最需要知道的变化，设置中的更新摘要会使用第一段的首行。后续说明安装、数据迁移和验证限制。
3. 在 Windows x64 上关闭从源码目录运行的 Rosette，或使用独立的干净检出。安装 .NET 10 SDK、Python 3、Git、NSIS 3，再从仓库根目录验证。打包只允许收录已加入 Git 的源码与运行环境，先将新增文件加入索引。

```powershell
$tag = 'v' + (Get-Content Engine/VERSION -Raw).Trim()
.\build.ps1 -Verify
python -X utf8 Packaging/package.py --tag $tag
.\Packaging\verify.ps1 -Tag $tag
```

若 makensis 不在 PATH 中，给打包命令加上 `--nsis "完整的 makensis.exe 路径"`。每一步都要通过才继续。提交已核对的改动，排除 data、用户工作区、凭据和本机生成的安装包。

## 推送和发布

先运行 `git push origin main`，在 [Actions](https://github.com/R0SEele/Rosette/actions) 确认该提交的 Windows 检查成功。保持当前分支为 main，工作区干净，确认准备发布的就是远端 main 对应的提交。随后在仓库根目录执行以下命令。

```powershell
$tag = 'v' + (Get-Content Engine/VERSION -Raw).Trim()
git fetch origin main --tags
if ($LASTEXITCODE -or (git status --porcelain) -or (git branch --show-current) -ne 'main' -or (git rev-parse HEAD) -ne (git rev-parse origin/main)) { throw 'Check your branch and worktree' }
git tag -a $tag -m "Rosette $tag"
if ($LASTEXITCODE) { throw 'Tag creation failed' }
git push origin "refs/tags/$tag"
```

- 标签触发重新检出、校验、构建与打包。发布任务使用 GitHub Actions 自带的仓库令牌。安装程序固定命名为 `Rosette-Setup.exe`。便携包带版本号，两个文件的 SHA-256 写入 `SHA256SUMS.txt`。
- 上传到草稿后，核对三项附件的大小、上传状态和 SHA-256。通过后才公开为最新正式版。检查 [最新发布](https://github.com/R0SEele/Rosette/releases/latest) 和 [客户端读取的版本信息](https://api.github.com/repos/R0SEele/Rosette/releases/latest)。
- 网络或构建服务临时故障时，在 Actions 重跑同一个任务。标签已存在但未触发时，可在 Rosette Windows release 中选择 Run workflow，选 main，再输入已有标签。自动恢复仅覆盖同名、由发布机器人创建的未公开草稿附件。不会覆盖公开版本或把最新版本降级。
- 若错误来自产品代码，修复后使用更高版本号发布。不移动已推送的标签。若仅需修正工作流，可在 main 修订工作流并重试，构建仍使用目标标签的源码。1.1 的历史标签沿用旧版构建流程，不适用上述重试步骤。

## 检查升级

安装版在设置中勾选“自动检查新版本”并保存，启动时和每 12 小时检查一次，也可以手动检查。低版本应收到更新，同版和高版本不应弹出更新。若 GitHub 接口限流，客户端会尝试通过最新发布页提示版本，缺少摘要时不提供应用内下载。用户确认下载后，退出程序再安装。迁移前备份数据与工作区。
