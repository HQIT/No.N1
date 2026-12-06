# No.N+1

### 数字员工服务平台 · 企业的第 N+1 个部门

从组织和岗位出发，创建数字员工，验证能力，交付工作，复核可追溯成果。No.N+1 面向企业协作，使用 [DiOS](https://github.com/HQIT/DiOS) 提供的执行、授权、恢复与证据能力。

[岗位与权限](docs/design/job-role-mapping-10.md) · [人工介入接口](docs/design/human-intervention-15.md) · [工作与成果 API](docs/design/work-api-14.md) · [岗位、模板与员工](docs/design/jobs-templates-employees.md) · [员工生命周期与批量创建](docs/design/employee-lifecycle.md) · [企业初始化](docs/design/enterprise-initialization.md) · [组织与员工](docs/design/non1-management-36-37.md) · [部门权限](docs/design/department-access.md) · [标准互联与集成](docs/design/enterprise-directory-integration.md) · [部署](applications/workforce-registry/README.md) · [WBS 与开发计划](https://github.com/HQIT/No.N1/issues/1)

## 近期能力接入

[#28 授权复用评估](docs/design/access-service-compatibility-28.md) 已形成兼容性结论：现有服务可复用，接入需补齐组来源、授权更新和审计契约。首批保持现有权限，下一步接 [#26 工作空间与资料](https://github.com/HQIT/No.N1/issues/26)、[#27 知识来源与成果引用](https://github.com/HQIT/No.N1/issues/27)。工作空间和知识来源检索页面已开放；[范围、复用依据与菜单安排](docs/planning/capability-integration-plan.md)。

业务人工介入入口由客户应用提供，工作详情保留状态与记录，主导航已撤下独立审批占位。Studio 独立用途待明确，暂保留占位；岗位和员工配置继续使用现有入口。

## 从企业开始

每套 No.N+1 服务一家企业。新安装业务数据为空，管理员首次登录后初始化企业根组织，再建立部门、成员和数字员工；左侧显示当前企业，不提供多租户或组织切换。企业改名保留稳定身份和历史。成员支持一个主部门与多个兼任部门，保留唯一身份，企业人数按人去重；[任职权限与 E2AG 衔接](docs/design/member-affiliations.md)。

```mermaid
flowchart LR
 I[安装空实例] --> O[初始化企业根组织]
 O --> D[建立部门与成员]
 D --> E[创建数字员工]
 E --> G[DiOS / E2AG 受控执行]
```

## 接入企业已有人员目录

在“组织与成员 → 目录互联”读取标准 SCIM 用户和组，预览新增、变更、停用及冲突，确认后同步到当前企业。部门与兼任关系通过显式映射维护，来源字段只读，历史记录可追溯。缺页、来源变化或本地冲突会阻止应用，失败可重试。

```mermaid
flowchart LR
 S[企业 SCIM 目录] --> P[同步预览与冲突检查]
 P --> C[管理员确认]
 C --> O[部门 · 真人成员 · 兼任关系]
 O --> H[来源与同步历史]
```

统一 IdP 负责账号登录，No.N+1 负责组织和应用权限，DiOS / E2AG 负责执行授权。没有外部目录时继续使用本地组织管理。[配置、字段映射与恢复契约](docs/design/enterprise-directory-integration.md#scim-目录预览与确认同步9) · [变更点验证](docs/qualification/scim-directory-9.md)

## 岗位清楚，权限明确

成员可在多个部门兼任，并分别关联岗位目录。“组织管理 → 用户组与权限”复用本地组和已同步的 SCIM 组，将已登记登录身份关联企业成员，配置组织管理员、部门管理员或只读角色。

销售可管理、研发只读可以同时配置，角色与部门范围成对生效。移出组、撤任或停用成员后，后续请求重新计算权限；页面操作与 API 使用同一范围。岗位描述职责，权限角色决定操作，DiOS 执行授权由独立链路校验。[模型、配置与接口](docs/design/job-role-mapping-10.md)。

## 一项工作如何落地

在“工作与成果 → 工作列表”创建目标，分派数字员工，跟踪执行并下载成果。完成条件可选成果校验通过后完成或客户应用中的人工确认；退回返工和失败重试保留原工作 ID、历轮 Run 与成果。右侧抽屉查看完整历史，列表按部门、员工、状态和标题筛选。

人工介入由客户应用提供业务入口，No.N+1 提供接管、等待、回复与归还 API，关联工作和历轮成果；DiOS/E2AG 校验取消、恢复准入和工具审批。未确认旧执行终止时持续等待，人工回复后显式启动新一轮。 独立人工身份批准后执行一次，拒绝和撤权均阻止工具执行，重复回复保留同一结果。[查看联验](docs/evidence/human-approval-api-20261205.json)。

```mermaid
flowchart LR
 W[创建工作] --> A[分派数字员工]
 A --> R[DiOS 受控执行]
 R --> V[成果校验]
 V --> C[满足完成条件]
 V --> H[人工确认]
 H --> C
 H -->|退回| N[新轮次 · 保留旧成果]
 N --> R
```

迪特西等客户应用通过工作 API 接入，在上层定义业务表单与流程。No.N+1 管理工作记录和员工，DiOS 管理执行和 E2AG；统一 IdP 负责登录。[接口、状态及历史规则](docs/design/work-api-14.md)。

组织管理提供部门导航、上下级调整、负责人配置、人员搜索与调动。创建与编辑统一在右侧抽屉完成，表单独立滚动、保存操作固定在底部。部门和成员可删除到回收站并恢复，关联引用由服务端保护。组织管理员管理全局，部门管理员在获准范围管理成员和数字员工，只读账号查看同范围历史与成果。数字员工使用独立身份和岗位模板，经过真实试运行再启用；工作、运行和成果保持关联，停用沿 E2AG 链路撤销执行权限。

数字员工可先建立“待配置”档案，明确岗位、职责、预期成果和所需资料；配置真实执行能力并完成受控试运行后启用，无需指定真人负责人。人工介入的对象、渠道与流程由企业配置或外部系统提供。

## 一个岗位，多名独立员工

岗位定义共同职责与任职要求，岗位模板保存默认配置，数字员工拥有独立身份与工作历史。左侧“员工管理”包含数字员工、岗位、岗位模板三个独立页面，岗位与模板更新不自动改写已有员工。

从同一岗位模板批量创建，例如五名 Java 程序员。每名员工有独立执行身份、会话、任务与成果；可以一起派工，也可以分别编辑、停用和删除。编辑、配置与历史使用右侧抽屉，删除进入回收站，恢复后保持停用。

```mermaid
flowchart LR
 J[岗位：Java 程序员] -->|适用岗位| T[岗位模板：Java 开发配置]
 J -->|任职| A
 T --> A[程序员 01]
 T --> B[程序员 02]
 T --> C[程序员 03]
 T --> D[程序员 04]
 T --> E[程序员 05]
 A & B & C & D & E --> G[DiOS · 独立身份与会话 · E2AG 授权]
```

批量创建需要相应数量的可用执行身份；实际并发受 Worker 容量和预算约束。五个独立进程与会话的同时执行已用确定性程序验证。实际 Java 编程需配置相应 Agent、模型及工具。[标准依据、生命周期与 API](docs/design/employee-lifecycle.md)

## 配置可复用，历史可追溯

管理员在岗位模板抽屉中配置职责、服务对象、工作类型、能力与知识引用，以及 DiOS 执行配置。保存生成不可变版本，已有员工继续使用各自的配置快照。员工历史展示配置版本、Run、执行尝试、模型会话及产物指纹，查询不会重新派发任务。

```mermaid
flowchart LR
 T1[模板 v1] --> E1[员工独立配置 v1]
 T1 -->|编辑保存| T2[模板 v2]
 E1 --> R[Run]
 R --> A[执行尝试 / Worker / 会话]
 A --> F[关联产物 / SHA-256]
 T2 --> E2[新员工创建快照]
```

侧栏最多两级：“工作与成果”下分为工作列表与执行记录，直接执行和试运行保留独立口径。员工职责和组织回收站使用右侧抽屉，工作事件使用详情页签，目录同步记录直接列出。岗位、模板、员工各自有稳定 URL，支持浏览器前进后退；窄屏导航折叠。[模板、历史与导航契约](docs/design/template-configuration-history.md) · [管理界面布局](docs/design/management-layout.md)

## 按部门协作

登录接入复用统一 IdP：身份服务管理账号与密码，No.N+1 按稳定身份映射组织管理员、部门管理员和只读成员。已接通统一 hqit IdP 的真实账号登录与 SSO，支持服务端自动续期、空闲 30 分钟/最长 8 小时会话、退出与未授权账号换号重试；5 分钟访问令牌由统一 IdP 刷新。[登录架构与部署配置](docs/design/oidc-login.md) · [真实登录证据](docs/qualification/oidc-client-20261205.md) · [自动续期验证](docs/qualification/oidc-renewal-20261205.md)

```mermaid
flowchart LR
 A[组织管理员] --> O[组织层级与管理范围]
 O --> M[部门管理员]
 M --> P[本部门成员与数字员工]
 P --> W[试运行 / 启用 / 工作 / 停用]
 R[只读成员] --> V[获准范围的历史与成果]
 W --> G[DiOS E2AG 执行检查]
```

页面、API、工作列表和统计采用同一授权范围。直接访问外部门员工或成果地址也会被拒绝；部门关系不自动扩大执行权限。

## 架构

```mermaid
flowchart TB
 A[客户应用系统] --> N[No.N+1 数字员工服务平台]
 N -->|版本化 API / Python SDK| D[DiOS Agent OS]
 D --> I[Infrastructure · Linux / 容器 / K8s]
 D --> H[Agentic Harness 与工具]
 N --> S[平台数据库 · 组织 / 员工 / 工作项]
 D --> E[E2AG · 准入 / 执行 / 工具 / 结果授权]
```

No.N+1 与 DiOS 分别建库、部署和发布。组织、岗位、人员及工作项属于 No.N+1；执行租约、尝试、会话、工具授权和产物属于 DiOS。客户专属流程在上层应用实现，工作流引擎通过外部接口对接。No.N+1 独立维护应用定义，DiOS SDK/API 保持版本兼容。[仓库与契约边界](docs/migration/repository-split.md) · [工作与成果的职责、状态及实现范围](docs/design/workitem-14-boundary.md)

## 开始使用

主题通过紧凑图标切换浅色、深色和跟随系统；语言通过“自动 / 中 / EN”切换。默认随系统主题和浏览器语言，支持键盘方向键、悬停说明与偏好保留。

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd frontend
npm ci
npm run build
```

管理服务通过 `.venv/bin/non1-server --config /srv/non1/non1.json` 独立启动，DiOS 使用配置中的 API 地址连接。[独立开发与分层验证](docs/design/independent-development.md)。

前端产物为 `frontend/dist`，站点根路径 `/`；`/organization`、`/employees` 和 `/work` 分别提供组织、员工和工作入口。反向代理示例见 [nginx 配置](deploy/non1/nginx.conf)。管理服务使用独立配置、数据库和凭据，启动参数及模板示例见 [服务说明](applications/workforce-registry/README.md)。

当前管理员使用预置身份。员工运行与启停均通过 DiOS SDK；启停使用限定主体的管理凭据、版本检查和持久回执，断开响应后可沿原意图接续。E2AG 撤权由 DiOS 执行。[配置与恢复](docs/design/employee-lifecycle-api.md)。真实企业目录与 SSO 联验仍是开放项。当前目录桥接已覆盖已知资源的 SCIM 生命周期与权限映射，完整 HR 部门导入需要目标系统适配。

## 验证与计划

[GitHub Issues](https://github.com/HQIT/No.N1/issues/1) 统一管理 WBS、执行顺序、依赖与验收。当前管理交互及删除恢复见 [#7](https://github.com/HQIT/No.N1/issues/7)，登录见 [#8](https://github.com/HQIT/No.N1/issues/8)，标准目录互联见 [#9](https://github.com/HQIT/No.N1/issues/9)。[抽屉与删除契约](docs/design/management-interactions.md)。

默认应用 CI 使用独立测试入口，不加载 DiOS 后端。公开 SDK 固定 [DiOS 契约版本](contracts/dios.lock.json)，No.N+1 应用定义独立维护。真实执行与 E2AG 联合测试由 DiOS 仓库维护，双方接口继续按版本化契约验证。140 个原测试方法按职责分别保留，No.N+1 的应用、开发和测试代码已清除 DiOS 后端导入。当前实例以独立 API 与 Worker 运行，业务数据和原历史保留。[迁移与联验](docs/design/independent-development.md)。岗位、模板和员工边界的 33 项后端回归、16 项前端测试、构建、Lint 与浏览器路径通过，[验证证据](docs/evidence/job-catalog-20261204.json)。既有原生五进程/E2AG 和目录桥接证据沿用；真实业务、SSO、外部目录及主体管理 API/SDK 替换分别在原任务中验收。

[组织与身份 #2](https://github.com/HQIT/No.N1/issues/2) · [数字员工 #3](https://github.com/HQIT/No.N1/issues/3) · [WorkItem #4](https://github.com/HQIT/No.N1/issues/4) · [运营 #5](https://github.com/HQIT/No.N1/issues/5)

## 版本、版权与许可

侧栏与窄屏导航底部直接显示产品版本、© ECNU 和许可状态；点击摘要查看完整版权及许可详情。产品授权状态当前显示“许可服务未接入”，账号操作权限仍由“用户组与权限”管理。

版权主体为华东师范大学（ECNU）。个人及组织内部自用免费；代开发、代交付、二次分发和对外商业服务须另行取得书面授权。完整条款见 [源码使用许可](LICENSE.zh-CN.md)，第三方材料沿用各自许可。

### 工作空间

工作空间按部门组织资料引用、数字员工、工作及成果，支持创建、编辑、归档和恢复。空间抽屉可直接查看已关联工作的多轮成果；工作详情可反查空间。资料通过 DiOS 公开 SDK 按固定版本读取并校验，空间权限与来源权限同时生效。[接口与分层](docs/design/workspaces-26.md)。知识来源检索由 #27 接续，记忆不在首批范围。

体验入口：工作空间中的“示例 · 资料核验空间”关联示例员工、输入资料和已完成工作，可下载真实 Worker 成果；岗位、模板、成员与权限页面提供对应示例。[示例说明](examples/workspaces/README.md)。

### 知识库

知识库管理员工可参考的资料。打开“示例 · 输入边界知识”，搜索“空列表”查看内容和出处；工作空间和工作详情支持就地检索。打开工作“示例 · 员工检索与出处核验”，可查看已完成成果及员工工具的检索出处，按轮次保留版本和位置。来源撤权后隐藏受限详情。[使用方法与接口](docs/design/knowledge-27.md)。
### 企业资料与知识库

企业共享资料在 No.N+1 管理，客户业务资料保留来源应用的维护权；解析、embedding 与 recall 等通用能力由 DiOS 提供。现有来源检索和成果出处见 #27；上传、版本与归档按 [#32](https://github.com/HQIT/No.N1/issues/32) 推进，能力和实现状态见 [分层设计](docs/design/knowledge-layering.md)。

知识库现支持通过“添加资料”上传文件、选择空间和使用员工，打开原文或下载；已上传文件与可检索来源分别显示，当前上限 1 MiB。[上传使用与接口](docs/design/document-upload-32.md)。

### 资料版本与恢复

知识库支持上传新版本、查阅和下载历史版本、归档，以及回收站删除/恢复。成果引用固定到原版本；权限检查同时覆盖资料和工作空间中的关联入口。文件通过 DiOS 的标准 S3 适配存储，版本与恢复不依赖具体 S3 产品的专有功能。

![资料版本记录](docs/images/knowledge-document-versions.png)

[资料管理与接口](docs/design/document-upload-32.md)。Embedding、召回和排序方案仍需先讨论确认。


外部资料可在详情的“来源”页登记来源系统、原编号和版本，并通过“前往来源系统维护”打开原系统。企业自有资料继续在本平台管理，外部资料保持来源系统维护权。
