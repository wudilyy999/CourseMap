# 网页资料采集：本次运行记录

日期：2026-12-30。Windows，本项目Python虚拟环境，电脑已有Microsoft Edge。未安装软件或模型，未读取应用配置、API key、用户数据库或日常浏览器配置。

## 代码与隔离smoke

入口：`tools/crawl_xiaohongshu.py`、`tools/crawl_boss.py`；共用实现 `tools/collect_web.py`。

命令：

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_web_collect.py
```

首次运行结果：`6 passed in 0.99s`。其中DOM用例启动本机已有浏览器，载入合成HTML，实际执行与采集程序相同的JavaScript。其余用例使用临时目录和页面替身。

| 检查 | 预期 | 本次实际 |
| --- | --- | --- |
| 来源地址和输入 | 只接受两站支持的HTTPS详情链接；拒绝空关键词和越界参数 | 通过 |
| 导出与字段 | 保留正文和来源、去除URL查询参数、隐藏常见手机号/邮箱、CSV公式前缀处理、不覆盖已有目录 | 通过 |
| 浏览器DOM提取 | 提取合成小红书正文/标签/日期，以及合成BOSS的JD/公司/薪资/城市/学历/经验；识别验证页；结束清理临时配置 | 通过 |
| 搜索与去重 | 链接去重后访问详情，相同正文只留一条 | 通过 |
| 中途停止 | 登录/验证导致停止时保留已取得内容和停止状态 | 通过 |
| 空结果 | 输出0条并记录no_data，退出码非0 | 通过 |

两个独立入口的 `--help` 已运行，参数显示正常。`git diff --check` 已执行，无空白错误。

## 真实网页少量访问

各执行一次，无登录状态，最多1个详情，不滚动，不等待人工确认：

```powershell
.\.venv\Scripts\python.exe tools/crawl_xiaohongshu.py --keyword 'Python 后端 面经' --limit 1 --scrolls 0 --non-interactive
.\.venv\Scripts\python.exe tools/crawl_boss.py --keyword 'Python 后端 实习' --limit 1 --scrolls 0 --non-interactive
```

| 站点 | 预期 | 实际 | 判断 |
| --- | --- | --- | --- |
| 小红书 | 可访问则采集；出现登录/安全验证则停止并如实留档 | 检测到登录或安全验证，停止，0条，status=stopped | 停止处理生效；真实正文采集待手动登录后验证 |
| BOSS直聘 | 可访问则采集；出现登录/安全验证则停止并如实留档 | 检测到登录或安全验证，停止，0条，status=stopped | 停止处理生效；真实正文采集待手动登录后验证 |

原始记录分别位于：

- `artifacts/web_collect/xhs-20261230-200502-129102/run.json`
- `artifacts/web_collect/boss-20261230-200502-128588/run.json`

上述目录中的records.json均为空数组，未把登录页面当作面经或JD。原始输出位于git忽略的artifacts目录，本文件保存运行摘要。当前不能将这次测试描述为“已成功采到两站真实正文”；下一步是在交互模式中由使用者手动登录并各采1条，核对标题、正文、来源链接与脱敏结果。

## 后续小组试用与只读核查（2026-12-30）

小组随后反馈两个程序均可用。本次核查新增输出：小红书 `xhs-20261230-201105-765850` 状态completed，导出1条548字正文，可作为真实成功采集记录。BOSS的 `boss-20261230-201322-325660` 记录发现125个候选详情链接，在中断前导出0条；其余两次新增运行也为中断、0条。结论分别记为“小红书真实正文导出成功”和“BOSS小组试用反馈可用，完整JD导出记录待补存”，不将125个候选链接写成125条已采集JD。

## JD来源改为智联招聘（2026-12-30）

根据小组实际使用反馈，停止继续适配BOSS，JD入口改为 `tools/crawl_zhaopin.py`。旧 `crawl_boss.py` 仅提示并转到智联，历史运行记录保留。没有访问网站私有接口、修改浏览器防护设置或处理网站签名。

当前智联搜索页的职位卡片是DIV，选中后右侧才提供该职位的详情链接。已实现按正常点击、等待、提取链接的流程取得多个候选，再打开公开详情页；详情选择器依据本次真实页面的summary-planes、describtion-card与company-info结构核对。

本轮验证命令：

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_web_collect.py
.\.venv\Scripts\python.exe tools/crawl_zhaopin.py --keyword 'Python' --limit 2 --scrolls 0 --wait 3 --non-interactive
```

- 隔离smoke：**7 passed in 0.93s**，涵盖小红书原提取、新智联DOM字段、隐藏薪资、摘要标记、逐卡发现链接、去重导出、停止与空结果。新旧两个JD命令的help均已运行，`git diff --check`修正文件换行后通过。
- 真实采集：`artifacts/web_collect/zhaopin-20261230-203142-128302/`，**completed，2条**，正文长度分别804、518字。此前单条试跑也成功导出1条804字正文。
- 两条页面均提示“登录查看完整内容”，故均标记 `content_scope=public_excerpt`、`requires_login_for_full=true`，run.json中excerpt_count=2。结果证明搜索卡片切换、详情提取和导出实际可运行；本次采到的是登录前摘要，登录后完整JD未在本次验证中取得。
- 输出仍是人工核对前的候选资料，未写入用户数据库，也未覆盖正式来源目录。


## 今晚记录的仓库归档

最新完整演示库已更新，记录数量与还原结果见 [快照核查记录](evening_records_20261230.json)。采集原始导出已归档：[小红书面经](crawler_runs_20261230/xiaohongshu/records.json)、[智联招聘JD](crawler_runs_20261230/zhaopin/records.json)。
