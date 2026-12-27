"""一条离线闭环 smoke：合成输入、真实业务和 Qt 控件；不联网、不安装、不读个人库。

运行：python tools/loop_smoke.py --output artifacts/final-validation
输出含步骤预期/实际、有限检索样本、截图、导出和临时账号数据库。
模型异常使用明确标注的替身；不把替身响应或自动化修订当成真人/真实 LLM 证据。
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter
import traceback
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pymupdf

from xuntu.application_service import ApplicationService
from xuntu.config import Settings, enable_logging
from xuntu.engine.cloud import CloudLearning, CloudTutor
from xuntu.engine.learning import LearningGenerator
from xuntu.engine.provider import LocalModel
from xuntu.engine.retrieval import load_courses, _materials, select_chunks
from xuntu.main_window import MainWindow
from xuntu.maintenance import backup_database, restore_database, export_learning


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    handler = enable_logging(output)
    report = {'started_utc': datetime.now(timezone.utc).isoformat(), 'python': platform.python_version(),
              'platform': platform.platform(), 'conditions': 'offline; no GTE; bundled 5 documents; synthetic JD/answers; Qt offscreen',
              'live_llm_called': False, 'steps': [], 'human_feedback': '待真实用户填写；本脚本不产生用户反馈或组员贡献'}
    app = QApplication.instance() or QApplication([])
    settings = Settings(course_root=str(ROOT / 'resources/courses'), training_file=str(ROOT / 'resources/train.json'))
    service = ApplicationService(output / 'smoke.sqlite3', settings=settings, config_path=output / 'config.json')
    window = None

    def step(name, expected, operation):
        start = perf_counter()
        row = {'name': name, 'expected': expected}
        report['steps'].append(row)
        try:
            row['actual'] = operation()
            row['status'] = 'PASS'
            print('PASS', name, flush=True)
        except Exception as exc:
            row.update(status='FAIL', actual=f'{type(exc).__name__}: {exc}', traceback=traceback.format_exc())
            raise
        finally:
            row['duration_ms'] = round(1000 * (perf_counter() - start), 3)

    def wait():
        deadline = perf_counter() + 25
        while any(getattr(p, 'task', None) and p.task.busy for p in window.pages.values()):
            app.processEvents()
            QTest.qWait(15)
            if perf_counter() > deadline:
                raise AssertionError('Qt 后台任务未在 smoke 预算内结束')
        app.processEvents()

    def shot(name):
        window.statusBar().showMessage('SMOKE：真实离线引擎 + 合成输入；自动化操作，非用户反馈；未调用云端模型')
        app.processEvents()
        path = output / f'{name}.png'
        assert window.grab().save(str(path))
        return path.name

    try:
        def accounts():
            service.bootstrap_admin('smoke_admin', 'SmokeAdmin2026!')
            service.register('smoke_student', 'SmokePass2026!', 'SmokePass2026!')
            service.login('smoke_student', 'SmokePass2026!')
            service.change_password('SmokePass2026!', 'SmokeChanged2026!', 'SmokeChanged2026!')
            service.login('smoke_student', 'SmokeChanged2026!')
            try:
                service.analyze_job('', '')
            except ValueError:
                pass
            else:
                raise AssertionError('空 JD 未被拒绝')
            return '注册、登录、改密、重新登录成功；空 JD 被拒绝'
        step('账号与输入', '注册/改密有效；空 JD 不创建岗位', accounts)
        window = MainWindow(service)
        window.resize(1360, 1000)
        window.show()
        window.on_login()
        jd = '岗位职责：维护 Python 学习记录。任职要求：熟悉 Python 列表、元组和 SQL LEFT JOIN。'
        jobpage = window.pages['job']

        def job_flow():
            window.navigate('job')
            jobpage.title.setText('Python 数据开发实习')
            jobpage.description.setPlainText(jd)
            jobpage.analyze_button.click()
            wait()
            assert service.job and {'python.collections', 'sql.join'} <= {p['id'] for p in service.job['knowledge_points']}
            neutral = service.gateway.analyze('Python 数据开发实习', jd)
            biased = service.gateway.analyze('Python 数据开发实习', jd + ' 男性优先，年龄 35 岁以下。')
            signature = lambda r: [(p['id'], p['requirement_level']) for p in r['knowledge_points']]
            assert signature(neutral) == signature(biased) and biased['bias_notice']
            (output / 'jd-analysis.json').write_text(json.dumps({'input': jd, 'actual': service.job,
                'bias_probe': {'neutral': signature(neutral), 'biased': signature(biased), 'notice': biased['bias_notice']}}, ensure_ascii=False, indent=2), encoding='utf-8')
            return {'points': signature(service.job), 'screenshot': shot('01_job')}
        step('JD → 知识点与偏见处置', '界面建立岗位；非技术人口条件不改变知识排序', job_flow)

        def learning():
            window.navigate('learning', {'knowledge_point_id': 'python.collections', 'course_id': 'python'})
            page = window.pages['learning']
            page.scope.setCurrentIndex(page.scope.findData('all'))
            page.question.setPlainText('list 和 tuple 有什么区别？')
            page.retrieve.click()
            wait()
            assert 'python.pdf' in page.materials_browser.toPlainText() and '片段' in page.materials_browser.toPlainText()
            shot('02_retrieval')
            page.ask_button.click()
            wait()
            turns = service.qa_history('python', 'python.collections')
            assert turns and 'python.pdf' in turns[-1]['answer'] and '元组' in turns[-1]['answer']
            page.question.setPlainText('能再解释一下吗？')
            page.ask_button.click()
            wait()
            turns = service.qa_history('python', 'python.collections')
            assert len(turns) == 2 and 'python.pdf' in turns[-1]['answer']
            (output / 'qa.json').write_text(json.dumps(turns, ensure_ascii=False, indent=2), encoding='utf-8')
            return {'turns': len(turns), 'screenshot': shot('03_learning')}
        step('有来源 RAG 学习', 'list/tuple 有原页与块证据，问答持久化', learning)

        def interview(answer):
            window.navigate('interview', {'new': True, 'point_id': 'sql.join'})
            page = window.pages['interview']
            page.count.setCurrentText('1')
            page.start_button.click()
            wait()
            page.answer.insertPlainText(answer)
            assert page.answer.toPlainText() == answer
            page.save_draft()
            assert service.interview_draft(page.session['id']) == answer
            page.submit_button.click()
            wait()
            record = service.get_interview_record(page.session['id'])
            assert record['answers'][-1] == answer, '控件/提交/数据库文本不一致'
            return record
        bad = step('文本面试与输入回读', '错误回答原样存档，形成薄弱项', lambda: interview('不会。'))
        # step 的结果另存于 report，避免把真实数据误当预置分数。
        bad = report['steps'][-1]['actual']
        assert bad['evaluation']['score'] == 0
        from xuntu.coach import Coach
        coach_view = Coach(service).view(service.job['id'], role='data')
        report['ordinary_to_coach'] = [{'case_id': p['case_id'], 'reason': p['reason']} for p in coach_view['plan']]
        assert any('统一档案' in p['reason'] for p in coach_view['plan']), '普通面试反馈未进入备考计划'
        service.generate_lecture('sql', 'sql.join')
        correct = '以 users 为左表，LEFT JOIN learning l ON users.id = l.user_id，按用户主键 GROUP BY users.id；用 COUNT(l.id) 统计非空记录，没有匹配时为 0，不能用 COUNT(*)。'
        step('复习 → 再练 → 状态更新', '完整正确样例原样提交，量表 100；独立复测前不算已巩固', lambda: interview(correct))
        good = report['steps'][-1]['actual']
        assert good['evaluation']['score'] == 100
        overview = service.learning_overview()
        assert next(p for p in overview['points'] if p['id'] == 'sql.join')['state'] == '待复测'
        shot('04_interview')
        report['input_integrity'] = {'receipt': service.input_receipt(correct),
            'widget_equals_submission_equals_database': True, 'method': 'Qt insertPlainText；未验证外部自动输入工具/系统输入法'}

        def review():
            row = next(r for r in service.review_records() if r['kind'] == '课件问答')
            before = service.review_record(row['id'])
            marker = '自动 smoke 合成操作，不代表真人核验；依据 python.pdf 第 1 页。'
            service.review_action(row['id'], '独立核验', note=marker)
            revised = before['original_text'] + '\n\n复习重点：列表可以修改；元组的位置不能重新赋值。'
            service.review_action(row['id'], '人工修正', revised, marker)
            after = service.review_action(row['id'], '复核', note=marker)
            assert after['original_text'] == before['original_text'] and len(after['steps']) == 3 and after['diff']
            (output / 'review-trace.json').write_text(json.dumps(after, ensure_ascii=False, indent=2), encoding='utf-8')
            window.navigate('progress', {'audit': True})
            page = window.pages['progress']
            page.records.setCurrentIndex(page.records.findData(row['id']))
            shot('05_review')
            page.tabs.setCurrentIndex(1)
            shot('06_progress')
            return '原始建议未覆盖；三个步骤与修正差异已留档。人工真实性仍待真人参与。'
        step('建议 → 独立核验 → 修正 → 复核', '保存原始输出、证据、理由及差异', review)

        def imported():
            service.login('smoke_admin', 'SmokeAdmin2026!')
            folder = output / 'import' / 'sql'
            folder.mkdir(parents=True)
            doc = pymupdf.open()
            doc.new_page().insert_text((45, 70), 'SQL SMOKE_SOURCE: LEFT JOIN keeps unmatched rows.\nThis document is authored by the smoke script.', fontsize=12)
            doc.save(folder / 'smoke-source.pdf')
            doc.close()
            try:
                service.import_courses(folder.parent)
            except ValueError:
                pass
            else:
                raise AssertionError('无授权说明被接受')
            service.import_courses(folder.parent, authorization='本脚本生成的合成教学资料，允许在 smoke 临时库共享。')
            course = next(c for c in service.list_courses() if c['id'] == 'sql')
            material = next(m for m in _materials(course) if m['file_name'] == 'smoke-source.pdf')
            assert service.original_source(material).is_file()
            return {'imported_document': material['file_name'], 'original_verified': True}
        step('资料授权与原件', '缺少授权说明拒绝；自编资料导入后能核对原件', imported)

        def fault_checks():
            material = next(_materials(load_courses(ROOT / 'resources/courses')[0]))
            calls = []
            def response(body, timeout):
                calls.append(body)
                sources = json.loads(body['messages'][1]['content'])['sources']
                sid, source = next(iter(sources.items()))
                text = 'not json' if len(calls) == 1 else json.dumps({'sections': [{'text': '合成响应，仅检查接口流程。', 'source_id': sid, 'quote': source['content'][:40]}]})
                return {'choices': [{'message': {'content': text}}]}
            tutor = CloudTutor(SimpleNamespace(model='SMOKE-STUB-NOT-A-REAL-MODEL', send=response))
            tutor.learning(point={'title': 'Python 数据结构'}, materials=[material], question='list tuple', history=[], timeout=5)
            assert len(calls) == 2 and [o['validation'] for o in tutor.outputs()] == ['rejected', 'accepted']
            trace = tutor.outputs()
            private = {**material, 'imported': True}
            calls.clear()
            try:
                tutor.learning(point={}, materials=[private], question='list', history=[], timeout=5)
            except ValueError:
                pass
            assert not calls, '导入资料未经额外授权外发'
            def timeout(*args):
                raise TimeoutError('SMOKE injected timeout; no network used')
            offline = LearningGenerator()
            wrapper = CloudLearning(offline, CloudTutor(SimpleNamespace(model='SMOKE-TIMEOUT-STUB', send=timeout)))
            result = wrapper.generate(job={'title': '合成 smoke 岗位'}, knowledge_point={'id': 'python.collections', 'title': 'Python 数据结构'}, materials=[material], timeout=5)
            assert result['ai_status'] == 'fallback'
            def disconnected(*args):
                raise OSError('SMOKE injected network unavailable')
            wrapper.tutor.remote.send = disconnected
            assert wrapper.generate(job={'title': '合成 smoke 岗位'}, knowledge_point={'id': 'python.collections', 'title': 'Python 数据结构'},
                                    materials=[material], timeout=5)['ai_status'] == 'fallback'
            with patch.object(LocalModel, 'check', side_effect=ValueError('SMOKE unavailable')):
                unavailable = ApplicationService(output / 'unavailable.sqlite3', settings=Settings(
                    provider='local-api', course_root=settings.course_root, training_file=settings.training_file))
                assert unavailable.mode == 'real' and '回退' in unavailable.gateway.modules.model_status
            return {'json_repair_attempts': 2, 'raw_stub_outputs': trace, 'private_document_requests': 0,
                    'timeout': '离线回退', 'network_unavailable': 'OSError 故障注入后离线回退',
                    'local_model_unavailable': '离线回退', 'transport': '故障注入替身；没有真实模型调用'}
        step('少量模型边界 smoke', '非法 JSON 修复一次；私有导入默认不外发；超时与模型不可用明确回退', fault_checks)

        def persistence():
            # 此刻使用管理员，备份含合成资料原件与新增审计表。
            backup_database(service, output / 'backup.sqlite3')
            restore_database(service, output / 'backup.sqlite3')
            service.login('smoke_student', 'SmokeChanged2026!')
            export_learning(service, output / 'learning-export.md')
            reopened = ApplicationService(output / 'smoke.sqlite3', settings=settings)
            reopened.login('smoke_student', 'SmokeChanged2026!')
            assert reopened.qa_history('python', 'python.collections')
            assert reopened.learning_overview()['attempts']
            service.register('smoke_other', 'SmokeOther2026!', 'SmokeOther2026!')
            service.login('smoke_other', 'SmokeOther2026!')
            for operation in (lambda: service.review_record(report_record_id), lambda: service.get_interview_record(good['id']), service.list_users):
                try:
                    operation()
                except ValueError:
                    continue
                raise AssertionError('账号或权限隔离失败')
            service.login('smoke_student', 'SmokeChanged2026!')
            return '备份恢复、重启读取、个人导出成功；另一账号无法读取答卷、核验记录或用户列表'
        report_record_id = service.review_records()[0]['id'] if service.job else ''
        # 管理员可能尚无岗位；从学生账号取得隔离探针的真实记录 ID。
        service.login('smoke_student', 'SmokeChanged2026!')
        report_record_id = service.review_records()[0]['id']
        service.login('smoke_admin', 'SmokeAdmin2026!')
        step('持久化、导出与权限', '备份恢复后事件与审计仍在；跨账号不可读取', persistence)

        samples = [('list 和 tuple 有什么区别？', 'python.pdf', 1), ('列表和元组有什么区别？', 'python.pdf', 1),
                   ('LEFT JOIN 为什么保留没有记录的用户？', 'sql.pdf', 2), ('支持向量机是什么？', 'ml.pdf', 1),
                   ('如何保留每个编号最新的一条记录？', 'data.pdf', 1), ('quantum_unobtanium 火星工资', None, None)]
        timings, results = [], []
        for query, filename, page in samples:
            started = perf_counter()
            found = service.search_knowledge(query)['materials']
            ms = 1000 * (perf_counter() - started)
            timings.append(ms)
            hit = any(p['file_name'] == filename and p['page_number'] == page for p in found[:3]) if filename else not found
            results.append({'query': query, 'expected': [filename, page], 'actual': [[p['file_name'], p['page_number']] for p in found],
                            'matched': hit, 'duration_ms': round(ms, 3)})
        report['retrieval_smoke'] = {'sample_n': len(results), 'sample_origin': '自编固定 smoke 问题；非独立大规模评测',
            'corpus': '5 份随包课件 16 页 + 1 份脚本自编导入资料 1 页；共 6 份 17 页',
            'positive_n': 5, 'top1_correct': sum(bool(r['actual']) and r['actual'][0] == r['expected'] for r in results if r['expected'][0]),
            'positive_top3_correct': sum(r['matched'] for r in results if r['expected'][0]),
            'negative_n': 1, 'negative_rejected': sum(r['matched'] for r in results if not r['expected'][0]),
            'matched': sum(r['matched'] for r in results), 'median_ms': round(median(timings), 3),
            'max_ms': round(max(timings), 3), 'samples': results}
        report['corpus'] = {'bundled_documents': 5, 'bundled_pages': 16, 'bundled_topics': 16,
                            'processing': '物理页解析 → 页级召回 → 原文偏移块筛选；词法模式，无向量模型',
                            'imported_smoke_documents': 1, 'source_authorization': '随包课件的课程来源说明待组员最终确认；新增文档为脚本自编合成文本'}
        report['passed'] = all(r['status'] == 'PASS' for r in report['steps'])
    except Exception:
        report['passed'] = False
        report['failure'] = traceback.format_exc()
        print(report['failure'], flush=True)
    finally:
        if window:
            window.pages['interview'].reset()
            window.close()
            app.processEvents()
        report['finished_utc'] = datetime.now(timezone.utc).isoformat()
        (output / 'smoke-results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        handler.close()
    print('证据目录：', output, flush=True)
    return 0 if report.get('passed') else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/final-validation')
    args = parser.parse_args()
    raise SystemExit(run(args.output.resolve() / datetime.now().strftime('run-%Y%m%d-%H%M%S')))
