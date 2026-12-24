"""个人学习导出只读取已作答快照中的公开证据。"""
from xuntu import coach_store
from xuntu.application_service import ApplicationService
from xuntu.config import Settings
from xuntu.integration import mock_bundle
from xuntu.maintenance import backup_database, export_learning, restore_database


def test_answered_evidence_only_and_no_private_extensions(tmp_path):
    service = ApplicationService(tmp_path / '工作.db', demo=True, settings=Settings(), modules=mock_bundle(delay=0))
    service.login('admin', 'Admin12345!')
    job = service.analyze_job('数据分析', 'SQL')['id']
    answered = {'title': '转化率', 'question': '如何去重？', 'answer': '按用户去重', 'status': 'partial',
                'lesson': '按注册用户计数', 'reference': 'https://example.invalid/evidence',
                'pack': '题包-2026', 'rubric_version': '量表-2.0', 'appeals': ['第一次复核', '第二次复核'],
                'draft': '私有历史草稿', 'agent': {'mode': '本地', 'suggestion': '写出分母', 'trace': ['核对课件'],
                'details': {'course': '连接课件第2页', 'lab': '反例\n```\n两笔支付', 'sources': '公开问法',
                            'history': '私有工具返回', 'raw': '私有原始结果'}, 'prompt': '私有提示词'}}
    skipped = {'stage': 'transfer', 'status': 'uncertain', 'answer': '  ', 'due': '2026-12-25',
               'question': '未公布题面', 'lesson': '未公布纠错卡', 'appeals': ['未公布复核'],
               'agent': {'suggestion': '未公布建议', 'details': {'lab': '未公布反例'}}}
    legacy = {'answer': '旧版作答', 'rubric_version': {'draft': '私有扩展'}, 'appeals': '私有非列表',
              'agent': {'details': {'course': {'draft': '私有嵌套'}}}}
    state = {'history': [answered, skipped, legacy], 'role': {'draft': '私有计划'},
             'session': {'draft': '私有正在作答', 'queue': [{'question': '未公布队列'}]},
             'recommendation': {'details': {'course': '未公布推荐'}}}
    coach_store.save(service, job, state)
    backup = backup_database(service, tmp_path / '备份.db')
    coach_store.clear(service, job)
    restore_database(service, backup)
    service.login('admin', 'Admin12345!')
    assert coach_store.load(service, job) == state
    text = export_learning(service, tmp_path / '个人.md').read_text(encoding='utf-8')
    for value in ('按注册用户计数', 'https://example.invalid/evidence', '题包-2026', '量表-2.0', '连接课件第2页',
                  '反例\n```\n两笔支付', '````text', '公开问法', '旧版作答', '未作答', '2026-12-25'):
        assert value in text
    assert text.index('第一次复核') < text.index('第二次复核')
    assert '私有' not in text and '未公布' not in text
    service.login('student', 'Demo12345!')
    other = export_learning(service, tmp_path / '其他账号.md').read_text(encoding='utf-8')
    assert '第一次复核' not in other and '连接课件第2页' not in other
