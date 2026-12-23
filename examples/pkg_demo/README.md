# Mirelia 包管理器示例 (`examples/pkg_demo`)

演示如何组织一个**自定义入口点与源码根目录**的 Mirelia 包，以及应用项目如何通过 `mirelia.json` 导入并使用它：

- `mirs-math/`：第三方库示例（通过 `mirelia.json` 配置 `"entry": "lib/index.mirs"` 与 `"root": "lib"`）
  - 根导入 `import { cube, gcd } from "github.com/FireGuo1145/mirs-math";` → 自动映射到 `lib/index.mirs`
  - 子模块导入 `import { RunningAvg } from "github.com/FireGuo1145/mirs-math/stats";` → 自动映射到 `lib/stats.mirs`
- `myapp/`：消费端应用示例（通过 `"replace"` 本地联调 `../mirs-math`；发布到 GitHub 后可直接 `mireliac add github.com/FireGuo1145/mirs-math@v0.1.0` 拉取至 `~/.mirelia/pkg/mod/` 全局共享缓存）

## 运行方式（在 `examples/pkg_demo/myapp` 目录下）

```bash
cd examples/pkg_demo/myapp

# 查看当前模块与依赖配置
../../../build/mireliac list

# 使用内置 ARM64 汇编器编译并运行
../../../build/mireliac app.mirs --std-dir ../../../std --targets-dir ../../../targets -o app.o
ld -arch arm64 -platform_version macos 14.0.0 14.0.0 \
  -syslibroot /Library/Developer/CommandLineTools/SDKs/MacOSX.sdk \
  -lSystem -e _start -o app app.o
./app
```
