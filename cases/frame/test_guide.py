"""Frame 使用引导用例：引导入口 Begin、Skip 弹窗、Done 结束引导。

直接参照 VisionRay 的 cases/g_series/test_guide.py 实现，逻辑一致；
Frame 的应用包名/Activity 已在 configs/catalog.json 中切换为 com.dpvr.frames.android。
"""
import pytest

from studio.errors import TestBlocked
from studio.guide import GuidePage
from studio.pairing import PairingPage


def guarded(android, request, action):
    try:
        action()
    except TestBlocked as exc:
        android.capture('blocked')
        request.node.user_properties.append(('studio_status', 'BLOCKED'))
        pytest.skip(str(exc))


# ---- DPVRFrames_0004 / UG_001：点击 Begin 进入使用引导 ----
def test_begin(android, request):
    guarded(android, request, GuidePage(android).begin)


# ---- DPVRFrames_0006 / UG_003：点击 Done 结束引导 ----
def test_done(android, request):
    guarded(android, request, GuidePage(android).done_to_home)


# ---- DPVRFrames_0005 / UG_002：重新绑定后 Skip 跳过引导 ----
def test_skip_after_rebind(android, request):
    def run():
        pairing = PairingPage(android)
        pairing.options = dict(pairing.options)
        pairing.options['skip_tutorial'] = True
        pairing.run()
        if not pairing.on_target_home():
            raise AssertionError('重新绑定并跳过引导后未进入目标眼镜首页。')
    guarded(android, request, run)
