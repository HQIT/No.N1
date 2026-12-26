# 应用授权服务复用与兼容性

## 结论

现有 `di-user-manager/access-service` 可复用角色、用户/群组授权、对象范围与权限判定；当前不能直接替换 No.N+1 #10。主要差异是本地组来源、成员任职交集、授权变更原子性和审计操作者。首批工作空间使用 #10 已有权限，保持本地单一授权来源；外部服务适配满足下述条件后，按部署显式切换。此评估不迁移客户数据、不更改会话，也不增加授权引擎。

[#26](https://github.com/HQIT/No.N1/issues/26) 可继续空间与资料交付，外部服务安装不作为首批页面的强制前置。实际适配属于 #26 的有界接入步骤；服务缺口在 di-user-manager 原实现补齐，No.N+1 只维护客户端与业务归属检查。[#27](https://github.com/HQIT/No.N1/issues/27) 使用同一权限入口，知识服务继续检查来源访问权。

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
| 故障 | 本地 SQLite 判定 | HTTP、PostgreSQL、可选 SCIM 依赖 | external 模式服务超时/503/响应缺字段拒绝受保护访问，不回退本地或合并 allow；当前尚未实现该客户端 |
| 列表 | 各业务查询按可访问部门过滤 | 单次 decision 返回 grants、roles、permissions、capabilities | 列表映射需保持操作/范围配对，不能将跨范围 permission 并集作为列表可写权限 |

[管理客户端范围限制](https://github.com/SUGE2016/di-user-manager/pull/1)支持显式限定应用。未配置范围的旧管理客户端仍可跨应用操作，切换前须核对并停用不再需要的写入凭据。

## 最小 API 适配

对单个已由服务端解析的资源，调用 `POST /v1/applications/non1/decisions`，传递可信 issuer、subject、具体 permission 与 `scope: {type: department, id: stable-department-id}`。业务对象到部门的映射来自 No.N+1 数据库。查询客户端要求成功响应中的 `allowed` 为布尔真，并在当前范围的 `permissions` 中找到请求的具体权限。全局 capabilities 不参与判定。超时、连接失败、非 200 或缺失契约字段均拒绝。

初期只读契约验证，不开放授权写穿。未来启用 external 模式时，角色及授权以 access-service 为唯一来源，本地授权写入停用；本地保留成员、任职、对象归属和不可扩权的业务前置检查。每套部署显式选择 local 或 external，拒绝结果和服务故障均不自动切回 local。

## 组映射与授权对账（#26）

`external_access.py` 仅用于判定查询与生成待核对的授权请求。当前业务入口仍使用 local，未接入外部写入。应用的任职、停用、对象归属和来源读取检查保持有效，执行授权继续由 DiOS 管理。

- 由后端指定已确认的 SCIM 来源及组资源 ID，复用 `Authorization.groups()` 的稳定标识和成员映射。目录组仅允许映射自身。本地组需启用、成员完全一致，且目标组没有另一份授权。目录成员缺失映射或移组后拒绝生成。没有对应可信目录组的本地组须先解决来源。
- 读取 [grant-set v1](https://github.com/SUGE2016/di-user-manager/blob/f5b0f635c549dc64c5f59e3816e0c2df6bf21f11/contracts/grant-set.v1.md) 的外部版本及完整集合。组织管理员对应全局范围，其他角色按部门逐条映射。组织管理员的 OIDC 会话、CSRF、实际操作者及权限均须核验，后端生成请求 ID。部署 Bearer 凭据不映射为个人。
- [原服务的版本化写入](https://github.com/SUGE2016/di-user-manager/pull/2)使用单应用、单签发者管理客户端。版本由授权服务维护，独立于本地版本。发现 409 或响应不确定时须重新读取并对账。审计的操作者由可信后端提供，原服务从客户端配置取得名称和签发者。
- 隔离 PostgreSQL 16 与 HTTP 联验覆盖整组写入、过期写入、撤销、管理客户端及操作者审计、目录不可用、部门读写分离和跨部门拒绝。身份使用既有 OIDC 测试夹具。目标环境的目录对应关系、全量授权矩阵和切换窗口仍须确认。

## 切换与回退条件

1. 固定两端接口版本；验证目标部署的 IdP issuer/subject、应用 ID、角色、部门 ID 与组来源映射。
2. 以只读导出建立授权清单和校验摘要；比较允许与拒绝矩阵。部门停用、移组、撤任、注销绑定及旧权限不得被扩大。
3. 原服务精确撤销/原子更新、管理客户端范围、真实操作者审计完成；本地组来源有明确处理结果后才允许切换。
4. 切换窗口冻结授权配置写入、迁移并校验，显式启用唯一来源；保留审计和原数据备份。
5. 外部判定故障时拒绝受保护访问并报告原因。管理员决定回退时先冻结写入，将切换后变更及撤权对账到本地；不得直接恢复已过时的允许记录。

当前部署保持 local 模式。

## 单条授权撤销（#26）

di-user-manager `ba3da16` 的 `POST /v1/applications/{app}/revoke-grant` 按主体类型、签发者、主体、角色及范围精确撤权。原服务 `test_exact_scope_and_kind` 在隔离 PostgreSQL 上验证了用户与组授权相互隔离、保留其他范围、通配范围撤销和重复撤销返回 `revoked=false`。这是路由函数与数据库联验，未经过网络。

No.N+1 的本地授权保留版本冲突检查与实际操作者审计。外部授权对账使用带版本的整组更新，精确撤权的本地提交独立于上面的服务 PR。

## 依赖成本与验证证据

评估版本：No.N+1 0.7.11 / main `845b624`；di-user-manager `151dceb1a5ceae1f34a877e8f0dff5518b61202e`。access-service 使用 Python/FastAPI、psycopg/PostgreSQL 和独立 Flyway 迁移；管理 BFF/Web 为独立组件，已有服务可直接复用，未部署时需增加数据库、服务凭据及运维。仅为启动 No.N+1 不强制安装这些组件。

[18 项隔离契约结果](../evidence/access-compatibility-28.json) 包括跨部门拒绝、读写范围配对、默认拒绝、撤销后的授权集合、成员停用、撤任、本地组移除、显式组织管理员、capabilities 与资源判定差别，以及 SCIM 有效/停用用户、移组、歧义、失联、未配置和格式错误。

其中停用、撤任及本地组移除三个场景，原服务单独判定仍允许；叠加 No.N+1 业务前置条件后与本地结果一致。测试使用实际策略函数、No.N+1 临时 SQLite 和实际 SCIM 读取函数，目录 HTTP 传输用固定响应或错误替代；组合检查仅为评估样例。没有验证运行中的 PostgreSQL/HTTP 客户端、在线迁移或服务超时回退实现。

复现：

```sh
.venv/bin/python scripts/assess_access_compatibility.py --access-repo /path/to/di-user-manager --output docs/evidence/access-compatibility-28.json
```

该检验器只在显式指定外部源码目录时运行，记录外部提交和文件 SHA-256；不加入产品运行依赖或默认 CI，不复制授权服务源码。

## 版本、版权与产品授权入口

侧栏与窄屏导航抽屉底部直接显示产品版本、© ECNU 和许可状态，点击整块摘要打开统一详情抽屉，登录前也可查看。显示源码声明版本、ECNU 版权、完整中文许可与产品授权状态。

许可正文沿用现有 ECNU 文本，仅替换产品标题，见 [LICENSE.zh-CN.md](../../LICENSE.zh-CN.md)。个人及组织内部自用免费；代开发、代交付、二次分发及对外商业服务按许可另行授权。第三方材料保留各自许可。当前许可服务未接入，页面不推断商业权益或有效期；后续接入真实许可证据时再显示其范围、有效期和最近核验时间。
