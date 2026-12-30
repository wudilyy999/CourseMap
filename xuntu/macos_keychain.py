"""使用 macOS 登录钥匙串，密钥不经过命令行参数或剪贴板。"""
from ctypes import CDLL, byref, c_char_p, c_uint32, c_void_p, string_at
from contextlib import contextmanager


_sec = CDLL('/System/Library/Frameworks/Security.framework/Security')
_cf = CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
_cf.CFRelease.argtypes = [c_void_p]
_cf.CFRelease.restype = None
_ACCOUNT = b'CourseMap'
_NOT_FOUND = -25300


def _check(status):
    if status:
        raise OSError(status, '无法访问 macOS 钥匙串。')


@contextmanager
def _entry(service, *, read=False):
    name = service.encode('utf-8')
    args = (None, c_uint32(len(name)), c_char_p(name), c_uint32(len(_ACCOUNT)), c_char_p(_ACCOUNT))
    item, data, size = c_void_p(), c_void_p(), c_uint32()
    try:
        status = _sec.SecKeychainFindGenericPassword(
            *args, byref(size) if read else None, byref(data) if read else None, byref(item))
        if status != _NOT_FOUND:
            _check(status)
        yield args, item, string_at(data, size.value).decode('utf-8') if data else ''
    finally:
        if data:
            _sec.SecKeychainItemFreeContent(None, data)
        if item:
            _cf.CFRelease(item)


def load(service):
    with _entry(service, read=True) as (_, _, value):
        return value


def save(service, key):
    value = key.encode('utf-8')
    with _entry(service) as (args, item, _):
        if item:
            _check(_sec.SecKeychainItemModifyAttributesAndData(item, None, c_uint32(len(value)), c_char_p(value)))
        else:
            _check(_sec.SecKeychainAddGenericPassword(*args, c_uint32(len(value)), c_char_p(value), None))


def forget(service):
    with _entry(service) as (_, item, _):
        if item:
            _check(_sec.SecKeychainItemDelete(item))
