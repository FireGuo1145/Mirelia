# Mirelia for VS Code

Official VS Code extension for the **Mirelia** systems programming language (`.mirs`), powered by the **built-in `mireliac lsp` Language Server** compiled directly into the `mireliac` binary (zero external runtime dependencies).

## Features
- Rich TextMate syntax highlighting for `.mirs` files (`fn`, `naked fn`, `asm volatile`, `struct`, `class`, `enum`, `import`/`export`, `await`, plus JSDoc `/** ... */` `@param` / `@returns` / `@deprecated` tags and auto-indent `onEnterRules`)
- Real-time diagnostics (delimiter balance, unterminated literals, `::` vs `.` checks, unresolved import warnings)
- JSDoc-compatible Hover (`/** ... */` & `/// ...` parsed into Markdown) across both current and imported `.mirs` files
- Cross-file Go to Definition (`F12`) for local symbols, imported symbols, `Type.method` calls, and `import ... from "..."` paths
- Signature Help (`(` / `,`) with active parameter tracking and JSDoc docs
- Find All References (`Shift+F12`), Document Highlight, and Rename Symbol (`F2`)
- Document Outline & Breadcrumbs (`textDocument/documentSymbol`)
- Context-aware code completion with JSDoc docs (keywords, document symbols, dot-access `.` methods, and `from "..."` stdlib/target modules)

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
