# 艾德生物（AmoyDx）月度新品监测

每个月1号自动检查厦门艾德生物是否有新品上市，并分析新品中是否使用了 **Abcam 的抗体或蛋白**。

## 快速开始

### 1. 上传到 GitHub

```bash
# 在你本地或 Codespace 里
git clone <你的仓库地址>
# 把本目录的文件复制进去
cd amoydx-monitor-action
git add .
git commit -m "Add AmoyDx monthly monitor"
git push
```

### 2. 启用 GitHub Actions

推送到 GitHub 后，Actions 会自动启用。工作流已配置为：
- ⏰ **每月1号 UTC 1:00（北京时间 9:00）自动运行**
- 也支持在 GitHub 仓库页 → **Actions** → **艾德生物月度新品监测** → **Run workflow** 手动触发

### 3. 查看报告

每次运行后，报告会生成在 `reports/` 目录下，也可以到 Actions 页面下载 Artifact。

## 文件说明

| 文件 | 说明 |
|------|------|
| `monitor.py` | 核心监测脚本（数据采集 + 分析 + 报告生成） |
| `.github/workflows/monthly-monitor.yml` | GitHub Actions 定时任务配置 |
| `requirements.txt` | Python 依赖 |
| `reports/` | 生成的监测报告存放目录 |

## 工作原理

1. **采集数据**：抓取艾德官网新闻、搜索 NMPA 注册信息、搜索行业新闻
2. **分析产品**：检查每款产品的组成成分是否包含 **Abcam** 相关关键词
3. **生成报告**：以 Markdown 格式输出结构化报告，包含 Abcam 使用情况分析
4. **对比历史**：自动缓存本次结果，下次运行时与上次对比

## 扩展配置

如需邮件通知，可在 `.github/workflows/monthly-monitor.yml` 中添加邮件发送步骤，
或在 GitHub 仓库 Settings → Secrets and variables 中配置通知方式。
