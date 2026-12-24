# Mirelia

**Mirelia**（源文件后缀 `.mirs`）是一门**零内置函数、以代码级内联汇编为根基、已实现完全自举（Self-Hosting）**的系统级编程语言，配套完整工具链三件套：
- **`mireliac`**：自举编译器 + 内置 ARM64 汇编器 + LLVM IR 后端 + 内置 LSP 语言服务器
- **`ccb`**：Cross-platform Code Builder（Cargo 风格包管理、多平台组装构建与彩色进度条 CLI）
- **`ctmd`**：Compiler & Target Manager Distribution（`rustup` 风格编译器与交叉编译 Target 管理器）

## 快速安装（通过 CTMD）

### macOS（Apple Silicon） / Linux（x86_64 & ARM64）

```bash
curl -fsSL https://raw.githubusercontent.com/FireGuo1145/Mirelia/main/scripts/install-ctmd.sh | sh
```

安装完成后按提示将 `~/.mirelia/bin` 加入 `PATH`：

```bash
export PATH="$HOME/.mirelia/bin:$PATH"
```

### Windows（PowerShell，自动识别 x86_64 / ARM64）

```powershell
irm https://raw.githubusercontent.com/FireGuo1145/Mirelia/main/scripts/install-ctmd.ps1 | iex
```

### Windows（CMD）

```cmd
powershell -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/FireGuo1145/Mirelia/main/scripts/install-ctmd.ps1 | iex"
```

> 可选环境变量：`CTMD_VERSION=<tag>` 指定安装版本、`CTMD_HOME=<dir>` 自定义安装目录、`CTMD_NO_TOOLCHAIN=1` 仅安装 `ctmd` 本体。

### 安装后快速上手

```bash
# 查看当前工具链与全部可用 Target（5 个 OS 目标 + 4 个裸机/WASM 目标）
ctmd show
ctmd target list

# 按需安装交叉编译 Target（例如 Linux / Windows / RISC-V / WebAssembly）
ctmd target add x86_64-linux
ctmd target add x86_64-windows
ctmd target add wasm32-unknown-unknown

# 使用 CCB 创建、运行与跨平台构建项目
ccb new hello_app
cd hello_app
ccb run
ccb build --release --target x86_64-linux
ccb build --release --target x86_64-windows
```

## 核心特点

- **零内置函数（Zero Builtins）**：编译器不内置 `print`、`syscall`、`memcpy`、`alloc` 或任何隐式运行时函数，标准库最底层 100% 为内联汇编。
- **模块化（`import` / `export`）**：文件即模块（`.mirs`），显式导入导出，默认符号私有。
- **Go 风格双返回值错误处理（`-> (T, Error)`）**：支持 `return (val, err);` 与 `let/var (v, err): (T, Error) = ...;` 解构（含 `_` 忽略符），零异常开销，标准库 `std/err`、`std/fs`、`std/net`、`std/http`、`std/async` 全面采用双返回值错误处理。
- **异步 `Promise` / `await` 与有栈协程**：基于 `naked fn` ARM64 硬件上下文切换（`std/coro`）与内核 `kqueue` 事件循环（`std/async`），支持 `let (v, err): (i64, Error) = await p;` 并发调度与非阻塞定时器。
- **结构体与类（`struct` / `class`）**：支持字段、静态方法（`static fn`）与实例方法（`self`），**所有成员、方法、静态方法与命名空间访问统一使用 JS 风格点号 `.`（无 `::`）**。
- **外部库交互（FFI）**：支持 `extern "C" fn ...;`、`export(link_name = "...")` 双向 C ABI 互操作与外部 `.o` / `-l` 链接。
- **双模式内联汇编**：结构化 `asm [volatile] { ... : out(...) : in(...) : clobber(...) }` 与零序言/尾声的 `naked fn`。
- **双后端支持（`--backend asm` / `--backend llvm`）**：默认直出原生汇编以获得极速编译与零黑盒控制；可选 `--backend llvm --opt O2` 生成带 `nobuiltin` 属性的纯文本 LLVM IR（`.ll`），在不破坏“零内置函数”的前提下获得 LLVM `-O2/-O3` 工业级优化。
- **可插拔目标平台架构（Per-Target PAL，`targets/<triple>/`）**：所有 OS / CPU 底层差异（syscall vs Win32 API、BSD/Linux/Winsock `sockaddr_in`、页内存、进程、协程上下文）全部隔离在独立的 `targets/<triple>/` 目录中；上层 `std/` 通过 `"target/..."` 语义化原语导入，同一份业务代码（乃至编译器自身）无需修改即可跨平台编译，并支持 `mireliac target list` / `mireliac target check <triple>` 管理已安装目标（为后续 Windows `x86_64-windows` 与目标安装/卸载铺路）。
- **完全自举（Self-Hosting）**：[compiler_mirs/mireliac.mirs](compiler_mirs/mireliac.mirs) 已通过内置 ARM64 Mach-O `.o` 汇编器固定点等价验证，且可直接交叉编译自身为 Linux `x86_64` ELF64 目标文件。

## 目录结构

- `docs/SPEC.md`：Mirelia 语言设计规范文档
- `compiler/mireliac.py`：Stage-0 引导编译器（Python，支持 `aarch64-macos` 与 `x86_64-linux`）
- `compiler_mirs/`：Mirelia 自举编译器（纯 `.mirs` 实现，零 libc 调用）
  - `compiler_mirs/token.mirs`：词法分析器（带行号跟踪）
  - `compiler_mirs/asm_arm64.mirs`：内置 ARM64 汇编器 + Apple Mach-O 64-bit `.o` 目标文件生成器
  - `compiler_mirs/lsp.mirs`：内置语言服务器（JSON-RPC 2.0 over stdio，通过 `mireliac lsp` 启动）
  - `compiler_mirs/mireliac.mirs`：模块加载器、类型/符号表、ARM64 / x86_64 / LLVM IR 后端、数据驱动 `target.json` 交叉编译驱动
- `ccb/`：**CCB (Cross-platform Code Builder)** — 独立 Cargo 风格包管理与组装构建工具（`ccb new/init/add/remove/install/list/build/run/test/clean`，带彩色输出与进度条，自身由 `ccb/mirelia.json` 组织构建）
- `ctmd/`：**CTMD (Compiler & Target Manager Distribution)** — 独立 `rustup` 风格工具链与 Target 管理器（`ctmd show/install/update/default/toolchain/target/which/check/self update`，自身由 `ctmd/mirelia.json` 组织构建）
- `scripts/`：跨平台一键安装脚本（`install-ctmd.sh` for macOS/Linux、`install-ctmd.ps1` for Windows PowerShell）
- `targets/`（9 个可插拔目标平台目录，每个目录自包含 `target.json` 与 PAL 实现）：
  - 宿主 OS 目标：`aarch64-macos`、`x86_64-linux`、`aarch64-linux`、`x86_64-windows`、`aarch64-windows`
  - Freestanding / Unknown 目标：`x86_64-unknown-none`、`aarch64-unknown-none`、`riscv64-unknown-none`、`wasm32-unknown-unknown`
- `std/`（跨平台、零内置函数标准库，底层统一委托给 `"target/..."` PAL）：
  - `std/sys/darwin_arm64.mirs` & `std/sys/linux_x86_64.mirs`：完整系统调用族（文件/目录/进程/内存/时间/套接字/kqueue/epoll）
  - `std/cpu.mirs` & `std/cpu_x86_64.mirs`：AArch64 与 x86_64 CPU 硬件原语
  - `std/rt.mirs` & `std/rt_linux.mirs`：macOS ARM64 与 Linux x86_64 的 `naked fn _start`（捕获 `argc`/`argv`）
  - `std/mem.mirs`：`memset`/`memcpy`/`memcmp`、`PageBlock`、`Arena` 与 `HeapAllocator`（Free-List 小对象 `alloc`/`free` 复用分配器）
  - `std/vec.mirs`：`Vec` 自动扩容动态数组类
  - `std/map.mirs`：`StrMap` 字符串键哈希表类
  - `std/str.mirs`：字符串工具与自动扩容 `StringBuilder` 类
  - `std/err.mirs`：`Error` 错误值结构体（Go 风格双返回值错误处理）
  - `std/fs.mirs`：`Fs` 文件读写与 `ReadResult` 结构体（返回 `(T, Error)`）
  - `std/proc.mirs`：`Process` 子进程执行（基于 `fork`/`execve`/`wait4`）
  - `std/time.mirs`：`Time` 与 `Instant` 时间戳与耗时测量（基于 `gettimeofday`）
  - `std/json.mirs`：`JsonWriter` 与 `JsonParser` 轻量级 JSON 序列化与解析
  - `std/env.mirs`：`Args` 命令行参数类
  - `std/io.mirs`：`File` 类抽象与标准输入输出函数
  - `std/net.mirs`：网络套接字标准库（`IpAddrV4`、`TcpListener`、`TcpStream`、`UdpSocket`，返回 `(T, Error)`）
  - `std/http.mirs`：HTTP/1.1 协议标准库（`HttpServer`、`HttpClient`、`HttpRequest`、`HttpResponse`，返回 `(T, Error)`）
  - `std/coro.mirs`：有栈协程底层 ARM64 硬件上下文切换（`naked fn coro_switch` / `coro_trampoline`）
  - `std/async.mirs`：JS 风格 `Promise` 与 `kqueue` 驱动的 `EventLoop`（`spawn`、`sleep_ms`、`wait_readable`、`yield_now`、`await_promise`）
  - `std/async_http.mirs`：单线程零 `fork` 并发 `AsyncHttpServer` 与 `AsyncHttpClient`
  - `std/math.mirs`：`Vec2` 结构体与整数数学函数
  - `std/rt.mirs`：`naked fn _start`（捕获 `argc`/`argv`）、`exit`、`panic`
- `examples/`：`hello.mirs`、`stdlib_demo.mirs`、`oop_demo.mirs`、`ffi_demo.mirs`、`std_collections_demo.mirs`、`error_demo.mirs`、`net_demo.mirs`、`http_demo.mirs`、`async_demo.mirs`、`syntax_p2_demo.mirs`、`async_http_demo.mirs`、`p4_stdlib_demo.mirs`、`hello_linux.mirs`

## 自举编译与验证（macOS ARM64）

```bash
# Stage 0 (Python) -> Stage 1 (原生 ARM64 Mirelia 编译器，零 libc)
python3 compiler/mireliac.py compiler_mirs/mireliac.mirs -o build/mireliac_stage1.s --build build/mireliac_stage1

# Stage 1 -> Stage 2 (Mirelia 编译自己)
./build/mireliac_stage1 compiler_mirs/mireliac.mirs -o build/mireliac_stage2.s
clang -nostdlib -e _start -lSystem build/mireliac_stage2.s -o build/mireliac_stage2

# Stage 2 -> Stage 3 (固定点自举等价验证)
./build/mireliac_stage2 compiler_mirs/mireliac.mirs -o build/mireliac_stage3.s
diff -q build/mireliac_stage2.s build/mireliac_stage3.s

# 使用纯 Mirelia 自举编译器（无需 Python）的 LLVM IR 后端 (-O2 优化，依然零 libc / 零内置函数)
./build/mireliac examples/oop_demo.mirs --backend llvm -o build/m_oop.ll
clang -nostdlib -e _start -lSystem -O2 -fno-builtin -Wno-override-module build/m_oop.ll -o build/m_oop
./build/m_oop

# 使用内置 ARM64 汇编器直接生成 Mach-O .o 并自举（无需外部汇编器！）
./build/mireliac compiler_mirs/mireliac.mirs -o build/mireliac_self1.o --build build/mireliac_self1
./build/mireliac_self1 compiler_mirs/mireliac.mirs -o build/mireliac_self2.o
diff -q build/mireliac_self1.o build/mireliac_self2.o

# 包管理（去中心化 Git 拉取 + 全局共享缓存 ~/.mirelia/pkg/mod + mirelia.json / mirelia.lock）
./build/mireliac init github.com/FireGuo1145/myapp --entry src/mod.mirs --root src
./build/mireliac add github.com/alice/mirs-crypto@v0.1.0
./build/mireliac add --local github.com/alice/mirs-crypto ../local-crypto
./build/mireliac list
./build/mireliac install
./build/mireliac remove github.com/alice/mirs-crypto

# 启动内置语言服务器（与编译器单二进制集成，供 VS Code 插件通过 stdio 调用）
./build/mireliac lsp

# 查看 / 检查已安装的目标平台
./build/mireliac target list
./build/mireliac target check aarch64-macos
./build/mireliac target check x86_64-linux

# 同一份跨平台代码（乃至自举编译器自身）直接交叉编译为 Linux x86_64 ELF64！
./build/mireliac examples/hello.mirs --target x86_64-linux -o build/hello_linux.s
./build/mireliac examples/oop_demo.mirs --target x86_64-linux --backend llvm -o build/oop_linux.ll
./build/mireliac compiler_mirs/mireliac.mirs --target x86_64-linux --backend llvm -o build/mireliac_linux.ll
clang -target x86_64-unknown-linux-gnu -O2 -c build/mireliac_linux.ll -o build/mireliac_linux.o
```
