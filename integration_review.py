"""启动真实 Qt 窗口，用五个接口替身验证跨页流程、重试和复习定位。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import traceback

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from xuntu.application_service import ApplicationService
from xuntu.integration import mock_bundle
from xuntu.main_window import MainWindow


def main():
    app = QApplication([])
    app.setStyle('Fusion')
    app.setQuitOnLastWindowClosed(False)
    output = Path(__file__).parent / 'artifacts' / 'integration'
    output.mkdir(parents=True, exist_ok=True)
    results = {'platform': app.platformName(), 'checks': [], 'screenshots': []}
    failures = []
    with TemporaryDirectory(prefix='xuntu_interface_review_') as directory:
        bundle = mock_bundle(delay=0.25)
        service = ApplicationService(Path(directory) / 'test.sqlite3', demo=True, modules=bundle)
        window = MainWindow(service)
        window.show()

        def wait():
            deadline = time.monotonic() + 15
            while any(getattr(p, 'task', None) and p.task.busy for p in window.pages.values()):
                assert time.monotonic() < deadline, '后台任务超时'
                QTest.qWait(20)
            app.processEvents()

        def capture(name):
            app.processEvents()
            QTest.qWait(60)
            assert window.grab().save(str(output / f'{name}.png'))
            results['screenshots'].append(name + '.png')

        def run():
            try:
                window.auth.login()
                window.navigate('job')
                job = window.pages['job']
                job.fill_sample()
                job.analyze_button.click()
                assert job.task.busy and not job.analyze_button.isEnabled()
                wait()
                assert len(service.job['knowledge_points']) == 3
                capture('01_job_shared_analysis')
                job_id = service.job['id']
                job.to_learning.click()
                learning = window.pages['learning']
                assert learning.context[1] == job_id and learning.point_selector.count() == 3
                learning.point_selector.setCurrentIndex(1)
                assert learning.selected == 'sql'
                learning.retrieve.click()
                wait()
                assert 'SQL' in learning.materials_browser.toPlainText()
                capture('02_rag_materials')
                learning.generate.click()
                wait()
                assert '模拟讲义' in learning.lecture.toPlainText()
                assert 'SQL' in learning.lecture.toPlainText()
                capture('03_generated_lecture')
                results['checks'].append('岗位结果共享到知识点、RAG 检索与讲义生成')
                # 无资料是正常空结果，不触发生成。
                bundle.retriever.faults['search'] = 'empty'
                learning.retrieve.click()
                wait()
                assert '没有匹配资料' in learning.feedback.text()
                capture('04_empty_retrieval')
                learning.generate.click()
                wait()
                assert 'NO_MATERIALS' in learning.feedback.text()
                assert learning.generate.isEnabled()
                bundle.retriever.faults.clear()
                window.navigate('job')
                job.to_interview.click()
                interview = window.pages['interview']
                assert job_id in service.job['id']
                interview.start()
                wait()
                assert interview.session['job_id'] == job_id
                # next_turn 失败保留草稿，修复后只提交一次。
                bundle.interview.faults['next_turn'] = 'failure'
                interview.answer.setPlainText('先校验输入，再捕获具体异常，并记录安全的错误提示。')
                interview.submit()
                wait()
                assert 'REQUEST_FAILED' in interview.feedback.text()
                assert interview.answer.toPlainText() and not interview.session['answers']
                bundle.interview.faults.clear()
                interview.submit()
                wait()
                assert len(interview.session['answers']) == 1
                capture('05_interview_next_turn')
                interview.answer.setPlainText('使用会话中的用户标识查询，并校验记录归属。')
                interview.submit()
                wait()
                bundle.evaluator.faults['evaluate'] = 'failure'
                interview.answer.setPlainText('把模型调用移入后台线程，设置超时并显示错误。')
                interview.submit()
                wait()
                assert 'REQUEST_FAILED' in interview.feedback.text()
                assert len(service.get_interview_record(interview.session['id'])['answers']) == 3
                assert interview.submit_button.isEnabled()
                capture('06_evaluation_retry')
                bundle.evaluator.faults.clear()
                interview.submit()
                wait()
                assert interview.stack.currentIndex() == 2
                assert interview.weak_selector.count() == 2
                capture('07_evaluation_knowledge_points')
                interview.weak_selector.setCurrentIndex(1)
                interview.review_button.click()
                assert window.current_page == 'learning'
                assert learning.point_selector.currentData() == 'sql.ownership'
                assert learning.selected == 'sql' and learning.context[1] == job_id
                assert 'SQL' in learning.review_banner.text()
                capture('08_review_exact_knowledge_point')
                results['checks'].append('逐轮问答、评价重试及 SQL 知识点复习定位')
                results['checks'].append('空检索、下一轮请求失败、评价失败恢复')
                results['called_interfaces'] = sorted({name for name, _ in bundle.analyzer.calls})
                assert len(results['called_interfaces']) == 5
                # 真正的 GUI 主线程在慢接口执行时依然处理计时事件。
                window.navigate('job')
                bundle.analyzer.faults['analyze_jd'] = 'invalid'
                job.analyze_button.click()
                wait()
                assert 'INVALID_RESPONSE' in job.status.text()
                assert service.job['id'] == job_id
                assert job.analyze_button.isEnabled()
                capture('09_invalid_response')
                results['checks'].append('格式错误未覆盖已保存岗位结果')
                bundle.analyzer.faults.clear()
                window.navigate('learning')
                learning.courses.setCurrentRow(0)
                learning.generate.click()
                window.logout()
                wait()
                assert service.current_user is None and window.root_stack.currentIndex() == 0
                results['checks'].append('退出登录使后台结果失效，不回写其他账号')
                results['status'] = 'passed'
            except Exception:
                failures.append(traceback.format_exc())
                results['status'] = 'failed'
                results['error'] = failures[-1]
            finally:
                wait()
                window.pages['interview'].reset()
                window.close()
                (output / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
                app.quit()
        QTimer.singleShot(200, run)
        app.exec()
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
