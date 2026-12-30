"""通过 Qt 面试页验证岗位切换和定向练习，使用临时库和离线题库。"""
from time import monotonic

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from xuntu.application_service import ApplicationService
from xuntu.config import Settings
from xuntu.pages.interview import InterviewPage


@pytest.mark.parametrize('entry,description,expected', [
    ('sidebar', '熟悉 SQL、JOIN 和索引', {'sql.ownership', 'sql.join', 'sql.index'}),
    ('job', '熟悉 SVM 和 SQL', {'ml.svm', 'sql.ownership'}),
])
def test_switch_job_after_targeted_interview(tmp_path, entry, description, expected):
    app = QApplication.instance() or QApplication([])
    service = ApplicationService(tmp_path / 'jobs.sqlite3', demo=True, settings=Settings())
    service.login('student', 'Demo12345!')
    service.analyze_job('算法实习生', '熟悉 SVM 和模型评估')
    page = InterviewPage(service)

    def start():
        page.start_button.click()
        deadline = monotonic() + 10
        while page.task.busy:
            assert monotonic() < deadline
            app.processEvents()
            QTest.qWait(10)
        assert page.active, page.setup_feedback.text()
        return {p['id'] for p in page.session['job_context']['knowledge_points']}

    try:
        page.refresh({'new': True, 'point_id': 'ml.svm'})
        if entry == 'job':
            assert start() == {'ml.svm'}
            page.report_ready(service.finish_interview(service.advance_interview(page.session, '不会')))
        job = service.analyze_job('研发工程师', description)
        page.refresh(None if entry == 'sidebar' else {'job_id': job['id'], 'mode': 'job'})
        assert page.stack.currentIndex() == 0
        assert page.start_button.isEnabled(), page.focus_detail.text()
        assert start() == expected
        assert page.session['job_id'] == job['id']
        assert page.session['question_meta'][0]['knowledge_point_id'] in expected
    finally:
        page.reset()
        page.close()
