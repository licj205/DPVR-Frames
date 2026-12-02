"""独立的录制与媒资导入窗口。双击 run_media_batch.cmd 启动。"""
import json
import queue
import sys
import threading
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import ttk, messagebox

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'vendor'))
sys.path.insert(0, str(ROOT))

from studio.config import catalog, resolve_device, model_from_name
from studio.devices import Adb
from studio.media_batch import DURATIONS, normalize, estimate_seconds, run
from studio.runner import RunLock
from studio.service import status as appium_status

STATE_FILE = ROOT / 'configs' / 'media_batch_state.json'
BLUETOOTH_ONLY = '仅蓝牙连接（眼镜未接 USB）'


class BatchApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.saved = self.load_state()
        self.title('DPVR Frame 录制与媒资导入')
        width = min(1000, self.winfo_screenwidth() - 60)
        height = min(760, self.winfo_screenheight() - 90)
        self.geometry(f'{width}x{height}+20+20')
        self.minsize(720, 560)
        self.configure(bg='#f4f7fb')
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self.running = False
        self.close_requested = False
        self.devices_by_label = {}
        self.controls = []
        self.duration_vars = {label: tk.BooleanVar(value=label in self.saved.get('durations', []))
                              for label, _, _ in DURATIONS}
        self.phone = tk.StringVar(value=self.saved.get('phone', ''))
        self.glasses_name = tk.StringVar(value=self.saved.get('glasses_name', ''))
        saved_mode = self.saved.get('mode', 'video')
        self.video_enabled = tk.BooleanVar(value=bool(self.saved.get('video', saved_mode == 'video')))
        self.photo_enabled = tk.BooleanVar(value=bool(self.saved.get('photo', saved_mode == 'photo')))
        old_count = self.saved.get('count', 1)
        self.video_count = tk.IntVar(value=self.saved.get('video_count', old_count))
        self.photo_count = tk.IntVar(value=self.saved.get('photo_count', old_count))
        self.import_media = tk.BooleanVar(value=self.saved.get('import_media', True))
        self.surface = tk.StringVar(value=self.saved.get('surface', 'home'))
        self.model = tk.StringVar(value=self.saved.get('model', ''))
        self.status = tk.StringVar(value='选择设备和录制计划后点击「开始执行」。')
        self.summary = tk.StringVar()
        self.progress = ttk.Progressbar(self, mode='determinate')
        self.build()
        for var in (self.phone, self.glasses_name, self.video_enabled, self.photo_enabled,
                    self.video_count, self.photo_count, self.import_media, self.surface, self.model):
            var.trace_add('write', self.save_state)
        for var in self.duration_vars.values():
            var.trace_add('write', self.on_plan_changed)
        for var in (self.video_enabled, self.photo_enabled, self.video_count,
                    self.photo_count, self.import_media):
            var.trace_add('write', self.on_plan_changed)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.after(100, self.poll)
        self.refresh_devices()
        self.sync_model()
        self.on_plan_changed()

    def load_state(self):
        try:
            value = json.loads(STATE_FILE.read_text(encoding='utf-8'))
            return value if isinstance(value, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def save_state(self, *_):
        if self.busy:
            return
        data = {'phone': self.phone.get(), 'glasses_name': self.glasses_name.get(),
                'video': self.video_enabled.get(), 'photo': self.photo_enabled.get(),
                'video_count': self.video_count.get(), 'photo_count': self.photo_count.get(),
                'durations': [label for label, var in self.duration_vars.items() if var.get()],
                'import_media': self.import_media.get(), 'surface': self.surface.get(),
                'model': self.model.get()}
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temp = STATE_FILE.with_suffix('.tmp')
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(STATE_FILE)
        except OSError:
            pass

    def current_plan(self):
        return {'video': self.video_enabled.get(), 'photo': self.photo_enabled.get(),
                'video_count': self.video_count.get(), 'photo_count': self.photo_count.get(),
                'durations': [key for key, var in self.duration_vars.items() if var.get()],
                'import_media': self.import_media.get(), 'surface': self.surface.get()}

    def button(self, parent, text, command, **kwargs):
        item = ttk.Button(parent, text=text, command=command, **kwargs)
        self.controls.append((item, 'normal'))
        return item

    def build(self):
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10))
        style.configure('TFrame', background='#f4f7fb')
        style.configure('TLabelframe', background='#f4f7fb')
        style.configure('TLabelframe.Label', background='#f4f7fb',
                        foreground='#244262', font=('Microsoft YaHei UI', 10, 'bold'))
        style.configure('TLabel', background='#f4f7fb')
        style.configure('TButton', padding=(9, 5))
        style.configure('Accent.TButton', background='#2463eb', foreground='white')

        top = tk.Frame(self, bg='#162b49', padx=18, pady=11)
        top.pack(fill='x')
        tk.Label(top, text='录制与媒资导入', bg='#162b49', fg='white',
                 font=('Microsoft YaHei UI', 17, 'bold')).pack(anchor='w')
        tk.Label(top, text='选择拍摄内容 → 一次导入 → 查看证据与报告',
                 bg='#162b49', fg='#bed0e8').pack(anchor='w', pady=(3, 0))

        body = ttk.Frame(self, padding=(14, 10))
        body.pack(fill='both', expand=True)

        devices = ttk.LabelFrame(body, text='1  设备与眼镜', padding=9)
        devices.pack(fill='x')
        ttk.Label(devices, text='手机 ADB').grid(row=0, column=0, sticky='w', pady=3)
        self.phone_box = ttk.Combobox(devices, textvariable=self.phone, state='readonly', width=42)
        self.phone_box.grid(row=0, column=1, sticky='w', padx=8, pady=3)
        self.controls.append((self.phone_box, 'readonly'))
        self.button(devices, '刷新设备', self.refresh_devices).grid(row=0, column=2, padx=8)
        ttk.Label(devices, text='眼镜蓝牙完整名称').grid(row=1, column=0, sticky='w', pady=3)
        name = ttk.Entry(devices, textvariable=self.glasses_name, width=34)
        name.grid(row=1, column=1, sticky='w', padx=8, pady=3)
        self.controls.append((name, 'normal'))
        ttk.Label(devices, text='型号（自动识别）').grid(row=1, column=2, sticky='e')
        model_box = ttk.Combobox(devices, textvariable=self.model, state='disabled', width=12,
                                 values=list(catalog(ROOT)['products']['Frame']['models']))
        model_box.grid(row=1, column=3, padx=8)
        self.controls.append((model_box, 'disabled'))
        ttk.Label(devices, text='眼镜需已绑定、APP 已登录并处于首页；本工具不自动做登录与配对。',
                  foreground='#7a6200').grid(row=2, column=0, columnspan=4, sticky='w', pady=(5, 0))
        self.glasses_name.trace_add('write', self.sync_model)

        plan = ttk.LabelFrame(body, text='2  录制计划', padding=9)
        plan.pack(fill='x', pady=8)
        modes = ttk.Frame(plan)
        modes.pack(anchor='w')
        self.video_check = ttk.Checkbutton(modes, text='录像', variable=self.video_enabled,
                                           command=self.on_plan_changed)
        self.photo_check = ttk.Checkbutton(modes, text='拍照', variable=self.photo_enabled,
                                           command=self.on_plan_changed)
        self.video_check.pack(side='left')
        self.photo_check.pack(side='left', padx=14)
        self.controls.append((self.video_check, 'normal'))
        self.controls.append((self.photo_check, 'normal'))
        ttk.Label(modes, text='可同时勾选；先执行全部录像，再执行全部拍照',
                  foreground='#7a6200').pack(side='left', padx=12)

        self.video_panel = ttk.Frame(plan)
        self.video_panel.pack(anchor='w', pady=(8, 2), fill='x')
        ttk.Label(self.video_panel, text='要录的视频时长：').pack(side='left')
        self.duration_boxes = []
        for label, _, _ in DURATIONS:
            box = ttk.Checkbutton(self.video_panel, text=label, variable=self.duration_vars[label])
            box.pack(side='left', padx=(8, 0))
            self.controls.append((box, 'normal'))
            self.duration_boxes.append(box)
        self.button(self.video_panel, '全选', lambda: self.select_all(True)).pack(side='left', padx=(12, 0))
        self.button(self.video_panel, '清空', lambda: self.select_all(False)).pack(side='left', padx=6)

        amount = ttk.Frame(plan)
        amount.pack(anchor='w', pady=(7, 0))
        self.video_spin = ttk.Spinbox(amount, from_=1, to=99, width=5,
                                      textvariable=self.video_count, command=self.on_plan_changed)
        self.photo_spin = ttk.Spinbox(amount, from_=1, to=99, width=5,
                                      textvariable=self.photo_count, command=self.on_plan_changed)
        ttk.Label(amount, text='录像每个时长遍数：').pack(side='left')
        self.video_spin.pack(side='left', padx=6)
        ttk.Label(amount, text='拍照张数：').pack(side='left', padx=(16, 0))
        self.photo_spin.pack(side='left', padx=6)
        self.controls.append((self.video_spin, 'normal'))
        self.controls.append((self.photo_spin, 'normal'))
        ttk.Label(amount, textvariable=self.summary, foreground='#2463eb').pack(side='left', padx=14)
        ttk.Label(plan, text='录像前在 Setting → Capture Settings 显式选中 Video Duration 档位；'
                             '点开始后等眼镜自动停止，所有录制完成后统一切页触发同步并执行一次导入。',
                  foreground='#7a6200').pack(anchor='w', pady=(6, 0))

        importer = ttk.LabelFrame(body, text='3  媒资导入', padding=9)
        importer.pack(fill='x')
        imp = ttk.Checkbutton(importer, text='全部拍摄完成后执行一次媒资导入',
                              variable=self.import_media, command=self.on_plan_changed)
        imp.pack(anchor='w')
        self.controls.append((imp, 'normal'))
        surface = ttk.Frame(importer)
        surface.pack(anchor='w', pady=(6, 0))
        self.surface_home = ttk.Radiobutton(surface, text='从首页通知卡片导入',
                                            variable=self.surface, value='home')
        self.surface_gallery = ttk.Radiobutton(surface, text='从空间页导入',
                                               variable=self.surface, value='gallery')
        self.surface_home.pack(side='left')
        self.surface_gallery.pack(side='left', padx=16)
        for widget in surface.winfo_children():
            self.controls.append((widget, 'normal'))
        ttk.Label(importer, text='导入后自动读取真实文件：视频时长（允许 ±5 秒）、文件大小与分辨率；照片记录大小与分辨率。',
                  foreground='#7a6200').pack(anchor='w', pady=(6, 0))

        footer = ttk.Frame(body)
        footer.pack(fill='x', pady=(10, 5))
        self.start_button = self.button(footer, '开始执行', self.start, style='Accent.TButton')
        self.start_button.pack(side='left')
        self.stop_button = ttk.Button(footer, text='停止', command=self.stop, state='disabled')
        self.stop_button.pack(side='left', padx=7)
        self.button(footer, '打开结果目录', self.open_results).pack(side='left', padx=7)
        self.button(footer, '启动 / 检查 Appium',
                    lambda: self.background('service', lambda: __import__('studio.service', fromlist=['start']).start(ROOT))).pack(side='right')
        self.progress.pack(fill='x', pady=(3, 2), in_=body)
        ttk.Label(body, textvariable=self.status, wraplength=900).pack(anchor='w')

        log_frame = ttk.LabelFrame(body, text='执行日志', padding=6)
        log_frame.pack(fill='both', expand=True, pady=(8, 0))
        self.log = tk.Text(log_frame, height=10, wrap='word', font=('Microsoft YaHei UI', 9),
                           bg='#f8fafc', relief='flat', state='disabled')
        self.log.pack(fill='both', expand=True)
        scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self.log.yview)
        scroll.pack(side='right', fill='y')
        self.log.configure(yscrollcommand=scroll.set)

    def select_all(self, value):
        for var in self.duration_vars.values():
            var.set(value)

    def on_plan_changed(self, *_):
        video_on, photo_on = self.video_enabled.get(), self.photo_enabled.get()
        enabled = not self.busy
        for box in self.duration_boxes:
            box.configure(state='normal' if video_on and enabled else 'disabled')
        self.video_spin.configure(state='normal' if video_on and enabled else 'disabled')
        self.photo_spin.configure(state='normal' if photo_on and enabled else 'disabled')
        for widget in (self.surface_home, self.surface_gallery):
            widget.configure(state='normal' if self.import_media.get() and enabled else 'disabled')
        try:
            plan = normalize(self.current_plan())
            count = len(plan['items'])
            order = ' → '.join(part for part in (
                '录像' if plan['video'] else '', '拍照' if plan['photo'] else '') if part)
            text = f'{order} 共 {count} 项，纯录制约 {estimate_seconds(plan) // 60} 分钟（不含同步与导入）'
        except (ValueError, tk.TclError):
            count, text = 0, '请选择录制内容'
        self.summary.set(text)
        self.progress['maximum'] = max(1, count)
        self.save_state()

    def set_busy(self, busy):
        self.busy = busy
        for widget, state in self.controls:
            widget.configure(state='disabled' if busy else state)
        self.on_plan_changed()

    def background(self, action, fn):
        self.set_busy(True)
        def worker():
            try:
                self.events.put((action, fn()))
            except Exception as exc:
                detail = str(exc).strip() or f'{type(exc).__name__}：{traceback.format_exc(limit=1)}'
                self.events.put(('error', detail))
        threading.Thread(target=worker, daemon=True).start()

    def sync_model(self, *_):
        name = self.glasses_name.get().strip()
        try:
            self.model.set(model_from_name(ROOT, name, 'Frame') if name else '')
        except ValueError:
            self.model.set('')

    def refresh_devices(self):
        self.status.set('正在扫描 ADB 设备…')
        def scan():
            devices = Adb().devices()
            return devices
        self.background('devices', scan)

    def show_devices(self, devices):
        old = self.devices_by_label
        previous = old.get(self.phone.get())
        self.devices_by_label = {item.label: item for item in devices}
        self.phone_box['values'] = list(self.devices_by_label)
        if previous:
            match = next((label for label, item in self.devices_by_label.items()
                          if item.serial == previous.serial), '')
            self.phone.set(match)
        elif self.phone.get() not in self.phone_box['values']:
            self.phone.set('')
        self.status.set(f'发现 {len(devices)} 台 ADB 设备。Frame 眼镜走蓝牙，请选择手机。')

    def context(self):
        device = self.devices_by_label.get(self.phone.get())
        if not device:
            raise ValueError('请选择手机 ADB 设备。')
        name = self.glasses_name.get().strip()
        if not name:
            raise ValueError('请填写眼镜蓝牙完整名称。')
        model = model_from_name(ROOT, name, 'Frame')
        config = resolve_device(ROOT, 'Frame', model, name)
        self.model.set(model)
        return {'phone': device.serial, 'glasses_name': name, 'config': config}

    def start(self):
        if self.busy or self.running:
            return
        try:
            import appium  # noqa: F401
            from selenium import webdriver  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            messagebox.showerror(
                '缺少 Python 依赖',
                '当前 Python 环境没有 Appium / Selenium / Pillow。\n'
                '请先双击同目录下的「环境检查与安装.cmd」，等全部显示 OK 后再点开始执行。')
            return
        try:
            context = self.context()
            plan = normalize(self.current_plan())
        except Exception as exc:
            messagebox.showerror('无法开始', str(exc))
            return
        self.progress['value'] = 0
        self.stop_event.clear()
        self.running = True
        self.stop_button.configure(state='normal')
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')
        def execute():
            with RunLock(ROOT):
                return run(ROOT, context, plan, self.stop_event, lambda kind, value: self.events.put((kind, value)))
        self.background('done', execute)

    def stop(self):
        self.stop_event.set()
        self.stop_button.configure(state='disabled')
        self.status.set('已请求停止：当前这条录制/导入结束后生效。')

    def write_log(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', text + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def open_results(self):
        import os
        folder = ROOT / 'runs' / 'media'
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    def poll(self):
        try:
            for _ in range(60):
                kind, value = self.events.get_nowait()
                if kind == 'devices':
                    self.show_devices(value)
                    self.set_busy(False)
                elif kind == 'service':
                    self.status.set(value)
                    self.write_log(value)
                    self.set_busy(False)
                elif kind == 'status':
                    self.status.set(value)
                    self.write_log(value)
                elif kind == 'run':
                    self.progress['maximum'] = max(1, value['total'])
                    self.write_log('结果目录：' + value['folder'])
                elif kind == 'step':
                    self.progress['value'] = value['index'] - 1
                elif kind == 'item':
                    self.progress['value'] = value['index']
                    self.write_log(f'{value["index"]}/{value["total"]} {value["label"]}'
                                   f' · {value["elapsed"]} 秒')
                elif kind == 'verification':
                    label = {'PASS': '通过', 'FAIL': '时长不符', 'PARTIAL': '部分未读到',
                             'SKIPPED': '未校验'}.get(value.get('state'), value.get('state', '—'))
                    text = (f'媒资校验{label}：视频 {value.get("checked_videos", 0)} 条，'
                            f'照片 {value.get("checked_photos", 0)} 张，'
                            f'时长不符 {value.get("mismatch_count", 0)} 条，'
                            f'未读到 {value.get("unverified_count", 0)} 条。')
                    self.status.set(text)
                    self.write_log(text)
                    if value.get('state') == 'FAIL':
                        messagebox.showwarning('视频时长不符', text + ' 详见 report.html 的「导入文件校验」。')
                elif kind == 'done':
                    self.running = False
                    self.stop_button.configure(state='disabled')
                    self.set_busy(False)
                    state = {'COMPLETED': '完成', 'INTERRUPTED': '已停止', 'ERROR': '失败'}.get(
                        value['state'], value['state'])
                    self.status.set(f'本轮{state}；报告：{value["folder"]}\\report.html')
                    self.write_log(f'本轮{state}：{value["folder"]}')
                    if value['error']:
                        messagebox.showerror('执行失败', value['error'])
                    if self.close_requested:
                        self.destroy()
                        return
                elif kind == 'error':
                    self.running = False
                    self.stop_button.configure(state='disabled')
                    self.set_busy(False)
                    self.status.set('操作失败：' + value)
                    self.write_log(value)
                    messagebox.showerror('操作失败', value)
        except queue.Empty:
            pass
        self.after(120, self.poll)

    def close(self):
        if self.busy:
            if messagebox.askokcancel('正在执行',
                                      '当前批次仍在进行。将请求停止，待当前录制/导入安全结束后自动关闭窗口。'):
                self.close_requested = True
                self.stop_event.set()
                self.status.set('已请求停止并退出；当前步骤结束后自动关闭。')
            return
        self.destroy()


if __name__ == '__main__':
    BatchApp().mainloop()
