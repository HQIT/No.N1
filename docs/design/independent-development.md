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

默认 `No.N1 application contracts` CI 使用这两个入口，不安装 DiOS 后端，也不配置 `DIOS_SOURCE`。`dios-sdk` 仍按锁定修订安装；CI 仅下载锁定版本的公开 JSON Schema，校验 L1 及其引用结构，不检出 DiOS 后端源码。

## E2AG 与联合验证

业务测试留在 No.N+1，依赖 DiOS 内部状态的白盒联合测试已迁入 [DiOS integrations/non1](https://github.com/HQIT/DiOS/tree/test/non1-joint-ownership/integrations/non1)。No.N+1 不再保留 `DIOS_SOURCE` 联合启动脚本或检出 DiOS 后端的工作流。

DiOS 仓库提供 `scripts/qualify_non1_joint.py` 和手动联合工作流，使用已安装的 No.N+1 应用包，验证真实准入、隔离、撤权、成果接受及恢复。应用测试的通过结果仅证明应用行为，E2AG 生效使用 DiOS 联合证据。双方通过公共 API/SDK 的独立进程联验另行记录。

140 个原测试方法已逐一映射并核验内容：No.N+1 保留 75 个，DiOS 承接 65 个；原容器检查入口与 DiOS 主体更新测试也保留。不同仓库分别维护相应测试，不以减少覆盖完成迁移。[覆盖映射](https://github.com/HQIT/DiOS/blob/test/non1-joint-ownership/integrations/non1/coverage-map.json)。

当前开发实例已切换为 No.N+1 API、DiOS API、DiOS Worker 三个独立 systemd 用户服务，沿用原配置、状态目录和端口。No.N+1 业务库与原运行历史保持一致；公开 SDK 提交、独立 Worker 执行、产物读取和幂等重放通过。使用已登记的确定性输入，没有模型调用。

[启动入口验证](../evidence/independent-development-14-20261205.json) · [服务切换与测试迁移验证](../evidence/runtime-test-separation-14-20261205.json)
