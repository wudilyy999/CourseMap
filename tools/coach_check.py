"""真实 Qt 窗口 + 独立数据库回放。变式只用模拟日期推进，不是学生跨日试验。"""
import argparse
from collections import Counter
from datetime import date, timedelta
import json
import os
from pathlib import Path
import sys
import socket
from threading import Event
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QUrl, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialogButtonBox, QInputDialog,
                               QLineEdit, QMessageBox)

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
from xuntu.application_service import ApplicationService
from xuntu.config import Settings
from xuntu.main_window import MainWindow
from xuntu.engine.agent import DecisionAPI

WRONG = '用 LEFT JOIN 保留全部用户，在 WHERE 里筛已支付订单，COUNT(订单号) 就是付费人数。'
FIX = '以所有注册用户为分母，LEFT JOIN 时在 ON 中筛选支付成功，用 COUNT(DISTINCT o.user_id) 统计去重付费用户数，按注册起7天左闭右开。'
TRANSFER = '分母是全班所有学生，左连接提交表。分子按学生去重，每人只算一次。时间从发布时刻起48小时左闭右开。'


class Tomorrow(date):
    @classmethod
    def today(cls):
        return date.today() + timedelta(days=1)


def run(dest, local=False):
    app = QApplication.instance() or QApplication([])
    app.setStyle('Fusion')
    settings = Settings(provider='local-api', model='qwen2.5:0.5b') if local else Settings()
    report = dict(provider=settings.provider, date=date.today().isoformat(), rounds=[], tasks=[],
                  protocol='真实 Qt 控件，独立临时库。自编输入，日期模拟，不是学生试用。')
    shots = dest / 'screens'
    shots.mkdir(parents=True, exist_ok=True)

    def launch():
        service = ApplicationService(db, settings=settings)
        if not db_prepared:
            service.register('learner', 'Course2026!', 'Course2026!')
        service.login('learner', 'Course2026!')
        window = MainWindow(service)
        window.on_login()
        window.resize(1280, 720)
        window.show()
        window.navigate('coach')
        assert window.current_page == 'coach', window.statusBar().currentMessage()
        return window, window.pages['coach']

    def wait():
        before = monotonic()
        while True:
            QTest.qWait(35)
            if not page.task.busy:
                break
            assert monotonic()-before < 60, '请求未结束'
        return round(monotonic()-before, 3)

    def shot(name):
        wait()
        path = shots / (name + '.png')
        assert window.grab().save(str(path))
        print('截图', name, window.size().toTuple(), flush=True)

    def send(text, status=None):
        page.answer.setPlainText(text)
        before = len(page.view['state']['history'])
        page.submit.click()
        seconds = wait()
        history = page.view['state']['history']
        assert len(history) == before + 1, page.notice.text()
        item = history[-1]
        if status:
            assert item['status'] == status, item['feedback']
        assert not item['agent']['fallback'], item['agent']
        report['tasks'].append({**{k: item[k] for k in ('case_id','stage','status','question','due','feedback','answer')},
                                'agent': item['agent'], 'wall_seconds': seconds})
        return item

    with TemporaryDirectory() as folder:
        db = Path(folder) / 'replay.db'
        db_prepared = False
        window, page = launch()
        db_prepared = True
        page.sample.click()
        wait()
        assert page.view, page.notice.text()
        assert page.view['plan'][0]['case_id'] == 'conversion', page.view['plan']
        report['resources'] = dict(version=page.engine.version, cases=len(page.engine.bank),
                                   sources=dict(Counter(s['kind'] for s in page.engine.sources)))
        page.days.setValue(3)
        page.replan.click()
        shot('11_plan')
        page.recommend.click()
        secs = wait()
        assert page.tabs.currentIndex() == 1 and '切换到离线' not in page.notice.text(), page.notice.text()
        report['recommendation'] = dict(visible=page.notice.text(), wall_seconds=secs)
        page.topic.setCurrentIndex(page.topic.findData('conversion'))
        page.start_button.click()
        assert '7' in page.prompt.toPlainText(), page.notice.text()
        page.answer.setPlainText(WRONG)
        QTest.qWait(580)
        assert page.view['state']['session']['draft'] == WRONG
        shot('12_practice')
        window.navigate('dashboard')
        dashboard = window.pages['dashboard']
        assert '继续' in dashboard.coach.text()
        dashboard.coach.click()
        assert window.current_page == 'coach' and page.answer.toPlainText() == WRONG
        window.close()
        window, page = launch()
        assert page.answer.toPlainText() == WRONG, '重启未恢复草稿'
        item = send(WRONG, 'incorrect')
        assert len(item['mistakes']) == 2 and '1/3' in page.report.toPlainText() and '0/1' in page.report.toPlainText()
        assert '第 2 页' in item['agent']['details']['course']
        shot('13_review')
        page.retry.click()
        assert '追问' in page.prompt.toPlainText(), page.notice.text()
        assert send(FIX, 'pass')['stage'] == 'retry'
        assert not page.review_due.isEnabled()
        with patch('xuntu.coach.date', Tomorrow), patch('xuntu.engine.planning.date', Tomorrow):
            page.refresh()
            page.tabs.setCurrentIndex(2)
            assert page.review_due.isEnabled()
            page.review_due.click()
            assert '48' in page.prompt.toPlainText() and '追问' not in page.prompt.toPlainText()
            shot('14_transfer')
            transferred = send(TRANSFER, 'pass')
            assert transferred['stage'] == 'transfer' and transferred['due'] == (Tomorrow.today()+timedelta(days=3)).isoformat()
        page.tabs.setCurrentIndex(4)
        page.keyword.setText('data-001')
        assert '牛客' in page.links.toPlainText()
        shot('15_sources')
        page.tabs.setCurrentIndex(3)
        page.question.setPlainText('LEFT JOIN 为什么能保留没有订单的用户？')
        page.ask()
        wait()
        report['retrieved'] = page.reply.toPlainText()
        assert 'sql.pdf' in report['retrieved'], report['retrieved']
        page.question.setPlainText('怎么烤一块面包？')
        page.ask()
        wait()
        assert '没有找到' in page.reply.toPlainText()
        page.purpose.setCurrentIndex(1)
        page.question.setPlainText('我负责课程检索模块，做了召回对比。')
        page.ask()
        wait()
        report['project'] = page.reply.toPlainText()
        assert '选择' in report['project']
        if not local:
            for role, title, text in [('data', '数据分析实习', '熟悉 SQL、转化分析与 Pandas'),
                                      ('backend', 'Python 后端实习', '必须掌握 Python、HTTP、SQL 与事务'),
                                      ('ml', '机器学习实习', '掌握模型评估、分类、SVM 与过拟合')]:
                window.service.analyze_job(title, text)
                page.refresh()
                assert page.view['state']['role'] == role, page.view['profile']
                page.tabs.setCurrentIndex(1)
                page.count.setCurrentIndex(page.count.findData(2))
                page.start_button.click()
                first = send('不确定，请允许我先说明条件。')
                assert not page.tabs.isTabEnabled(2) and page.tabs.currentIndex() == 1
                second = send('暂不确定。')
                assert first['case_id'] != second['case_id'] and page.tabs.currentIndex() == 2
                report['rounds'].append({'role':role,'cases':[first['case_id'],second['case_id']], 'review_only_after_last':True})
            # 实际打开对话框；仅用假凭据确认未勾选时不能启用，绝不发云请求。
            consent_result = []
            def reject_cloud():
                dialog = app.activeModalWidget()
                try:
                    dialog.findChild(QComboBox).setCurrentText('OpenAI')
                    secret = next(f for f in dialog.findChildren(QLineEdit) if f.echoMode() == QLineEdit.EchoMode.Password)
                    secret.setText('not-a-key')
                    buttons = dialog.findChild(QDialogButtonBox)
                    buttons.button(QDialogButtonBox.StandardButton.Ok).click()
                    consent_result.append(dialog.isVisible() and not dialog.findChild(QCheckBox).isChecked())
                finally:
                    dialog.reject()
            QTimer.singleShot(40, reject_cloud)
            page.config.click()
            assert consent_result == [True] and page.api is None
            report['no_consent_no_cloud'] = True
            original = page.view['job_id']
            page.tabs.setCurrentIndex(4)
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                page.open_source(QUrl('job:jd-ml-05'))
                wait()
                assert '暂未覆盖' in page.notice.text() and original == page.view['job_id'], page.notice.text()
                page.open_source(QUrl('job:jd-data-01'))
                wait()
            assert page.view['job_id'] != original and page.view['state']['role'] == 'data'
            with patch.object(QInputDialog, 'getItem', side_effect=lambda *a: (a[3][1], True)):
                page.switch.click()
            assert page.view['job_id'] == original and len(page.view['state']['history']) == 2
            report['source_and_switch'] = '未覆盖摘要不改变岗位；从公开摘要建岗、切回并恢复两题。'
            window.service.update_profile('学生', 22)
            window.service.analyze_job('数据分析岗位' * 18, '熟悉 SQL 与 Pandas。' + '按注册渠道计算新用户转化率。' * 300)
            window.navigate('job')
            entry = window.pages['job']
            entry.locate(QUrl('quote:0'))
            assert entry.description.textCursor().hasSelection()
            window.navigate('coach')
            window.resize(960, 680)
            wait()
            page.begin.click()
            assert page.submit.isEnabled()
            # 阻塞替身验证取消后既不写答卷，也不继续请求模型。
            class Pause:
                label = '延迟替身'
                entered, done = Event(), Event()
                calls = 0
                def choose(self, *args):
                    self.calls += 1
                    self.entered.set()
                    self.done.wait(5)
                    return next(iter(args[-2]))
            pause = page.api = Pause()
            page.answer.setPlainText(WRONG)
            page.submit.click()
            assert pause.entered.wait(5)
            page.cancel.click()
            pause.done.set()
            wait()
            assert not page.view['state']['history'] and page.answer.toPlainText() == WRONG
            assert pause.calls == 1 and page.tabs.isEnabled()
            report['cancel'] = '延迟替身：取消后仅首个请求，无存档，保留草稿。'
            # 临时占用一个未监听的回环端口，实测连接被拒绝，不依赖互联网或正常模型停机。
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                page.api = DecisionAPI(Settings(provider='local-api', model='test'))
                page.api.local.port = probe.getsockname()[1]
                page.submit.click()
                wait()
            stored = page.engine.view(page.view['job_id'])['state']['history']
            assert len(stored) == 1 and stored[0]['agent']['fallback'] and '离线' in page.notice.text()
            report['connection_refused'] = page.notice.text()
            report['long_jd'] = dict(length=len(window.service.job['description']), font_size=window.service.user['font_size'],
                                     original_highlight=True)
        window.resize(960, 680)
        wait()
        report['small_window'] = {'actual': window.size().toTuple(), 'horizontal_scroll': window.containers['coach'].horizontalScrollBar().maximum()}
        assert not report['small_window']['horizontal_scroll']
        window.logout()
        assert not page.answer.toPlainText() and not page.question.toPlainText() and not page.report.toPlainText()
        window.close()
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--local-api', action='store_true', help='另跑真实本机 Qwen API，需先启动 8080 端口服务')
    args = parser.parse_args()
    reports = [run(args.directory)]
    if args.local_api:
        reports.append(run(args.directory, True))
    out = args.directory / 'coach_v2.json'
    out.write_text(json.dumps(reports, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('实测通过：', out)
