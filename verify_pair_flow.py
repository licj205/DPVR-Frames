"""离线虚拟验证 H-DM_033/034/035 配对流程逻辑（不连真机）。

用假 driver + 假元素模拟完整页面流转，覆盖：
1. 型号弹窗唯一选中对应型号
2. 跳转 Pairing Ready 断言
3. 搜索到任意对应型号设备即绑定（不要求与目标眼镜同名）
4. 绑定成功后 context 设备名恢复
"""
import sys
import types
from unittest import mock

sys.path.insert(0, '.')
sys.path.insert(0, 'vendor')


class FakeElement:
    def __init__(self, text='', rid='', clickable=True):
        self._text = text
        self.rid = rid
        self._clickable = clickable

    @property
    def text(self):
        return self._text

    def is_displayed(self):
        return True

    def is_enabled(self):
        return self._clickable

    def click(self):
        # 页面推进由 FakeDriver.on_click 处理
        self._driver.on_click(self)


class FakeDriver:
    def __init__(self, model, discovered_name):
        self.model = model
        self.discovered_name = discovered_name
        self.activity = 'com.dpvr.android.home.HomeActivity'
        self.at = 'home'
        self._steps = []

    @property
    def current_activity(self):
        return self.activity

    def _el(self, rid, text=''):
        el = FakeElement(text, rid)
        el._driver = self
        return el

    def on_click(self, el):
        rid, text = el.rid, el.text
        self._steps.append((self.at, rid, text))
        if rid == 'devices_menu':
            self.at = 'devices'
            self.activity = 'com.dpvr.android.settings.activity.MyDevicesActivity'
        elif rid == 'btnAddDevice':
            self.at = 'models'
        elif rid == 'tvDeviceName' and text == 'DPVR ' + self.model:
            self.at = 'pairing'
        elif rid == 'btn_next':
            self.at = 'searching'

    def find_element(self, by, value):
        rid = value.split(':id/')[-1]
        if rid == 'devices_menu' and self.at == 'home':
            return self._el('devices_menu')
        if rid == 'btnAddDevice' and self.at == 'devices':
            return self._el('btnAddDevice')
        if rid == 'btn_next' and self.at == 'pairing':
            return self._el('btn_next')
        raise AssertionError(f'unexpected find_element {rid} at {self.at}')

    def find_elements(self, by, value):
        rid = value.split(':id/')[-1]
        if self.at == 'devices' and rid == 'btnAddDevice':
            return [self._el('btnAddDevice')]
        if self.at == 'models' and rid == 'tvDeviceName':
            return [self._el('tvDeviceName', 'DPVR G1'),
                    self._el('tvDeviceName', 'DPVR G3'),
                    self._el('tvDeviceName', 'DPVR G6')]
        if self.at == 'pairing' and rid == 'btn_next':
            return [self._el('btn_next')]
        if self.at == 'pairing' and rid == 'tv_title':
            return [self._el('tv_title', 'Pairing Ready')]
        if self.at == 'searching' and rid == 'tv_searching':
            return [self._el('tv_searching', 'Searching for DPVR ' + self.model)]
        if self.at == 'results' and rid == 'tv_device_name':
            return [self._el('tv_device_name', self.discovered_name)]
        return []


class FakeAndroid:
    def __init__(self, driver, context):
        self.driver = driver
        self.context = context
        self.logs = []

    def ensure_foreground(self):
        pass

    def wait(self, cond, label, timeout):
        # 搜索阶段按标签推进到对应页面
        if '搜索页面' in label:
            self.driver.at = 'searching'
        if '搜索周围' in label:
            self.driver.at = 'results'
        return cond()

    def log(self, *args, **kwargs):
        self.logs.append((args, kwargs))

    def capture(self, *args, **kwargs):
        pass


class FakeRequest:
    def __init__(self, context, android):
        self._ctx = context
        self._android = android
        self.node = types.SimpleNamespace(user_properties=[])

    def getfixturevalue(self, name):
        if name == 'context':
            return self._ctx
        if name == 'android':
            return self._android
        raise KeyError(name)


def run_case(model, discovered_name):
    import cases.frame.test_pairing as tp
    from studio.home_device import HomeDevicePage

    context = {
        'config': {
            'package': 'com.dpvr.frames.android',
            'pairing': {'search_timeout': 5,
                        'device_name_id': 'com.dpvr.frames.android:id/tv_device_name'},
        },
        'glasses_name': 'DPVR G1_TARGET',  # 目标眼镜与扫描到的设备不同
    }
    driver = FakeDriver(model, discovered_name)
    android = FakeAndroid(driver, context)
    request = FakeRequest(context, android)

    with mock.patch.object(HomeDevicePage, 'home', lambda self: None), \
         mock.patch.object(tp.PairingPage, 'bind', lambda self: None), \
         mock.patch.object(tp.PairingPage, 'on_tutorial', lambda self: True), \
         mock.patch.object(tp, '_schedule_unpair_after_bind', lambda a, r: None):
        fn = {'G1': tp.test_g1_pair_flow, 'G3': tp.test_g3_pair_flow,
              'G6': tp.test_g6_pair_flow}[model]
        fn(request)

    assert context['glasses_name'] == 'DPVR G1_TARGET', 'context 设备名未恢复'
    labels = [a[0][0] for a in android.logs if a[0]]
    assert 'switch-device-found' in labels, f'未记录设备发现：{labels}'
    assert 'switch-bind-success' in labels, f'未记录绑定成功：{labels}'
    found = next(a for a in android.logs if a[0] and a[0][0] == 'switch-device-found')
    assert found[0][1]['selected'] == discovered_name, '绑定的不是扫描到的设备'
    print(f'{model}: PASS | selected={discovered_name} | steps={driver._steps}')


if __name__ == '__main__':
    run_case('G1', 'DPVR G1_VIRTUAL')
    run_case('G3', 'DPVR G3_VIRTUAL')
    run_case('G6', 'DPVR G6_VIRTUAL')
    print('ALL VIRTUAL CHECKS PASSED')
