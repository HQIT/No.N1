# 独立开发与分层验证

No.N+1 的标准服务入口和应用测试只需要本仓库、已安装的应用包及公开 SDK。DiOS 以独立服务提供运行能力；No.N+1 配置账号的 `base_url` 和凭据引用。

## 启动服务

```sh
.venv/bin/pip install -r requirements.txt
.venv/bin/non1-server --config /srv/non1/non1.json --port 13593
# 仓库开发入口等价调用同一个已安装服务：
.venv/bin/python scripts/run_non1_development.py --config /srv/non1/non1.json --port 13593
```

配置格式见[管理服务说明](../../applications/workforce-registry/README.md)。配置与凭据文件权限为 `0600`，业务状态使用独立目录。账号凭据、运行配置和 Worker 由 DiOS 管理；No.N+1 启动器只启动应用服务。新安装数据为空，企业初始化沿现有界面完成。

旧开发命令的 `--state-dir`、`--image` 和 `DIOS_SOURCE` 由明确的 `--config` 替代。已有实例使用原 `non1.json`，保留其中的业务状态目录。旧联合服务排空后分别启动 DiOS 与 No.N+1，再切换入口；已有任务身份、数据和端口兼容性需在切换时核对。

## 应用验证

```sh
.venv/bin/python scripts/qualify_workforce_registry.py --output workspace/workforce
.venv/bin/python scripts/qualify_directory_bridge.py --output workspace/directory
```

两个入口使用安装包，在进程内拒绝导入 DiOS 的 `app.*` 模块。可用 `--test 模块.类.方法` 只执行变更点。结果包含实际测试数、选择范围、安装版本、源码摘要和未验证能力；加载失败、测试失败、跳过或零用例均不能记为通过。

| 入口 | 当前独立覆盖 | 外部依赖的验证方式 |
| --- | --- | --- |
| workforce registry | 注册表、企业初始化、SCIM 组织导入、OIDC 登录与续期 | SDK 契约测试替身、标准协议测试源 |
| directory bridge | 映射、来源校验、同步日志、退避与重试 | 本地 SCIM HTTP 测试源、管理接口测试替身 |

默认 `No.N1 application contracts` CI 使用这两个入口，不安装 DiOS 后端，也不配置 `DIOS_SOURCE`。`dios-sdk` 仍按锁定修订安装。

## E2AG 与联合验证

原白盒测试完整保留，使用单独的 `No.N1 legacy joint qualification` 工作流手动运行；命令为：

```sh
export DIOS_SOURCE=/path/to/DiOS
export PYTHONPATH="$DIOS_SOURCE/backend"
.venv/bin/python scripts/qualify_workforce_registry_joint.py --output workspace/workforce-joint
.venv/bin/python scripts/qualify_directory_bridge_joint.py --output workspace/directory-joint
```

环境仍需原联合验证的 DiOS 后端依赖与应用安装包。这些测试覆盖真实准入、执行授权、撤权、成果接受及恢复，保留对内部状态的断言。应用测试的通过结果仅证明应用行为，E2AG 生效需对应的真实联合证据。

剩余白盒测试按 #14 继续收束：业务断言留在 No.N+1，DiOS 内部安全断言归 DiOS；系统互联场景通过公开 API/SDK 连接独立服务。替换时保留用例映射，达到原覆盖后移除相应旧夹具。默认应用测试与联合测试分别计数，未运行的联合验证明确列为未执行。

当前变更验证见[独立启动与测试入口证据](../evidence/independent-development-14-20261205.json)。
