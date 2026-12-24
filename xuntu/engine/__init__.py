"""真实业务组件装配；纯离线模式不会初始化网络模型。"""
from .topics import COURSES


def build_engine(settings, base):
    from ..integration import ModuleBundle
    from .classifier import trained
    from .retrieval import load_courses, Retriever
    from .analysis import JobAnalyzer
    from .learning import LearningGenerator
    from .interview import InterviewEngine
    from .provider import EnhancedGenerator, LocalModel

    root = base / settings.course_root
    file = base / settings.training_file
    if not file.is_file():
        raise ValueError(f'未找到分类训练语料：{file}。请还原资源或修改 training_file。')
    if not root.is_dir():
        raise ValueError(f'未找到课件目录：{root}。请还原 resources/courses 或修改 course_root。')
    catalog = load_courses(root)
    missing = COURSES.keys() - {c['id'] for c in catalog}
    if missing:
        raise ValueError('缺失或无文本的课件：' + '、'.join(sorted(missing)) + '。请还原相应目录中的 PDF/PPTX。')
    classifier = trained(file, file.stat().st_mtime_ns)
    generator = LearningGenerator()
    interview = InterviewEngine()
    mode = 'real'
    if settings.provider != 'offline':
        model = LocalModel(settings)
        model.check()
        generator = EnhancedGenerator(generator, model)
        mode = settings.provider
    modules = ModuleBundle(JobAnalyzer(classifier=classifier), Retriever(), generator, interview, interview, mode=mode)
    return modules, catalog
