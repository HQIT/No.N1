# 员工启停与 DiOS API

No.N1 管理岗位、岗位模板、数字员工、部门可见范围和员工状态。DiOS 管理通用主体与 E2AG 授权。员工启停通过 SDK 0.1.23 调用 DiOS `principal-lifecycle: 1.0`，No.N1 服务无需 DiOS 后端代码、数据库路径或身份目录。

| 工作项 | 职责 |
| --- | --- |
| [DiOS #33](https://github.com/HQIT/DiOS/issues/33) | 安全主体投影、限定目标的启停 API、版本/幂等回执、原 E2AG 撤权与恢复 |
| [No.N1 #12](https://github.com/HQIT/No.N1/issues/12) | SDK 适配、部门/账号权限、持久启停意图、员工状态显示与新试运行门禁 |

## 配置

先部署支持主体管理的 DiOS 并执行其数据库迁移，再安装本仓库 `requirements.txt` 固定的 SDK 与应用包。No.N1 配置：

```json
{"admin":{"base_url":"https://dios.example.com","token_file":"/srv/non1/secrets/principal-manager.token"}}
```

凭据文件由服务用户拥有，权限 `0600`；管理凭据只在服务端读取，不返回浏览器。DiOS 管理主体应独立于员工身份，profiles/objects 可为空，由 DiOS 管理员在可信目录中明确授予每个目标的 `principal.read` 与 `principal.set_enabled`。主体 ID、发行方与作用域来自员工已有身份绑定；员工运行继续使用自己的凭据。

旧 `admin.command` / `admin.catalog` 配置需要替换，服务不会回退到子进程或共享目录。升级前保留应用状态和配置备份，停止接收新的管理写请求，等待当前请求结束。更换适配器无需重建员工、岗位、任务或历史。开发脚本仅在首次创建隔离环境时生成专用管理身份；已有实例按明确目标授权配置，客户数据保持。

## 状态与恢复

停用先持久化 `disabling`，禁止新任务，再调用 DiOS。收到有效回执后进入 `disabled`。重新启用先持久化 `enabling`；主体状态确认和配置校验完成后回到 `draft`，新试运行通过才能发布。失败重试使用原员工版本、原管理请求和稳定幂等键。

网络断开或响应丢失保持待确认状态。应用重启后，管理员重试原动作即可对账；不增加后台调度器。DiOS 若已完成，返回持久回执；若主体已被后续修改，返回版本冲突。重新启用保留现有权限与期限，已撤销 Work/Grant 不恢复。重新启用后的配置校验失败会再次停用主体。

员工历史与模板快照保持独立；部门或岗位分类不发放执行权限。HIL 交互遵循企业配置流程，无必填真人负责人。

## 验证

真实 SDK 通过 TCP 回环连接 DiOS HTTP 中间件；在服务端完成 PUT 后主动断开连接，验证停用与启用响应丢失、应用重启、原意图重放、相同回执与不重复增加主体版本。原启停用例继续覆盖权限拒绝、旧执行/结果授权拒绝、失败启用再次撤权、历史保留与新试运行门禁。固定源码、包版本与结果见 [验证证据](../evidence/employee-lifecycle-sdk-20261204.json)。

契约依据与 DiOS 实现见[主体启停接口](https://github.com/HQIT/DiOS/blob/feat/principal-lifecycle-api-33/docs/design/principal-lifecycle-api-33.md)。本轮不新增业务流程、目录权限映射或身份签发功能。
