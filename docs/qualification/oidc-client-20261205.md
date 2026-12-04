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

## 未完成条件

统一 hqit IdP 的 RS256/JWKS 运行入口、No.N1 客户端注册和真实账号浏览器联调待交付，#8 保持开放。协议夹具不替代这一验收条件。
