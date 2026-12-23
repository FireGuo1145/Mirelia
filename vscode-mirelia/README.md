# Mirelia for VS Code

Official VS Code extension for the **Mirelia** systems programming language (`.mirs`), powered by the **built-in `mireliac lsp` Language Server** compiled directly into the `mireliac` binary (zero external runtime dependencies).

## Features
- Rich TextMate syntax highlighting for `.mirs` files (`fn`, `naked fn`, `asm volatile`, `struct`, `class`, `enum`, `import`/`export`, `await`, etc.)
- Real-time diagnostics (delimiter balance, unterminated literals, `::` vs `.` checks)
- Hover documentation for functions, structs, classes, enums, constants, keywords, and primitive types
- Go to Definition (`F12`)
- Document Outline & Breadcrumbs (`textDocument/documentSymbol`)
- Context-aware code completion (keywords, document symbols, dot-access `.` methods, and `from "..."` stdlib/target modules)

## Build & Local Install

```bash
cd vscode-mirelia
npm install
npm run compile
```

To test in VS Code:
1. Open the `vscode-mirelia` folder in VS Code and press `F5` (Extension Development Host), **or**
2. Symlink into your local VS Code extensions folder:
   ```bash
   ln -s "$(pwd)" ~/.vscode/extensions/mirelia-0.1.0
   ```
3. Open any `.mirs` file in the `Mirelia` workspace — the extension automatically detects `<workspace>/build/mireliac` and launches `mireliac lsp`.
