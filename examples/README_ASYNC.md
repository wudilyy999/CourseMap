# QThread + Signal 耗时任务示例

这是独立演示，不依赖主应用的登录、SQLite 或 AI 密钥。主应用现有页面仍需按此模式接入后台任务。

## 运行

进入 `xuntu_prototype` 项目目录，使用现有虚拟环境：

```bash
.venv/bin/python examples/async_demo.py
```

其他机器先安装 `pip install "PySide6>=6.8,<7"`，然后执行 `python examples/async_demo.py`。

点击“开始分析”，模拟等待约四秒后展示结果；勾选“模拟接口失败”可以验证错误提示与按钮恢复。“学习讲义”选项复用同一套线程逻辑。

## 执行顺序

```text
主线程：读取输入快照 → 显示处理中 → 禁用按钮 → 启动 QThread
                                                   ↓
工作线程：ModelWorker.run → 调用普通 Python 模型接口
                  ├─ progress(str) → 主线程显示阶段提示
                  ├─ succeeded(dict) → 主线程展示结果
                  ├─ failed(str) → 主线程展示错误
                  └─ finished() → 请求线程退出
                                                   ↓
主线程：thread.finished → 确认线程退出 → 释放对象 → 恢复控件
```

- `QThread` 对象负责管理线程；`ModelWorker` 才承载耗时工作。`worker.moveToThread(thread)` 设置线程归属，`thread.started.connect(worker.run)` 安排后台执行。
- 不要在按钮回调中直接调用 `worker.run()`。普通 Python 方法调用会在调用方线程执行，`moveToThread` 不会自动改变直接调用的执行位置。
- UI 回调使用 `@Slot`，接收对象是属于主线程的窗口，因此跨线程信号可以安全地交回主线程更新控件。不要在工作线程里调用输入框、标签、弹窗等控件。
- `self.thread` 和 `self.worker` 保留对象引用。`finally` 确保所有结果路径都会发出完成信号。统一在线程结束后恢复按钮，避免业务成功时线程尚未清理就启动下一次任务。
- 示例中仅对线程安全的 `QThread.quit()` 使用 `DirectConnection`，其余跨线程 UI 通信使用默认连接方式。
- `QTimer` 用于主线程显示等待时长，不承担模型调用。把耗时函数放进 `QTimer.timeout` 回调仍然会阻塞主线程。

## 与 AI 模块负责人约定接口

示例注入的函数遵循以下约定：

```python
def model_call(request, report_progress, is_cancelled) -> dict:
    # request.task: 岗位分析 / 学习讲义
    # request.text: 从界面读取后的普通字符串快照
    # report_progress(message): 可选的阶段通知，不要求有百分比
    # is_cancelled(): 检查是否请求停止
    # 成功返回 {"content": Markdown字符串}
    # 失败抛出异常，由 Worker 转成 failed 信号
    ...
```

建议负责人对外提供同步 Python 函数，接收文本和明确的超时参数，返回字符串或结构化结果。示例适配器如下，`team_ai` 是约定名称，需要按对方实际模块和参数修改：

```python
from team_ai import analyze_job, generate_lecture
from async_demo import DemoWindow, TaskCancelled

def real_model_call(request, report_progress, is_cancelled):
    if is_cancelled():
        raise TaskCancelled()

    report_progress("正在请求模型")
    if request.task == "岗位分析":
        content = analyze_job(description=request.text, timeout=60)
    else:
        content = generate_lecture(topic=request.text, timeout=60)

    if is_cancelled():
        raise TaskCancelled()
    return {"content": content}

# QApplication 创建之后，替换原来的 DemoWindow()：
window = DemoWindow(model_call=real_model_call)
```

如果接口返回字典，应在适配器中抽取实际正文字段，而不是把整个 SDK 响应对象直接传给 GUI。真实服务应把超时、连接失败、限流等异常转换成用户能理解的信息；不要将包含密钥或敏感请求内容的原始异常直接显示。

如果负责人提供的是 `async def`，也需要适配，例如在工作线程内用 `asyncio.run(...)` 执行对应协程。不能直接将协程对象作为结果交给界面。

## 取消、关闭与主项目接入

关闭窗口时，示例请求协作停止并继续处理 GUI 事件，在线程退出后关闭。模拟函数每隔很短时间检查取消标记，因此能够很快退出。

`requestInterruption()` 只是设置标记，`quit()` 只是请求线程事件循环退出；两者都无法强制打断正在阻塞的网络请求。真实接口必须有有限的连接/读取超时，并控制 SDK 自动重试次数。如果 SDK 支持取消，应由适配器配合取消标记调用。不要使用 `terminate()` 强杀线程，也不要在 GUI 线程无限期 `wait()`。

在主应用接入岗位分析或讲义生成时，还应传递岗位/课程标识和当前用户标识的快照。用户退出、切换账号或修改当前岗位后，应检查结果仍属于当前请求，再展示或保存，避免过期任务覆盖新页面。SQLite 连接需在使用它的线程内创建，不能把主线程连接直接交给 Worker。

## 验证

```bash
.venv/bin/python -m unittest discover -s examples -p 'test_async_demo.py' -v
```

使用 Qt offscreen 验证成功、失败后重试、错误返回格式、空输入、禁止重复任务及关闭时退出。成功测试还会检查任务执行线程不同于 GUI 线程，并通过 GUI 定时器持续计数确认等待期间主线程可响应。截图生成到 `artifacts/07_async_processing.png` 和 `artifacts/08_async_success.png`。

Qt 官方参考：

- https://doc.qt.io/qtforpython-6/PySide6/QtCore/QThread.html
- https://doc.qt.io/qtforpython-6/tutorials/basictutorial/signals_and_slots.html
