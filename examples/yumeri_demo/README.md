# Yumeri Framework Demo (`examples/yumeri_demo`)

演示 **Yumeri Framework**（[packages/yumeri/](../../packages/yumeri/mirelia.json)）的完整 Express 风格能力：
- HTTP 路由（`get` / `post` / `put` / `delete` / `patch` / `all`）
- 动态参数（`/api/users/:id`）与通配符（`/files/*`）
- 模块化子路由（`Router` + `app.mount("/api", api)`）
- 全局中间件（`logger_mw`、`cors_mw` 含 `OPTIONS` 204 预检）与前缀作用域中间件（`app.use_prefix("/admin", admin_auth_mw)` 401 短路）
- `req.query`、`req.header`（大小写不敏感）、`req.cookie`、`req.json_i64`
- `res.status`、`res.set_header`、`res.cookie`、`res.html`、`res.json`、`res.redirect`、`res.send_file`
- 静态文件服务（`app.serve_static("/static", "./public")` 含 `..` 路径穿越 403 防护与 MIME 识别）
- 自定义 404（`app.not_found`）

## 运行方式

```bash
cd examples/yumeri_demo
../../build/mireliac server.mirs --std-dir ../../std --targets-dir ../../targets -o server.o
ld -arch arm64 -platform_version macos 14.0.0 14.0.0 \
  -syslibroot /Library/Developer/CommandLineTools/SDKs/MacOSX.sdk \
  -lSystem -e _start -o server server.o
./server
```
