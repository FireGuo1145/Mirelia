# Mirelia 编程语言设计规范（v0.1 Draft）

> **Mirelia** 是一门面向操作系统、裸机固件与高性能底层基础设施的**系统级编程语言**。  
> 它的核心信条是：**零内置函数（Zero Builtins）、零隐式运行时（Zero Hidden Runtime）、以代码级内联汇编为唯一底层根基（Assembly-Rooted Stdlib）**。

---

## 1. 设计哲学与核心原则

1. **零内置函数（No Builtin Functions / No Compiler Intrinsics）**
   - 编译器**不内置**任何函数（包括 `print`、`syscall`、`memcpy`、`memset`、`alloc`、`abort` 等），也不会在编译期偷偷插入对 `libc` 或隐藏运行时库（如 `compiler-rt`、`libgcc`）的调用。
   - 进程启动入口 `_start`、系统调用、原子操作、内存屏障、端口 I/O、甚至栈切换，全部由标准库以普通 Mirelia 模块的形式编写，最底层直接落到内联汇编。
   - 类型布局信息通过编译期只读属性（如 `T.size`、`T.align`）提供，不引入类似内置函数的调用语法。

2. **显式模块化（Explicit `import` / `export`）**
   - 文件即模块，模块内所有顶层声明默认私有（module-private）。
   - 仅通过 `export` 显式暴露接口，通过 `import` 显式声明依赖，不存在隐式全局作用域或 C 风格的头文件文本替换。

3. **透明的手动内存管理（Explicit Allocators, Zero Hidden Allocations）**
   - 语言本身没有 GC、没有隐式堆分配、没有隐藏的析构函数调用。
   - 提供裸指针（`*T`、`*mut T`）、多元素指针（`[*]T`）与胖指针切片（`[]T`），堆内存管理完全由标准库通过显式传入 `Allocator` 实现。

4. **一等公民级汇编嵌入（First-Class Inline Assembly）**
   - 提供**结构化 `asm` 块**（支持输入/输出寄存器约束、clobber 声明与 `volatile` 语义）和**裸函数 `naked fn`**（零序言/尾声，直通汇编器）。
   - 内联汇编是 Mirelia 代码接触 CPU 指令集与操作系统内核的唯一桥梁。

---

## 2. 词法与基础语法

Mirelia 采用现代系统语言风格（类似 Zig / Rust）：`fn` 声明函数、`let` / `var` 声明变量、类型注解在后（`name: Type`）。

### 2.1 关键字

```text
import   export   from     as
fn       naked    static   self     let      var      const
struct   class    enum     union    type
if       else     while    loop     break    continue   return
asm      volatile in       out      inout    clobber
mut      true     false    null     void     never
```

### 2.2 注释

```mirelia
// 单行注释
/* 多行注释（支持嵌套） */
/// 文档注释
```

### 2.3 变量与常量

```mirelia
let x: i64 = 42;           // 不可变绑定
var count: u64 = 0;        // 可变绑定
const SYS_WRITE: u64 = 4;  // 编译期常量（不占用运行时存储）
```

### 2.4 函数与控制流

```mirelia
fn add(a: i64, b: i64) -> i64 {
    return a + b;
}

fn clamp(val: i64, lo: i64, hi: i64) -> i64 {
    if val < lo {
        return lo;
    } else if val > hi {
        return hi;
    }
    return val;
}

fn sum_to(n: i64) -> i64 {
    var i: i64 = 0;
    var acc: i64 = 0;
    while i < n {
        acc = acc + i;
        i = i + 1;
    }
    return acc;
}
```

---

## 3. 类型系统与内存模型

### 3.1 原语类型

| 类别 | 类型 | 说明 |
| :--- | :--- | :--- |
| 无符号整数 | `u8`, `u16`, `u32`, `u64`, `usize` | 固定位宽与指针宽度 |
| 有符号整数 | `i8`, `i16`, `i32`, `i64`, `isize` | 二进制补码 |
| 浮点数 | `f32`, `f64` | IEEE 754 |
| 布尔 | `bool` | `true` / `false`（1 字节） |
| 空 / 发散 | `void`, `never` | `void` 表示无返回值；`never` 表示永不返回（如 `exit`） |

### 3.2 指针与切片

| 语法 | 含义 | 内存布局 |
| :--- | :--- | :--- |
| `*T` / `*mut T` | 指向单个 `T` 的不可变/可变指针 | 1 个机器字（`usize`） |
| `[*]T` / `[*]mut T` | 指向未知长度连续 `T` 数组的裸指针 | 1 个机器字（`usize`） |
| `[]T` / `[]mut T` | 切片（带长度视图，支持 `.ptr` 和 `.len`） | `{ ptr: [*]T, len: usize }`（2 个机器字） |

- **字符串字面量** `"hello\n"` 的类型为 `[]u8`（静态只读字节切片，编译期放入只读数据段 `.rodata` / `__TEXT,__const`）。
- 指针地址可通过 `as usize` / `as *u8` 显式转换，不存在隐式窄化或隐式指针强转。

### 3.3 结构体（`struct`）、类（`class`）与点号访问规则

Mirelia 提供 `struct` 与 `class` 两种复合抽象，且**所有成员访问、实例方法调用、静态方法调用及命名空间访问统一使用点号 `.`（JS 风格），不使用双冒号 `::`**：

- **`struct`（结构体）**：面向透明内存布局与纯值数据聚合，字段按声明顺序连续排列。
- **`class`（类）**：面向对象抽象，封装内部状态字段、静态构造方法（`static fn`）与实例方法（首个参数为 `self`，编译期自动传递实例地址以支持原地修改，零隐式堆分配）。

```mirelia
// 结构体：纯值与精确内存布局
export struct Vec2 {
    x: i64,
    y: i64,
}

// 类：状态封装 + 静态方法 + 实例方法（全部使用点号 . 访问）
export class File {
    fd: i64,

    static fn stdout() -> File {
        return File { fd: 1 };
    }

    fn writeln(self, msg: []u8) -> i64 {
        let n1: i64 = write(self.fd, msg.ptr as i64, msg.len as i64);
        let n2: i64 = write(self.fd, "\n".ptr as i64, 1);
        return n1 + n2;
    }
}

// 用户调用（全程点号 .，无 ::）
let out: File = File.stdout();
out.writeln("Hello from File class!");

var p: Vec2 = Vec2 { x: 10, y: 20 };
p.x = p.x + 5;
```

类型布局通过编译期属性访问：`Vec2.size`、`Vec2.align`，由编译器直接折叠为常量。

### 3.4 显式分配器模式（标准库约定）

语言本身没有 `new` / `delete` / `malloc`。标准库 `std/mem` 定义如下显式分配器接口：

```mirelia
export struct Allocator {
    ctx: *mut void,
    alloc_fn: fn(*mut void, usize, usize) -> *mut u8,
    free_fn: fn(*mut void, *mut u8, usize, usize) -> void,
}
```

底层 `PageAllocator` 通过调用 `std/sys` 的 `mmap` / `munmap` 系统调用（即内联汇编）向内核申请内存页，完全透明。

---

## 4. 模块系统（`import` / `export`）

Mirelia 以**源码文件**为基本模块单元，摒弃预处理器 `#include`。

### 4.1 导出（`export`）

```mirelia
// 导出常量、函数、结构体、裸函数
export const STDOUT: i64 = 1;

export fn write_fd(fd: i64, ptr: *u8, len: u64) -> i64 {
    // ...
}

// 显式指定底层链接器符号名（用于 _start、中断向量或 FFI）
export(link_name = "_start")
naked fn entry() -> never {
    // ...
}

// 重导出其他模块的符号
export { syscall3, exit } from "./sys/darwin_arm64.mirs";
```

### 4.2 导入（`import`）

```mirelia
// 1. 具名导入（推荐）
import { write_fd, STDOUT } from "std/io";

// 2. 带别名的具名导入
import { syscall3 as sys3 } from "std/sys/darwin_arm64";

// 3. 命名空间导入
import * as io from "std/io";
// 使用方式：io.write_fd(io.STDOUT, ptr, len)
```

### 4.3 模块解析与符号修饰（Name Mangling）

- 相对路径（`"./foo.mirs"` / `"../bar.mirs"`）相对于当前文件解析。
- 标准库路径（`"std/io"`）在编译器的标准库搜索根目录下查找 `std/io.mirs`。
- 除非声明了 `export(link_name = "...")`，所有导出的函数都会按模块路径自动生成唯一符号名（如 `std/io.mirs` 中的 `write_fd` 生成 `mirelia__std_io__write_fd`），彻底避免全局链接符号冲突。
- 编译器对模块依赖图做拓扑排序，禁止循环依赖（或仅允许类型引用）。

---

## 5. 内置汇编嵌入规范（核心机制）

由于 Mirelia **不内置任何函数**，内联汇编是一等公民语言特性，分为两种形式：

### 5.1 结构化内联汇编块：`asm`

语法结构：

```ebnf
asm_stmt := "asm" ["volatile"] "{"
                template_string+
                [ ":" output_list ]
                [ ":" input_list  ]
                [ ":" clobber_list ]
            "}"

output_operand := ("out" | "inout") "(" reg_name ")" ident
input_operand  := "in" "(" reg_name ")" expr
clobber_item   := "clobber" "(" string_lit ("," string_lit)* ")"
```

#### 语义规则
1. **`volatile`**：告知编译器该汇编块具有外部可见副作用（如触发系统调用、读写硬件寄存器、修改内存映射 I/O），**禁止**优化器将其消除、合并或跨副作用重排。
2. **输入子句（`in("reg") expr`）**：编译器在汇编模板执行前，将 `expr` 求值并加载到指定物理寄存器 `reg`。
3. **输出子句（`out("reg") var` / `inout("reg") var`）**：汇编模板执行完毕后，编译器将指定物理寄存器 `reg` 的值写回局部变量 `var`。
4. **破坏列表（`clobber(...)`）**：声明汇编块会隐式修改的寄存器或状态：
   - 具体寄存器名（如 `"rcx"`, `"r11"`, `"x16"`）
   - `"memory"`：汇编可能读写任意内存（作为编译器内存屏障）
   - `"cc"`：汇编会修改 CPU 条件标志位（flags / NZCV）

#### 示例：macOS ARM64 系统调用（`std/sys/darwin_arm64.mirs`）

```mirelia
export const SYS_EXIT: i64 = 1;
export const SYS_WRITE: i64 = 4;

export fn syscall3(num: i64, a0: i64, a1: i64, a2: i64) -> i64 {
    var ret: i64 = 0;
    asm volatile {
        "svc #0x80"
        : out("x0") ret
        : in("x16") num,
          in("x0") a0,
          in("x1") a1,
          in("x2") a2
        : clobber("memory", "cc")
    }
    return ret;
}
```

#### 示例：Linux x86_64 系统调用（`std/sys/linux_x86_64.mirs`）

```mirelia
export const SYS_WRITE: i64 = 1;
export const SYS_EXIT: i64 = 60;

export fn syscall3(num: i64, a0: i64, a1: i64, a2: i64) -> i64 {
    var ret: i64 = 0;
    asm volatile {
        "syscall"
        : out("rax") ret
        : in("rax") num,
          in("rdi") a0,
          in("rsi") a1,
          in("rdx") a2
        : clobber("rcx", "r11", "memory", "cc")
    }
    return ret;
}
```

### 5.2 裸函数：`naked fn`

当编写操作系统引导入口 `_start`、中断处理例程（ISR）或协程上下文切换时，不能允许编译器自动插入栈帧序言（prologue）和尾声（epilogue）。

```mirelia
export(link_name = "_start")
naked fn _start() -> never {
    asm volatile {
        "bl _mirelia_main"
        "mov x16, #1"
        "svc #0x80"
    }
}
```

**约束规则**：
- `naked fn` 内部**只允许**包含 `asm` 块，不允许局部变量声明或常规控制流。
- 编译器只输出函数标签与 `asm` 块内的原始汇编指令，不生成 `push`/`pop`、`stp`/`ldp` 或 `ret`。

---

## 6. 编译模型与零运行时链接

```text
  [.mirs 源码模块图]
         │
         ▼  1. Lexer / Parser（词法与语法分析）
         ▼  2. Module Resolver（解析 import/export 依赖图，无隐式预注入）
         ▼  3. Semantic & Type Checker（类型检查、常量折叠、asm 约束校验）
         ▼  4. Target Codegen（直接生成目标架构汇编 .s，如 aarch64 / x86_64）
         │
         ▼  5. Assembler & Linker（as / ld，-nostdlib，零 libc 依赖）
  [原生可执行文件 / 裸机镜像]
```

### 编译期架构分发（Conditional Compilation）

标准库可通过条件编译属性按目标平台导出统一接口：

```mirelia
#[cfg(os = "macos", arch = "aarch64")]
export { syscall1, syscall3, SYS_WRITE, SYS_EXIT } from "./sys/darwin_arm64.mirs";

#[cfg(os = "linux", arch = "x86_64")]
export { syscall1, syscall3, SYS_WRITE, SYS_EXIT } from "./sys/linux_x86_64.mirs";
```

---

## 7. 完整分层示例：从裸汇编到 `println`

1. **最根部（`std/sys/darwin_arm64.mirs`）**：用 `asm volatile { "svc #0x80" ... }` 实现 `syscall0/1/2/3/6`。
2. **硬件原语（`std/cpu.mirs`）**：用内联汇编实现 `load_u8`/`store_u8`、`memory_barrier`、`clz64` 等底层指令。
3. **内存与字符串（`std/mem.mirs`、`std/str.mirs`）**：基于 `std/cpu` 与 `mmap` 实现 `memset`/`memcpy`/`memcmp`、`alloc_pages`/`free_pages` 与切片比较。
4. **基础 I/O（`std/io.mirs`）**：`import { write } from "std/sys/darwin_arm64";`，封装 `print`、`println`、`print_i64` 等。
5. **入口点（`std/rt.mirs`）**：用 `naked fn _start()` 调用用户的 `main()`，再通过 `svc #0x80` 退出进程。
6. **用户程序（`examples/hello.mirs`）**：

```mirelia
import { write_str } from "std/io";

export fn main() -> i64 {
    write_str("Hello, Mirelia!\n");
    return 0;
}
```

整个调用链中，**编译器没有内置任何一个函数**——`write_str`、`syscall3`、甚至进程入口与退出，100% 是透明的 Mirelia 源码与嵌入汇编。
