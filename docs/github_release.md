# GitHub 发布流程（课程作业）

## 1. 发布前检查

在项目根目录运行：

```powershell
git status --short
git check-ignore -v results .tools tmp_figs
python -m py_compile scripts/*.py
```

确认没有密码、token、服务器私钥、训练 checkpoint、SUMO 安装包或个人路径。`results/` 和 `.tools/` 默认不提交；如果要公开正式结果，应只选择性提交小型汇总表和论文图，并在 README 中注明生成命令。

## 2. 在 GitHub 创建空仓库

在 GitHub 网页点击 **New repository**，填写仓库名，例如 `sumo-radar-signal-control-coursework`。推荐选择 **Private** 直到课程提交完成；不要勾选自动生成 README、`.gitignore` 或 License，因为本地已经准备好了这些文件。创建后复制仓库的 HTTPS 地址。

## 3. 初始化并提交本地代码

```powershell
cd C:\Users\admin\Documents\ChatGPT\SUMO
git init
git branch -M main
git add .
git status --short
git diff --cached --stat
git commit -m "Initial reproducible SUMO signal control coursework"
```

提交前重点看 `git diff --cached --stat`：不应出现 `.tools/`、`results/`、`tmp_figs/`、`*.pt` 或 `*.tar.gz`。

## 4. 连接 GitHub 并推送

将下面的地址替换成你创建的仓库地址：

```powershell
git remote add origin https://github.com/你的用户名/你的仓库名.git
git remote -v
git push -u origin main
```

GitHub 现在通常不接受账户密码作为 Git HTTPS 密码。若提示登录，使用 GitHub CLI 登录、Git Credential Manager，或创建只允许该仓库的 fine-grained Personal Access Token；token 只输入到登录提示中，绝不要写进命令、README 或代码。

## 5. 上传后检查

在 GitHub 网页检查：

- README 能说明项目用途、SUMO/Python 版本和最小验收命令；
- `scripts/`、`scenario/`、`config/`、`docs/` 和论文源文件存在；
- 没有服务器绝对路径、模型 checkpoint、SUMO wheel 或个人凭据；
- 仓库的 **About** 中补充 `SUMO`、`traffic signal control`、`DQN` 等 topic；
- 若课程要求固定版本，记录提交用的 commit short hash。

## 6. 后续修改

```powershell
git status
git add <改过的文件>
git commit -m "Describe the change"
git push
```

如果误提交了 token，应立即撤销 token，并从 Git 历史清理；仅删除工作区文件不能使泄露的 token 失效。

## 课程提交建议

提交 GitHub 仓库地址、commit hash、运行环境说明和报告 PDF。服务器上生成的正式结果可以作为单独的压缩附件或课程平台附件提交，避免把数百 MB 的原始轨迹和 checkpoint 放入普通 Git 仓库。若老师要求完全复现，提供需求种子、模型 checkpoint 和结果文件的单独下载说明，并写明文件大小和校验哈希。
