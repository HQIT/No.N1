# 取消最后一个应用授权后的工作台验证

2026-12-15 · No.N+1 0.7.11，隔离数据库、合成身份、Chrome 桌面双会话。只验证工作台收到拒绝后的处理。服务端授权规则保持原样。

## 复现与处理

1. 在组织与成员中建立研发部和示例成员。在用户组与权限中新建本地组、添加该成员、授予研发部只读权限，再到登录身份中[关联测试账号](../evidence/access-revocation-20261215/mapping.png)。
2. 用第二个浏览器上下文登录被关联的账号。确认[仅可见研发部，没有写入操作](../evidence/access-revocation-20261215/reader.png)。管理员删除该组最后一条授权，第二个上下文刷新组织页。
3. 本次修改前，服务端已拒绝状态请求，页面仍保留[之前的部门和成员](../evidence/access-revocation-20261215/revoked.png)。修改后，收到 HTTP 403 且错误为 `NO_APPLICATION_ACCESS` 时，工作台复用会话清理逻辑，删除本地身份、业务快照及抽屉状态，显示[拒绝提示和登录入口](../evidence/access-revocation-20261215/revoked-refresh.png)。单项操作被拒保留会话。没有改变服务端会话或身份提供方的登录状态。
4. 重新授权，换用岗位模板页。点击刷新，在浏览器拦截并暂存已成功返回的状态响应。管理员再次撤销最后一条授权。只读成员点击查看配置与历史，收到 403 后放行之前的 200。页面[保持拒绝提示](../evidence/access-revocation-20261215/revoked-fixed.png)，无部门、成员或模板。浏览器断言通过。响应等待由测试控制，数据与状态码由实际服务提供。

[只读上下文请求](../evidence/access-revocation-20261215/scoped.jsonl)按浏览器收到响应的顺序记录方法、相对路径和状态码。前两次登录为复现与中间检查，最后两次登录分别验证刷新和延迟响应。该检查不涉及主动推送撤权、部分部门范围收缩或真实企业身份服务。

在前端目录执行 `node --test tests/session-boundary.test.mjs`，覆盖失效、全局与单项拒绝、旧会话成功和拒绝响应。[两项通过](../evidence/access-revocation-20261215/test.txt)。在[证据目录](../evidence/access-revocation-20261215/)运行 `shasum -a 256 -c sha256.txt` 校验文件。
