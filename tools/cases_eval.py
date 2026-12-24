"""重放自编场景开发探针：python tools/cases_eval.py [--write]。不是独立盲评。"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from xuntu.engine.cases import diagnose, experiment, load_cases

# 人写的完整回答、关键结论说反、独立情境的回答。不要从量表正则自动合成回答。
PAIRS = {
    'conversion': (
        '没付钱的人也要算在分母里，付了好几笔也只记一个人，注册那刻算，满七天就不算了。',
        '用 LEFT JOIN 保留全部用户，在 WHERE 里筛已支付订单，COUNT(订单号) 就是付费人数。',
        '每班全体学生作分母，按学号取首次提交，从发布开始算，满48小时就不算。'),
    'fanout': (
        '两边明细会组合成多行，重复累计。两张明细分别按订单号汇总，再从订单表左连接。',
        '会重复，所以按金额去重就行，最后左连接。',
        '行李和餐食会交叉重复，先分别按航班求和，航班表左连两个结果。'),
    'versions': (
        '按商品编码分组，按生效时间和修订号升序排序，取末行。',
        '按商品编码去重，直接按到达顺序选最后一条，不看生效时间。',
        '按报名号分组，按发布时间升序，同一时间选批次号最大的。'),
    'missing': (
        '坏值转成缺失，保留真正的零，用有效个数做分母，同时报缺失率。',
        '未知填零，分母用总行数，报告缺失率。',
        '缺测标为缺失，只统计有成绩学生的均值，说明缺测集中在受伤学生，存在偏差。'),
    'weighted': (
        '总成功数除以总人数，分母不同不能简单平均。用固定权重重算排查流量转移。',
        '样本量不同也可以简单平均，权重不影响结果。',
        '按参考人次加权，各院人数不等，低通过率学院占比上升就可能反转，固定构成验证。'),
    'ordered': (
        '按用户 ID 用集合判重，没见过才追加到列表，保持原来的顺序。',
        '按用户ID，直接 list(set(ids))，集合可以保序。',
        '拿曲目编号查 seen，没见过就加入集合并追加到列表，保持原序。'),
    'retention': (
        '按首次使用日分组，以首日人数为分母，次日回访按人去重，今天新增的先标待观察。',
        '按首次使用日分组，但分子用次日全部活跃，今天没满一天就记为零。',
        '按首次借阅日分组，找下一自然日再借的读者去重，没到闭馆的队列待观察。'),
    'trend': (
        '画折线图，没数据处断开，横轴标小时，纵轴注明单位毫秒。',
        '用折线图，缺报直接补零，纵轴写单位。',
        '按天画折线，坏掉那天留空，纵轴标摄氏度。'),
    'idempotency': (
        '固定订阅地址 PUT 设为开启，重复请求结果一样，状态码不必相同。',
        'PUT 设为开启，重复效果相同，但状态码必须相同才幂等。',
        '对这本书的书签地址 PUT 页码，重发两次页码不变，响应可以不同。'),
    'retry': (
        '先查询原请求状态，支持幂等键才重发，按剩余预算设置超时，有限次指数退避加抖动。',
        '超时说明没执行，直接重发，设置总预算并指数退避。',
        '先查是否送达，复用幂等键，按总截止时间算余量，随机退避且限制次数。'),
    'stock': (
        '同一事务里条件更新，余量>0才扣，影响一行才出票，写票失败回滚。',
        '先查库存再无条件扣减，检查影响行数，失败回滚。',
        '原子扣减设备余量，检查 rowcount 等于一再写预约，失败就回滚。'),
    'index': (
        '先固定用户再按时间范围扫描，用 EXPLAIN 看计划，代价是额外空间和写入维护。',
        '先放范围列再放等值列，用 EXPLAIN 查看，建索引没有成本。',
        '作者编号在前，出版年份在后，看执行计划，还要考虑写入成本。'),
    'ownership': (
        '从登录会话取当前用户，在 WHERE 限制记录号和 owner_id，使用占位符绑定值。',
        '使用客户端传的用户ID，查询匹配 owner_id 并做参数绑定。',
        '从 session 取身份，更新时同时校验所有者和收藏夹号，用参数化查询。'),
    'concurrency': (
        '非阻塞客户端 await，用 gather 并发执行，用信号量限制在途请求数。',
        '在协程里直接 time.sleep 就能让出执行权，用 gather 配合信号量。',
        'await 非阻塞读取，创建多个协程任务，用固定数量的消费者控制并发。'),
    'stream': (
        '用 yield 逐条返回，next 从暂停点继续，一遍遍历同时统计两项。',
        '用 yield 逐条返回，next 每次从头开始，一次遍历就好。',
        '用 yield 返回异常行，保存当前位置，接着往下读，同时记录首条并累加计数。'),
    'exceptions': (
        'int 转换捕获 ValueError，成功后检查范围，其他异常继续上抛。',
        '检查范围，但转换只处理 TypeError，其他异常上抛。',
        '非数字捕获 ValueError，负数拒绝，下游异常交给上层。'),
    'threshold': (
        '门槛低了能放行更多，漏检可能减少，但误推可能增加。验证集调门槛，再拿独立测试集核对。',
        '降低阈值后召回提高，误报一定减少，在开发集选阈值。',
        '调低线会减少漏报，但误报也可能变多。用验证集选报警线，再用独立测试批次复核。'),
    'metrics': (
        '精确率=TP/(TP+FP)，召回率=TP/(TP+FN)，怕漏报就优先召回。',
        '精确率=TP/(TP+FN)，召回率=TP/(TP+FP)，漏报贵时看召回。',
        '查准率看标记的邮件中有多少广告，查全率看真实广告中抓到多少，怕误拦就优先查准。'),
    'leakage': (
        '先划分数据，只在训练折拟合，验证集只 transform，不能用所有样本求均值。',
        '先用全量数据拟合再划分，验证集只 transform，所以没有泄漏。',
        '先切分，只用训练集算中位数，评估集复用相同中位数。'),
    'group_split': (
        '随机会高估分数，按读者ID分组，检查各折的训练与验证ID交集为空。',
        '随机拆行就够，按样本行分组，两边没有重复行就行。',
        '防止同源泄漏，按说话人分组，逐折确认两边说话人没有交集。'),
    'overfit': (
        '训练好新样本差是过拟合迹象，限制树深，用交叉验证选参数。',
        '这是欠拟合，应该增加深度，用验证集选。',
        '明显过拟合，降低阶数，根据验证误差选择，再拿独立测试集看表现。'),
    'temporal': (
        '只用预测时可见特征，按时间划分，过去训练未来验证，剔除未成熟标签。',
        '用预测时可见信息，但直接随机打散，等标签成熟。',
        '去掉补录考勤，按时间滚动验证，训练只纳入标签完整的历史学期。'),
    'svm': (
        '允许部分点进入间隔带，C越大惩罚越重，按交叉验证结果选值。',
        '允许错分，C越大惩罚越小，用验证集选。',
        '可以让少量点越过边界，减小C更宽容，以交叉验证为准。'),
    'gradient': (
        '沿负梯度走，梯度为负就增大参数。步长大可能发散，对比更新前后损失。',
        '梯度为负就减小参数，学习率太大会发散，比较损失。',
        '导数为正时偏置减小，步长太大可能振荡，看损失曲线。'),
}

EXTRA = [
    ('conversion', 'partial', '支付条件放在 ON，保留所有注册用户。'),
    ('conversion', 'partial', '同一个人买几次都只算一个。'),
    ('conversion', 'uncertain', 'LEFT JOIN、COUNT、WHERE、DISTINCT，是这么用吗？'),
    ('conversion', 'uncertain', 'SQL、分母、去重、时间窗。'),
    ('conversion', 'pass', '按渠道从每个注册用户出发，用 EXISTS 判断有无支付，区间为 [注册, 注册+7天)。'),
    ('conversion', 'incorrect', '全部注册用户做分母，付费用户去重，满7天也计入。'),
    ('conversion', 'incorrect', '保留全部用户，按支付用户去重，支付时间 >= 注册时间且 <= 注册时间+7天。'),
    ('conversion', 'incorrect', '全体注册用户作分母，不用按用户去重，左闭右开。'),
    ('threshold', 'partial', '少拦一些就可能放进更多无关回答，误推风险变大。'),
    ('threshold', 'uncertain', '召回率、误报率、阈值。'),
    ('stock', 'partial', '写入失败就回滚。'),
    ('idempotency', 'uncertain', '我还不清楚。'),
]


def evaluate():
    cards = load_cases(ROOT)
    bank = {c['id']: c for c in cards}
    assert bank.keys() == PAIRS.keys()
    rows = []
    for cid, answers in PAIRS.items():
        for kind, expected, answer in zip(('完整', '说反', '复测'), ('pass', 'incorrect', 'pass'), answers):
            rows.append((cid, kind, expected, answer))
    rows.extend((cid, '补充', expected, answer) for cid, expected, answer in EXTRA)
    results = []
    for cid, kind, expected, answer in rows:
        result = diagnose(bank[cid], answer, transfer=kind == '复测')
        results.append(dict(id=cid, group=kind, answer=answer, expected=expected, actual=result['status'],
                            missing=[d['name'] for d in result['details'] if d['status'] == 'missing'],
                            mistakes=result['mistakes']))
    counts = {}
    for key in ('全部', '完整', '说反', '复测', '补充'):
        group = [r for r in results if key in ('全部', r['group'])]
        counts[key] = dict(match=sum(r['actual'] == r['expected'] for r in group), total=len(group),
                           uncertain=sum(r['actual'] == 'uncertain' for r in group),
                           wrong_pass=sum(r['actual'] == 'pass' and r['expected'] == 'incorrect' for r in group))
    return dict(scope='自编开发回归；题目、作答及预期均由开发者编写。无独立双人评分，未验证盲评一致率和真实迁移率。',
                sha256={f: sha256((ROOT / f).read_bytes()).hexdigest() for f in
                        ('resources/cases.json', 'xuntu/engine/cases.py', 'tools/cases_eval.py')},
                roles=dict(Counter(c['role'] for c in cards)), questions=sum(len(c['questions']) for c in cards),
                followups=sum(len(c['followups']) for c in cards), transfers=len({c['transfer'] for c in cards}),
                experiments={c['id']: text for c in cards if (text := experiment(c))}, counts=counts,
                failures=[i for i, row in enumerate(results, 1) if row['actual'] != row['expected']], results=results)


if __name__ == '__main__':
    report = evaluate()
    if '--write' in sys.argv:
        (ROOT / 'evidence/cases_v2.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(report['counts'])
    for index in report['failures']:
        print(index, report['results'][index-1])
