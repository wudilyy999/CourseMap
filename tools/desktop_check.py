"""通过真实窗口控件重放学习流程，输出临时用户截图。不得使用正式数据库。"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QApplication, QFileDialog, QDialog, QLineEdit, QComboBox, QDialogButtonBox
from PySide6.QtTest import QTest
ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
from xuntu.application_service import ApplicationService
from xuntu.config import Settings
from xuntu.main_window import MainWindow


def check(destination):
    app = QApplication.instance() or QApplication([])
    app.setStyle('Fusion')
    destination.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as temp:
        db = Path(temp) / 'gui.sqlite3'
        service = ApplicationService(db, settings=Settings())
        assert service.mode == 'real' and not service.demo
        window = MainWindow(service)
        window.resize(1300, 840)
        window.show()

        def wait():
            deadline = monotonic() + 20
            while True:
                app.processEvents()
                QTest.qWait(35)
                if not any(getattr(page, 'task', None) and page.task.busy for page in window.pages.values()):
                    return
                assert monotonic() < deadline, '异步任务超时'

        def shot(name):
            wait()
            assert window.grab().save(str(destination / f'{name}.png'))
            print(name, 'OK', flush=True)

        shot('01_login')
        auth = window.auth
        assert not auth.username.text() and not auth.password.text()
        auth.tabs.setCurrentIndex(1)
        auth.reg_username.setText('learner')
        auth.reg_password.setText('Course2026!')
        auth.reg_confirmation.setText('Course2026!')
        auth.register()
        auth.password.setText('Course2026!')
        auth.login()
        assert window.current_page == 'dashboard' and window.nav['admin'].isHidden()
        window.nav['job'].click()
        job = window.pages['job']
        job.title.setText('机器学习实习生')
        job.description.setPlainText('岗位职责：训练分类模型，分析验证集上的误差。\n任职要求：熟悉支持向量机 SVM 和交叉验证。\n加分项：掌握 Python 和 Pandas。')
        job.analyze_button.click()
        wait()
        assert job.to_learning.isEnabled() and 'SVM' in job.result.toPlainText(), job.status.text()
        shot('02_job')
        # 自动操作复核对话框只验证功能，不能作为真实人工复核签名。
        def confirm_review():
            dialog = app.activeModalWidget()
            if isinstance(dialog, QDialog):
                points, levels = dialog.findChildren(QComboBox)
                points.setCurrentIndex(points.findData('python.collections'))
                levels.setCurrentIndex(levels.findData('preferred'))
                dialog.findChild(QLineEdit).setText('自动复测：原文把 Python 列为加分项。')
                dialog.grab().save(str(destination / '02b_review.png'))
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        QTimer.singleShot(150, confirm_review)
        job.review_button.click()
        wait()
        assert service.job['review_history'][-1]['point_id'] == 'python.collections'
        print('02b_review OK / automated form, not independent human approval')
        job.to_learning.click()
        learning = window.pages['learning']
        pick = learning.point_selector
        pick.setCurrentIndex(pick.findData('ml.svm'))
        wait()
        assert learning.selected == 'ml' and learning.generate.isEnabled()
        learning.retrieve.click()
        wait()
        assert 'ml.pdf' in learning.materials_browser.toPlainText()
        shot('03_sources')
        ref = learning.originals['coursemap:page-1']
        learning.materials_browser.anchorClicked.emit(QUrl('coursemap:page-1'))
        wait()
        assert learning.tabs.currentIndex() == 0 and learning.content.document is not None
        assert learning.chapter['source_key'] == ref['source_key']
        assert learning.content.page.value() == ref['page_number']
        shot('03b_original')
        learning.tabs.setCurrentIndex(1)
        print('03b_original OK / embedded PDF')
        learning.generate.click()
        wait()
        lecture = learning.lecture.toPlainText()
        assert 'ml.pdf' in lecture, learning.feedback.text()
        shot('04_lecture')
        learning.tabs.setCurrentIndex(learning.qa_index)
        wait()
        for question in ['什么是支持向量？', '能举个例子吗？']:
            learning.question.setPlainText(question)
            learning.ask_button.click()
            wait()
        assert len(learning.turns) == 2 and all('ml.pdf' in t['answer'] for t in learning.turns), learning.turns
        shot('05_qa')
        pick.setCurrentIndex(pick.findData('ml.overfit'))
        wait()
        assert pick.currentData() == 'ml.overfit' and 'ml.pdf' not in learning.qa_browser.toPlainText()
        pick.setCurrentIndex(pick.findData('ml.svm'))
        wait()
        assert pick.currentData() == 'ml.svm' and '支持向量' in learning.qa_browser.toPlainText()
        learning.tabs.setCurrentIndex(1)
        wait()  # 讲义页激活后才异步补齐原页预览。
        assert learning.lecture.toPlainText() == lecture
        learning.complete.click()
        wait()
        window.nav['interview'].click()
        interview = window.pages['interview']
        interview.count.setCurrentText('3')
        interview.start_button.click()
        wait()
        assert interview.active
        for i, answer in enumerate(['我只知道它能区分两类数据。', '用一个超平面划分两类，找到最大间隔。', '还不确定，想回到课件复习。']):
            interview.answer.setPlainText(answer)
            if i == 1:
                shot('06_interview')
            interview.submit_button.click()
            wait()
        assert not interview.active and interview.last_result['weak_points'], interview.feedback.text()
        assert len(interview.last_result['answers']) == 3
        shot('07_feedback')
        target = interview.weak_selector.currentData()
        interview.review_button.click()
        wait()
        assert window.current_page == 'learning' and pick.currentData() == target
        learning.retrieve.click()
        shot('08_review')
        window.back.click()
        wait()
        assert window.current_page == 'interview' and interview.stack.currentIndex()==2
        window.nav['history'].click()
        shot('09_history')
        window.nav['dashboard'].click()
        shot('10_dashboard')
        window.nav['settings'].click()
        export = Path(temp) / 'export.md'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(export), 'Markdown')):
            window.pages['settings'].export_button.click()
            wait()
        assert export.is_file() and '支持向量' in export.read_text(encoding='utf-8')
        assert '个人复核记录' in export.read_text(encoding='utf-8')
        window.logout()
        window.close()
        wait()
        reopened = ApplicationService(db, settings=Settings())
        reopened.login('learner','Course2026!')
        assert len(reopened.qa_history('ml','ml.svm')) == 2
        assert reopened.own_interviews()[0]['report']
        # 模拟进程中断：重建窗口，从历史详情继续此前已提交一题的场次。
        partial = reopened.advance_interview(reopened.start_interview('基础', 2), '暂时不会')
        again = ApplicationService(db, settings=Settings())
        again.login('learner', 'Course2026!')
        resumed = MainWindow(again)
        resumed.on_login()
        resumed.navigate('history', {'tab': 'interview'})
        resumed.pages['history'].show_detail(partial, 'interview')
        app.processEvents()
        from PySide6.QtWidgets import QPushButton
        action = next(b for b in resumed.pages['history'].findChildren(QPushButton) if b.text()=='继续本场面试')
        action.click()
        page = resumed.pages['interview']
        assert page.active and page.session['answers'] == ['暂时不会']
        page.answer.setPlainText('第二题的回答。')
        page.submit_button.click()
        deadline = monotonic() + 15
        while page.task.busy:
            QTest.qWait(25)
            assert monotonic() < deadline
        assert page.last_result['answers'] == ['暂时不会', '第二题的回答。']
        resumed.close()
        print('PASS: resumed interrupted two-turn interview from history in a new window')
        print('PASS: real Qt controls / SVM / evidence / QA / three turns / feedback / return / export / restart')


if __name__ == '__main__':
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'artifacts/desktop')
