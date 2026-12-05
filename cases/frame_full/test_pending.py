"""全量套件占位：尚未实现的用例统一指向这里。

注册表对未实现用例使用 `unimplemented: true`，执行时直接记为
NOT_IMPLEMENTED，不会真的收集这个节点；保留它是为了让注册表里的
node 指向一个真实存在的文件（registry() 会校验实现文件必须存在）。
"""
import pytest


def test_pending():
    pytest.skip('全量用例尚未实现。')
