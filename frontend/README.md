# No.N1 Web

独立数字员工服务平台，站点根路径 `/`，API `/api/v1`。开发代理连接 `127.0.0.1:13593`。

```sh
npm ci
npm run dev -- --host 0.0.0.0 --port 13592
npm test
npm run build
```

产物 `dist` 使用 SPA 回退；部署示例见 `../deploy/non1/nginx.conf`。组织与员工权限由服务端复核，菜单状态不授予权限。未开放模块保留占位入口。
