"""本地中文课程术语对照，帮助检索英文讲义；不向正文补写事实。"""
import re

TERMS = {
    '虚拟内存': 'virtual memory', '进程调度': 'process scheduling', '线程': 'thread',
    '死锁': 'deadlock', '页置换': 'page replacement', '分页': 'paging', '文件系统': 'file system',
    '操作系统': 'operating system', '云计算': 'cloud computing', '虚拟化': 'virtualization',
    '服务等级协议': 'service level agreement', '分布式计算': 'distributed computing',
    '嵌入式系统': 'embedded systems', '中断': 'interrupt', '定时器': 'timer',
    '串行通信': 'serial communication', '串口': 'usart', '密码学': 'cryptography',
}
PATTERN = re.compile('|'.join(map(re.escape, sorted(TERMS, key=len, reverse=True))))


def canonical_terms(text):
    return PATTERN.sub(lambda m: ' ' + TERMS[m[0]] + ' ', text)
