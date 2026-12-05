# No.N1 0.7.8 登录客户端验证

## 自动测试

Authlib 1.9.11；Python 3.12；8 组 OIDC 变更测试全部通过。

```bash
PYTHONPATH=applications/workforce-registry/src .venv/bin/python -m unittest discover -s applications/workforce-registry/tests -p test_oidc_login.py -v
```

覆盖签名、issuer/audience/nonce、S256、有效期、浏览器 state 绑定、缺少授权码、回调单次消费、未知主体拒绝、UserInfo 撤销/失联/主体不匹配、CSRF、退出、进程重启后会话、operator 停用、部门只读范围与原 Bearer 入口。ID Token 声称 `nonce_supported=false` 时仍校验 nonce。

前端 `npm run build` 和 `npx eslint src/apps/workforce/WorkforcePage.tsx` 通过。整体回归留到验收阶段。

## 浏览器

隔离的合成协议夹具复用真实 No.N1 API、Authlib 和已构建前端；不使用客户账号或客户数据。

账号登录跳转、授权码返回原路由、应用权限映射、带 CSRF 的企业设置提交、刷新保留会话、退出后清除工作台及刷新不恢复登录均通过。夹具与临时页面在检查后停止。

## 当前环境

开发 API 已更新；业务快照比对一致：迪特西 7 个部门、3 个待配置员工档案、0 条工作记录。运行任务为空时重启。现有凭据入口继续可用。

## 真实统一 IdP 联调

直接连接 Panelion `hqit-IdP-OIDC/` 唯一源码构建的现有服务。Discovery 声明 RS256/JWKS、client_secret_basic 和标准 UserInfo；No.N1 注册为独立机密客户端，回调为 `/api/v1/auth/callback`，不获目录管理权限。

真实浏览器验证通过：

- 已有 IdP SSO 会话返回原员工页面，映射原 `local-admin`，显示迪特西的三个员工草稿。
- 真实未映射账号输入正确密码后仍被 No.N1 拒绝。
- “更换账号登录”发起标准 `prompt=login`，可重新输入管理员账号密码并进入工作台。
- 刷新后会话保持；退出后刷新仍要求登录。
- 临时 60 秒会话自然到期后清除工作台并显示重新登录提示；该轮配置上限为 3600 秒，实际会话受提供方 5 分钟令牌约束；当前已接入自动续期，见[续期验证](oidc-renewal-20261205.md)。

本次新增的两组变更测试覆盖精确开发 Origin 白名单及重认证参数；前端构建和变更文件 ESLint 通过。上轮 8 组协议和权限测试证据复用，未运行整体回归。

部署前无活跃任务，配置已备份；业务快照比对保持一致。未修改统一 IdP 源码、用户密码或客户业务数据。No.N1 没有复制身份服务，统一模块发布归原仓库负责。PR #21 完成客户端及本地真实联调，企业供应商联验仍属于 #11。
