# Mirelia

**Mirelia**（源文件后缀 `.mirs`）是一门**零内置函数、以代码级内联汇编为根基**的系统级编程语言原型与设计规范。

## 核心特点

- **零内置函数（Zero Builtins）**：编译器不内置 `print`、`syscall`、`memcpy`、`alloc` 或任何隐式运行时函数。
- **模块化（`import` / `export`）**：文件即模块（`.mirs`），显式导入导出，默认符号私有。
- **双模式内联汇编**：
  - 结构化 `asm [volatile] { ... : out(...) : in(...) : clobber(...) }` 块
  - 零序言/尾声的 `naked fn` 裸函数（适用于 `_start`、中断处理、上下文切换）
- **结构体与类（`struct` / `class`）**：支持字段、静态方法（`static fn`）与实例方法（`self`），**所有成员、方法、静态方法与命名空间访问统一使用 JS 风格点号 `.`（无 `::`）**。
- **显式内存模型**：无 GC、无隐式堆分配，原生支持裸指针与切片（`[]u8`）。

## 目录结构

- `docs/SPEC.md`：Mirelia 语言完整设计规范文档
- `compiler/mireliac.py`：原型编译器（支持 `aarch64-macos` 与 `x86_64-linux` 汇编后端）
- `std/`（零内置函数标准库）：
  - `std/sys/darwin_arm64.mirs`：macOS ARM64 系统调用族（`syscall0/1/2/3/6`、`exit`/`read`/`write`/`open`/`close`/`getpid`/`mmap`/`munmap`）
  - `std/sys/linux_x86_64.mirs`：Linux x86_64 系统调用族（`syscall0/1/2/3/6` 及常用系统调用）
  - `std/cpu.mirs`：CPU 硬件原语（`nop`、`memory_barrier`、`load_u8`/`store_u8`、`load_u64`/`store_u64`、`clz64`、`bitrev64`）
  - `std/mem.mirs`：内存操作、`PageBlock` 结构体与 `Arena` 分配器类（`Arena.create` / `arena.alloc` / `arena.destroy`）
  - `std/str.mirs`：字节切片工具与 `StringBuilder` 类（`StringBuilder.create` / `sb.append` / `sb.append_i64`）
  - `std/math.mirs`：整数数学工具与 `Vec2` 结构体
  - `std/io.mirs`：标准 I/O 与 `File` 类抽象（`File.stdout()` / `out.writeln` / `out.write_i64`）
  - `std/rt.mirs`：运行时入口与进程控制（`naked fn _start`、`exit`、`panic`）
- `examples/`：
  - `examples/oop_demo.mirs`：`struct` / `class` 与点号 `.` 访问综合示例
  - `examples/hello.mirs`：极简 Hello World
  - `examples/stdlib_demo.mirs`：全标准库综合验证示例
  - `examples/hello_linux.mirs`：Linux x86_64 汇编生成示例

## 快速运行（macOS ARM64）

```bash
# 编译并运行全标准库综合示例
python3 compiler/mireliac.py examples/stdlib_demo.mirs -o build/stdlib_demo.s --build build/stdlib_demo
./build/stdlib_demo

# 编译并运行 Hello World
python3 compiler/mireliac.py examples/hello.mirs -o build/hello.s --build build/hello
./build/hello

# 生成 Linux x86_64 汇编
python3 compiler/mireliac.py examples/hello_linux.mirs --target x86_64-linux -o build/hello_linux.s
```
