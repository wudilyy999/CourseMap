# 结题实际操作核查

只读快照：2026-12-30 20:47:30（UTC+8）。数据库：`data/xuntu.sqlite3`，SQLite URI mode=ro、query_only=ON。未读取API key或账号凭据，没有向数据库写测试数据。

## 五项实际操作均已留档

| 项目 | 核查结果 | 本次结论 |
| --- | --- | --- |
| 课件问答 | qa_messages=6，其中database课程4条、内置data课程2条；3次依据不足，3次保留本地来源摘录 | 连续使用、拒答/回退及保存流程已实际执行；不把这6条说成6次云端增强成功 |
| 双语助手 | study_dialogues=4：translate=1、explain=2、question=1 | 保存的4份原文选段均与数据库PDF的实际字符区间一致 |
| 笔记与收藏 | study_notes=2：note=1、bookmark=1 | 已保存到真实课件的第2页 |
| 人工核验 | review_steps=4：独立核验1、人工修正2、复核1；同一建议状态已复核 | 原回答、两次实际文字修改、依据及差异均保留，完整三阶段流程成立 |
| 答卷复核 | exam_reviews=1，答卷2份均graded；复核从待评改为10分并保留理由 | 复核针对WHERE/HAVING的演示作答，分数用于流程演示 |

## 来源检查

- 机器学习W1.1_CBU5201.pdf第2页的翻译、讲解和提问，3份保存的选段与原PDF一致。
- database的2.1 SQL students.pdf第54页讲解，保存的选段与原PDF一致。
- 问答摘录中关于子查询ORDER BY的原句，可在2.1 SQL students.pdf物理第59页找到。
- 人工修正按内置data.pdf第2页的比例定义进行，保存了核验说明、两次文字修正和复核。

## 模型记录

review_records共24条，含原有10条云端业务建议、8条本地建议以及新增6条课件问答。此处启用云端的任务标签不能单独证明调用成功。raw_json中保存13次实际模型响应：10次accepted、3次rejected；记录耗时953—4015毫秒，中位2500毫秒，total_tokens合计15721。统计范围仅为本表，双语助手原文/答案另存在study_dialogues。

实际课件问答保留本地摘录时，会显示“模型增强未完成”。其中原句与材料匹配；回退提示本身也采用Markdown引文样式，通用引文检查会将提示判为未匹配，不能把这项未匹配当成原句造假。报告如实描述拒答、本地回退及人工修正，不据此增加无限扩展的结题待办。

## 智联招聘

最新用户运行：`artifacts/web_collect/zhaopin-20261230-203406-573797/`。

- status=completed，count=5，excerpt_count=0。
- 5条正文分别1473、679、1059、577、635字。
- 5条均为content_scope=page_text、requires_login_for_full=false，来源URL各不相同。
- records.json、records.csv及run.json已存在。与此前两条登录前摘要区分统计，不把重复试跑结果累计成独立职位数量。

## 结题判断

当前成果已经支持课程设计层面的完整闭环：资料和岗位输入、课程学习、练习或文本面试、结果反馈、人工修正、记录保存及回查。按既定范围收尾，无需继续增加语音、视频、OCR或量化功能。源码、真实数据、测试与实际运行记录共同支撑报告结论；最终PPT、个人日志和按课程要求提供的模型使用材料另行归档。


## 今晚记录的仓库归档

最新完整演示库已更新，记录数量与还原结果见 [快照核查记录](evening_records_20261230.json)。采集原始导出已归档：[小红书面经](crawler_runs_20261230/xiaohongshu/records.json)、[智联招聘JD](crawler_runs_20261230/zhaopin/records.json)。
