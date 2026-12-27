# 应用授权服务复用与兼容性

## 结论

No.N+1 通过 `authorization_mode` 选择唯一授权来源。默认 `local` 使用现有用户组与权限，`external` 通过 `di-user-manager/access-service` 查询角色和授权。工作空间 [#26](https://github.com/HQIT/No.N1/issues/26) 与知识 [#27](https://github.com/HQIT/No.N1/issues/27) 共用同一服务端入口，来源服务独立校验资料访问权。当前部署保持 local。

## 服务职责

| 系统 | 职责 |
| --- | --- |
| 统一 IdP | 登录身份、凭据、会话及令牌；通过 issuer + subject 标识身份 |
| access-service | 所属应用的角色、权限集合、主体授权及范围判定；现有独立管理应用可复用 |
| No.N+1 | 稳定成员映射、部门任职/停用、对象归属、列表过滤、操作和下载控制；解释当前业务前置条件 |
| DiOS | 实际执行身份、工具与数据读取的执行授权；E2AG 留在 DiOS 内 |
| 产品许可签发工具 | 产品、商业权益与有效期；与上述用户资源权限分别管理 |

OIDC 的身份声明不代替资源权限。逐请求服务端授权、默认拒绝及安全处理失败沿用 [OIDC Core](https://openid.net/specs/openid-connect-core-1_0.html) 和 [OWASP Authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)。部门兼任和工作空间归属属于 No.N+1 产品规则。

## 初始接口比较（#28）

| 契约 | No.N+1 #10 | access-service | 接入要求 |
| --- | --- | --- | --- |
| 主体 | operator 显式绑定 member；支持 OIDC 与部署 Bearer | issuer + subject；服务客户端限定 app | 只映射已确认的稳定 OIDC 身份；Bearer 不伪装 OIDC 用户；初始化管理身份单独保留 |
| 角色 | organization_admin / department_admin / reader | 应用自定义 role 与 permissions | 登记 non1.read、non1.manage、non1.organization.manage 等有限操作；岗位不成为角色 |
| 范围 | 每条角色配部门集合；管理和读取范围分开 | 单条 scope_type / scope_id；*/* 为全范围 | 每个部门独立授权；组织权限显式登记。全局 capabilities 仅为汇总，禁止据此判定具体对象 |
| 兼任 | 部门授权与当前有效任职取交集 | 仅按所请求 scope 匹配 | No.N+1 在服务允许后继续检查有效成员与任职；多个部门对象的写操作要求所有受影响范围 |
| 停用/删除 | 本地成员、部门停用或删除立即影响后续请求 | 直接用户 grant 不查询成员状态；群组查询识别 SCIM active | 身份有效性和 No.N+1 成员/对象状态均为前置条件 |
| 用户组 | 本地组；已确认同步的 SCIM 组 | 通过可信 issuer 配置的 SCIM Users.groups 在线读取 | 本地组尚无等价来源；不可把本地组 ID 当作外部目录组，不从浏览器接收组声明 |
| 目录时效 | 使用最近一次确认应用的目录快照 | 群组授权请求时读取目录，无旧缓存回退 | 明确数据源与新鲜度；失联行为不同，不能宣称现有本地快照即时感知外部撤权 |
| 授权写入 | 整组替换，expected_version；本地事务与审计 | role 有版本；grant 追加；revoke 删除主体在该应用的全部授权 | 先补带版本/幂等的精确或原子替换契约，禁止“撤销全部再逐项添加”模拟更新 |
| 管理身份 | 由实际登录操作者写入审计 | 审计记录管理 service client 名 | 需可信记录实际操作者、服务客户端、请求关联；客户端不能接受前端任填 actor |
| 故障 | 本地 SQLite 判定 | HTTP、PostgreSQL、可选 SCIM 依赖 | external 模式服务超时/503/响应缺字段拒绝受保护访问，不回退本地或合并 allow |
| 列表 | 各业务查询按可访问部门过滤 | 单次 decision 返回 grants、roles、permissions、capabilities | 列表映射需保持操作/范围配对，不能将跨范围 permission 并集作为列表可写权限 |

[管理客户端范围限制](https://github.com/SUGE2016/di-user-manager/pull/1)支持显式限定应用。未配置范围的旧管理客户端仍可跨应用操作，切换前须核对并停用不再需要的写入凭据。

## 运行配置与判定

在现有服务私有配置中增加以下字段。保留 `local` 可先做只读对账。只有显式设置为 `external` 才会切换，其他值拒绝启动。

```json
{
  "authorization_mode": "local",
  "access_service": {
    "base_url": "https://access.example.test",
    "token_file": "/private/non1/access-query.token"
  }
}
```

- `external` 要求启用 OIDC，事先将操作者绑定到有效成员。若另有 `directory_binding`，目录必须指向该成员。仅接受当前会话核验过的 issuer 和 subject，拒绝部署 Bearer。原有 `/authorization` 组、授权和身份绑定接口在该模式下停用。查询凭据只授予应用 `non1` 的判定权限，文件仅服务账号可读。本机隔离测试可在 `access_service` 中显式设置 `allow_loopback_http: true`。
- 每次访问通过 `POST /v1/applications/non1/decisions` 查询。组织管理要求 `*/*` 范围允许 `non1.organization.manage`，并同时包含 `non1.read` 和 `non1.manage`。其余操作者仅查询当前有效任职部门，按 `scope: {type: department, id: stable-department-id}` 分别检查读和管理权限。写入要求同一部门允许读和管理。只使用本次 `allowed` 与 `permissions`，忽略汇总 `capabilities`。
- 外部查询在注册表锁外进行，使用结果前复核成员绑定和任职。权限不足返回 403。整次查询限时 4 秒，连接失败、非 200 或响应结构异常返回 503，丢弃已取得的部分允许结果，不回退本地。成员状态、对象归属、执行账户限制和 DiOS/E2AG 检查继续生效。

## 组映射与授权对账（#26）

应用运行时只查询判定。授权迁移使用独立管理凭据，`prepare_grant_set` 生成待核对请求，不自动提交。

- 由后端指定已确认的 SCIM 来源及组资源 ID，复用 `Authorization.groups()` 的稳定标识和成员映射。目录组仅允许映射自身。本地组需启用、成员完全一致，且目标组没有另一份授权。目录成员缺失映射或移组后拒绝生成。没有对应可信目录组的本地组须先解决来源。
- 读取 [grant-set v1](https://github.com/SUGE2016/di-user-manager/blob/f5b0f635c549dc64c5f59e3816e0c2df6bf21f11/contracts/grant-set.v1.md) 的外部版本及完整集合。组织管理员对应全局范围，其他角色按部门逐条映射。组织管理员的 OIDC 会话、CSRF、实际操作者及权限均须核验，后端生成请求 ID。部署 Bearer 凭据不映射为个人。
- [原服务的版本化写入](https://github.com/SUGE2016/di-user-manager/pull/2)使用单应用、单签发者管理客户端。版本由授权服务维护，独立于本地版本。发现 409 或响应不确定时须重新读取并对账。审计的操作者由可信后端提供，原服务从客户端配置取得名称和签发者。
- 隔离 PostgreSQL 16 与 HTTP 联验覆盖整组写入、过期写入、撤销、管理客户端及操作者审计、目录不可用、部门读写分离和跨部门拒绝。身份使用既有 OIDC 测试夹具。目标环境的目录对应关系、全量授权矩阵和切换窗口仍须确认。

## 切换与回退条件

配置外部服务前，状态目录所有者可在受限目录导出本地清单。命令只读打开注册表，在同一份内存快照中计算权限，不读取外部服务令牌或发起网络请求。

```sh
umask 077
.venv/bin/python scripts/reconcile_access.py --config /private/non1/service.json --local-only > /private/non1/local-access.json
```

`grant_sets` 保留原始角色、部门范围和版本，包括已失去对应组的授权。按 `bindings` 和 `groups` 核对成员与组来源，再对照 `local` 中的有效读写范围。清单含内部标识，仅限运维核对。

`blocked` 列出缺少 OIDC、没有有效成员或目录绑定不符的操作者。`bearer_disabled` 列出切换后失效的 Bearer 入口。先确认管理员能以已绑定的 OIDC 身份访问，并逐一落实其余入口和组映射。`local-only` 模式退出码 0 仅表示导出成功，`queried` 固定为 0。

配置授权服务后，保留本地模式并执行双端对账。

```sh
.venv/bin/python scripts/reconcile_access.py --config /private/non1/service.json
```

命令只读打开本地 SQLite，在内存快照中按启用的操作者比较部门读写和组织管理权限。输出实际查询人数、两侧摘要、差异和将停用的 Bearer 操作者。结果应保存在受限位置。退出码 0 表示比较一致，1 表示有差异或 Bearer 入口待处理，2 表示外部查询未完成或没有可查询的主体。结果覆盖当前身份与有效任职，原始授权清单、未绑定目录账号及将来任职仍需独立核对。

隔离联验使用独立 HTTP 授权服务、PostgreSQL 16 和 OIDC、SCIM 协议夹具。A 部门可写，B 只读，C 有授权但无任职时拒绝。移组后空间从列表消失、直链拒绝。目录失联时业务返回 503，对账退出 2。对账前后授权与审计记录未变。

1. 固定两端接口版本；验证目标部署的 IdP issuer/subject、应用 ID、角色、部门 ID 与组来源映射。
2. 以只读导出建立授权清单和校验摘要；比较允许与拒绝矩阵。部门停用、移组、撤任、注销绑定及旧权限不得被扩大。
3. 原服务精确撤销/原子更新、管理客户端范围、真实操作者审计完成；本地组来源有明确处理结果后才允许切换。
4. 切换窗口冻结授权配置写入、迁移并校验，显式启用唯一来源；保留审计和原数据备份。
5. 外部判定故障时拒绝受保护访问并报告原因。管理员决定回退时先冻结写入，将切换后变更及撤权对账到本地；不得直接恢复已过时的允许记录。

## 单条授权撤销（#26）

di-user-manager `ba3da16` 的 `POST /v1/applications/{app}/revoke-grant` 按主体类型、签发者、主体、角色及范围精确撤权。原服务 `test_exact_scope_and_kind` 在隔离 PostgreSQL 上验证了用户与组授权相互隔离、保留其他范围、通配范围撤销和重复撤销返回 `revoked=false`。这是路由函数与数据库联验，未经过网络。

No.N+1 的本地授权保留版本冲突检查与实际操作者审计。外部授权对账使用带版本的整组更新，精确撤权的本地提交独立于上面的服务 PR。

## 依赖成本与验证证据

评估版本：No.N+1 0.7.11 / main `845b624`；di-user-manager `151dceb1a5ceae1f34a877e8f0dff5518b61202e`。access-service 使用 Python/FastAPI、psycopg/PostgreSQL 和独立 Flyway 迁移；管理 BFF/Web 为独立组件，已有服务可直接复用，未部署时需增加数据库、服务凭据及运维。仅为启动 No.N+1 不强制安装这些组件。

[18 项隔离契约结果](../evidence/access-compatibility-28.json) 包括跨部门拒绝、读写范围配对、默认拒绝、撤销后的授权集合、成员停用、撤任、本地组移除、显式组织管理员、capabilities 与资源判定差别，以及 SCIM 有效/停用用户、移组、歧义、失联、未配置和格式错误。

其中停用、撤任及本地组移除三个场景，原服务单独判定仍允许；叠加 No.N+1 业务前置条件后与本地结果一致。测试使用实际策略函数、No.N+1 临时 SQLite 和实际 SCIM 读取函数，目录 HTTP 传输用固定响应或错误替代；组合检查仅为评估样例。运行客户端的联验范围见上文。

复现：

```sh
.venv/bin/python scripts/assess_access_compatibility.py --access-repo /path/to/di-user-manager --output docs/evidence/access-compatibility-28.json
```

该检验器只在显式指定外部源码目录时运行，记录外部提交和文件 SHA-256；不加入产品运行依赖或默认 CI，不复制授权服务源码。

## 版本、版权与产品授权入口

侧栏与窄屏导航抽屉底部直接显示产品版本、© ECNU 和许可状态，点击整块摘要打开统一详情抽屉，登录前也可查看。显示源码声明版本、ECNU 版权、完整中文许可与产品授权状态。

许可正文沿用现有 ECNU 文本，仅替换产品标题，见 [LICENSE.zh-CN.md](../../LICENSE.zh-CN.md)。个人及组织内部自用免费；代开发、代交付、二次分发及对外商业服务按许可另行授权。第三方材料保留各自许可。当前许可服务未接入，页面不推断商业权益或有效期；后续接入真实许可证据时再显示其范围、有效期和最近核验时间。
