# 本机私密配置

这些文件**不入库**，需要在本机按模板自建（已写进 `.gitignore`）：

| 需要的文件 | 模板 | 用途 |
|---|---|---|
| `configs/auth_private.json` | `auth.example.json` | App 测试账号与密码（登录/注册/找回/注销） |
| `configs/mail_private.json` | `mail.example.json` | 邮箱 IMAP 授权码，用于取注册/找回验证码 |
| `configs/ota_private.json` | `ota.example.json` | OTA 管理后台地址与管理员凭据（G09 固件 OTA） |

用法：

```powershell
Copy-Item configs/auth.example.json configs/auth_private.json
Copy-Item configs/mail.example.json configs/mail_private.json
Copy-Item configs/ota.example.json  configs/ota_private.json
# 然后把里面的占位值换成真实值
```

约束：

- `*_private.json` 一律不提交、不贴进聊天记录、不写进技能文档；
- `studio/auth.py` 在 import 时就读取 `auth_private.json`，缺文件会直接报错（这是刻意的，不做静默默认值）；
- 只允许操作这些文件里登记的账号，其他账号一律 `TestBlocked`。
