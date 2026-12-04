# No.N1

### 数字员工服务平台 · 企业的第 N+1 个部门

从组织和岗位出发，创建数字员工，验证能力，交付工作，复核可追溯成果。No.N1 面向企业协作，使用 [DiOS](https://github.com/HQIT/DiOS) 提供的执行、授权、恢复与证据能力。

[组织与员工](docs/design/non1-management-36-37.md) · [部门权限](docs/design/department-access.md) · [OA / HR 对接](docs/design/enterprise-directory-integration.md) · [部署](applications/workforce-registry/README.md) · [任务计划](docs/planning/capability-wbs.md)

## 一项工作如何落地

```mermaid
flowchart LR
 O[组织与负责人] --> E[创建数字员工]
 E --> T[试运行与成果核验]
 T --> P[启用员工]
 P --> W[发起工作]
 W --> R[成果复核 / 退回返工]
 R --> H[历史与证据]
```

组织管理提供部门导航、上下级调整、负责人配置、人员搜索与调动。组织管理员管理全局，部门管理员在获准范围管理成员和数字员工，只读账号查看同范围历史与成果。数字员工使用独立身份和岗位模板，经过真实试运行再启用；工作、运行和成果保持关联，停用沿 E2AG 链路撤销执行权限。

## 按部门协作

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
 A[客户应用系统] --> N[No.N1 数字员工服务平台]
 N -->|版本化 API / Python SDK| D[DiOS Agent OS]
 D --> I[Infrastructure · Linux / 容器 / K8s]
 D --> H[Agentic Harness 与工具]
 N --> S[平台数据库 · 组织 / 员工 / 工作项]
 D --> E[E2AG · 准入 / 执行 / 工具 / 结果授权]
```

No.N1 与 DiOS 分别建库、部署和发布。组织、岗位、人员及工作项属于 No.N1；执行租约、尝试、会话、工具授权和产物属于 DiOS。客户专属流程在上层应用实现。[仓库与契约边界](docs/migration/repository-split.md)

## 开始使用

主题通过紧凑图标切换浅色、深色和跟随系统；语言通过“自动 / 中 / EN”切换。默认随系统主题和浏览器语言，支持键盘方向键、悬停说明与偏好保留。

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd frontend
npm ci
npm run build
```

前端产物为 `frontend/dist`，站点根路径 `/`；`/organization`、`/employees` 和 `/work` 分别提供组织、员工和工作入口。反向代理示例见 [nginx 配置](deploy/non1/nginx.conf)。管理服务使用独立配置、数据库和凭据，启动参数及模板示例见 [服务说明](applications/workforce-registry/README.md)。

当前管理员使用预置身份，DiOS 公共管理 CLI 承担受信管理桥接；远程管理桥接、真实企业目录与 SSO 联验仍是开放项。当前目录桥接已覆盖已知资源的 SCIM 生命周期与权限映射，完整 HR 部门导入需要目标系统适配。

## 验证与计划

跨仓库 CI 固定 [DiOS 契约版本](contracts/dios.lock.json)，验证员工生命周期、WorkItem、E2AG 撤权及目录同步。本轮部门权限及管理流程 14 项通过，含真实 Docker 执行；前端 15 项测试、构建、Lint 与浏览器路径通过。[验证证据](docs/design/evidence/department-access-20261204.json)。完整员工/WorkItem 回归由契约 CI 执行，目录桥接沿用既有 42 项验证。真实业务验收、企业 SSO 及外部目录连通性分别记录在任务中。

[组织与身份 #2](https://github.com/HQIT/No.N1/issues/2) · [数字员工 #3](https://github.com/HQIT/No.N1/issues/3) · [WorkItem #4](https://github.com/HQIT/No.N1/issues/4) · [运营 #5](https://github.com/HQIT/No.N1/issues/5)
