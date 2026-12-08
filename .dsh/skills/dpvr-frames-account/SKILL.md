---
name: dpvr-frames-account
description: 修改或排查 G00 登录/注册/找回密码/注销、邮箱验证码、首次安装与隐私协议时使用。也用于理解全局登录前置和测试账号的安全边界。
---

# G00 账号与登录

账号流程既是 G00 用例的测试对象，也是所有业务用例的统一前置。两者必须分开看：**用例自己控制账号状态时，前置不能替它登录/注销**。

## 当前范围

- 全量 G00 共 10 行，只有 **N_F_010（海外强制登录）** 有实现；N_F_001~008 仍是 `test_pending` 占位。
- N_F_009（国内强制登录）按业务方要求跳过，`skip_reason` 已写入注册表。
- 当前 Frame 冒烟目录没有独立的 test_auth.py；`studio/preconditions.py` 的 `AUTH_FILES` 仍保留这个历史文件名，但实际 G00 只在全量套件实现。

N_F_010 的验收点：

1. 未登录时停在登录入口，页面有“邮箱登录 / Google 登录 / 注册账号”，且没有 Skip；
2. 未登录时底部导航不可达，按返回键也回不到首页；
3. 用测试账号登录后进入首页，账号与预期一致，首页可用。

## 入口与文件

| 文件 | 职责 |
|---|---|
| `studio/auth.py` | AuthPage：登录、注册、找回、注销、验证码、账号状态前置 |
| `studio/mailbox.py` | 163 IMAP 收码，UID 水位线，每日配额 |
| `configs/auth_private.json` | 测试账号、密码、备用账号（已忽略，禁止提交） |
| `configs/mail_private.json` | IMAP 主机、账号、授权码、备用账号（已忽略） |
| `G1G3G6全量/cases/test_full_g00_basic.py` | N_F_010 |
| `G1G3G6冒烟/cases/test_smoke.py` 等 | 冒烟套件不单独实现 G00；账号流程主要作为前置使用 |

`studio/auth.py` 在 import 时读取 `configs/auth_private.json`，文件缺失或账号未配置会直接抛错。不要把它改成静默默认值。

## 账号状态的三种入口

`AuthPage` 不假设当前页面，先通过 `home()` 回到“我的”再判断 `hint`：

| 方法 | 用途 | 风险 |
|---|---|---|
| `registered(verify_password=False)` | 确保已登录指定测试账号；必要时自动注册或重置密码 | 会改服务端账号状态 |
| `unregistered(allow_delete=True)` | 确保账号未注册；必要时先登录再注销 | 会删除测试账号 |
| `prepare(number)` | 旧 AUTH_xxx 编号的前置分派 | 依赖编号集合，Frame 全量基本不用 |

安全边界：

- 只允许操作 `configs/auth_private.json` 里的账号和 `alternate_accounts`；其他账号一律 `TestBlocked`，不自动退出、不重置密码。
- `unregistered` 默认会注销账号；不需要销毁时必须显式 `allow_delete=False`，或改用只读断言。
- 自动注册/重置会把新密码写回私有配置（`save_password`），这是有意的状态维护，不是测试副作用。
- 不要把账号、密码、邮箱授权码写进用例、日志、报告或本 skill。

## 登录流程

```python
auth = AuthPage(android)
auth.entry()                 # 退出已知账号或停在登录入口
auth.click('tv_login_by_email')
auth.text('Log in Your Account')
auth.fill('et_email', auth.email)
auth.fill('et_pwd', auth.password)
auth.click('tv_login_btn')
```

- `entry()` 处理“已登录 / Not logged in / 其他账号”三种状态。已登录时点 Account → `tv_logout` → 确认框。
- **退出确认框的按钮 id 与语义相反**：`tv_cancel` 实际是 “Log Out”，另一个按钮才是取消。代码用文案二次校验，改这里必须保留，不要按 id 猜语义。
- 登录结果通过页面标题判断：`Not registered` → unregistered，`Login Failed` → wrong_password，底部导航出现 → logged_in。不要用固定 sleep 判成功。
- `login_for_pairing()` 用于 Add Device 已打开登录入口的场景，允许登录后直接停在型号列表或附近设备卡片，不要求回首页。

## 验证码与邮箱

`VerificationMailbox` 只接受**本次请求之后**到达的邮件：

```python
checkpoint = auth.mail.checkpoint()   # 触发发码前记录 UID 水位线
trigger()                             # 点“发送验证码”
code = auth.mail.wait_for_code(checkpoint, timeout=90)
```

规则：

- 只解析 UID 大于水位线的邮件，避免拿到旧验证码。
- 验证码必须是 6 位数字；不是 6 位直接断言失败。
- 每日最多 50 条验证码；`request_code` 会先统计当天数量，达到上限 `TestBlocked`。
- 触发发码后若页面提示“请求次数过于频繁”，`new_code` 会等 300 秒重试一次；只重试一次，避免耗尽配额。
- 邮件超时先看 `mail-code-unavailable` 截图，再通过 debug 版 OKHttp 日志读取业务拒绝原因（`request_failure`）。
- 邮箱 IMAP 不可达是外部前置，`MailboxUnavailable` 属于 BLOCKED 类，不是产品失败。

## 注册 / 找回 / 注销

| 流程 | 关键方法 | 页面/校验 |
|---|---|---|
| 注册 | `register` → `complete_registration` | 邮箱页 → 验证码 → 设置密码 → 自动登录 |
| 找回密码 | `reset` → `complete_password_reset` | 登录页 Forgot password → 邮箱 → 验证码 → 新密码 |
| 注销 | `delete` → `delete_code` → `delete` | Account → 删除入口 → 验证码 → 确认 |
| 未注册探测 | `login_result` | 只提交登录，按 `Not registered` 判定 |

注销会真的删除账号；部分前置为限制验证码消耗，只允许发一封验证码。没有明确授权时不要跑注销成功路径，只验证入口/弹窗后取消。

## 首次安装与隐私协议

- 全新安装后首次启动是 Splash 隐私协议页（`ll_user_privacy`/`tvPolicyTitle`/`tv_agree`）。普通用例由 `PopupGuard` 自动同意；需要断言协议页的用例用 `android.popups.preserve.add('first_launch')` 保留。
- 密码/验证码输入后要收键盘；Frame 的 UiAutomator2 不支持 `is_keyboard_shown`，`hide_keyboard` 会降级为返回键。
- 调试版登录错误、发码拒绝可能只出现在 OKHttp 日志里，不在 UI 上；排查时同时看 logcat。

## 全局前置中的账号

`cases/conftest.py`：

- 普通业务用例 → `prepare_business`：未登录时 `login_for_pairing`，已登录时 `registered`，然后恢复绑定/引导。已登录且未绑定时，首页会自动弹「附近设备」轮播，它盖住底部导航——必须**先绑定卡片再回账号页**，否则 `auth.home()` 等 `tabIcon` 会 25 秒超时（12-07 SS_065/SS_066 两条就是这样在 setup 报 ERROR 的）。
- 配对/引导用例 → `prepare_login`：只恢复登录，不动绑定和引导。
- 账号用例（`test_full_g00_basic.py`）→ 不自动准备，用例自己控制登录/登出。

因此新增账号用例时，文件名必须保持在 `AUTH_FILES` 名单内，或让节点名明确属于账号流程；否则前置会先替你登录，用例的“未登录”断言永远不成立。

## 已知坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 登录页出现 Skip | 旧版本或错误变体 | N_F_010 会直接失败；不要为了通过删掉断言 |
| 退出后仍登录 | 点了 `tv_confirm`（取消） | 用 `tv_cancel`，并核对文案 Log Out |
| 验证码一直读不到 | 读了旧邮件/IMAP 不通/超配额 | 检查 UID 水位线、邮箱连通性、当天计数 |
| 发码被拒但 UI 无提示 | 业务错误只在 OKHttp 日志 | 用 `request_failure(since)` 取 message |
| 账号被自动重置密码 | `registered` 发现 wrong_password | 这是预期维护；确认只对测试账号发生 |
| 测试账号被注销 | `unregistered` 默认 allow_delete | 复跑前重新注册；无授权不要跑注销 |

## 维护

- 账号页 UI 改版时，先更新 `studio/auth.py` 的资源 id 和文案候选，再改用例。
- 新增账号用例时同步更新注册表；只有真机通过后才回填自动化编号。
- 最后核对：2026-12-03（仅 N_F_010 有实现，N_F_001~008 未实现，N_F_009 跳过）。
