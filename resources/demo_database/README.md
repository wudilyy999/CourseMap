# 完整演示数据库

本目录保存 SQLite 一致性快照的四个 gzip 分卷，包含 `test` 演示账号及其岗位、学习、面试、核验记录，以及全部 **83 份课件原件**。课件原件存于 `document_sources.original`，正文、来源和页码也在数据库中；无须另行寻找原件。

账号：`test`，密码：`12345678`。这是公开演示账号，请勿用于保存私人资料或复用此密码。

在项目根目录执行（Python 3.12）：

```powershell
python tools/restore_demo_database.py
python main.py
```

已有数据库时脚本会拒绝覆盖。可还原到另一个文件：

```powershell
python tools/restore_demo_database.py --output data/shared-demo.sqlite3
python main.py --db data/shared-demo.sqlite3
```

不使用 `--demo`，因为该参数使用独立临时库。还原脚本仅用 Python 标准库，先验证分卷 SHA-256、完整数据库 SHA-256 及 SQLite 完整性，再创建目标文件。需要约 400 MB 临时空间，完成后清理临时文件。

`manifest.json` 记录字节数、摘要和快照记录数量。本快照经项目所有者明确授权公开演示账号内容及课件；本机 API 配置和 Key 不包含在内。恢复后可在界面自行配置模型，离线功能可直接使用。
