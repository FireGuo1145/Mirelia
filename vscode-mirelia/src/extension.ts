import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import * as vscode from "vscode";
import {
  LanguageClient,
  LanguageClientOptions,
  ServerOptions,
  TransportKind,
} from "vscode-languageclient/node";

let client: LanguageClient | undefined;
let statusBar: vscode.StatusBarItem | undefined;

const BIN_NAME = process.platform === "win32" ? "mireliac.exe" : "mireliac";

function isExecutableFile(p: string): boolean {
  try {
    const st = fs.statSync(p);
    if (!st.isFile()) return false;
    if (process.platform === "win32") return true;
    fs.accessSync(p, fs.constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

function findInCtmdHome(mireliaHome: string): string | undefined {
  // 1. Direct shim/symlink in <MIRELIA_HOME>/bin/mireliac
  const binCandidate = path.join(mireliaHome, "bin", BIN_NAME);
  if (isExecutableFile(binCandidate)) {
    return binCandidate;
  }

  // 2. Default toolchain from <MIRELIA_HOME>/settings.txt
  const settingsFile = path.join(mireliaHome, "settings.txt");
  if (fs.existsSync(settingsFile)) {
    try {
      const content = fs.readFileSync(settingsFile, "utf8");
      const m = content.match(/^default\s*=\s*(.+)$/m);
      if (m && m[1]) {
        const tc = m[1].trim();
        const tcBin = path.join(mireliaHome, "toolchains", tc, BIN_NAME);
        if (isExecutableFile(tcBin)) {
          return tcBin;
        }
      }
    } catch {
      // ignore
    }
  }

  // 3. Scan <MIRELIA_HOME>/toolchains/*/mireliac (newest first)
  const tcRoot = path.join(mireliaHome, "toolchains");
  if (fs.existsSync(tcRoot)) {
    try {
      const entries = fs.readdirSync(tcRoot).sort().reverse();
      for (const entry of entries) {
        const candidate = path.join(tcRoot, entry, BIN_NAME);
        if (isExecutableFile(candidate)) {
          return candidate;
        }
      }
    } catch {
      // ignore
    }
  }
  return undefined;
}

function findInPathEnv(): string | undefined {
  const pathEnv = process.env.PATH || "";
  for (const dir of pathEnv.split(path.delimiter)) {
    if (!dir) continue;
    const candidate = path.join(dir, BIN_NAME);
    if (isExecutableFile(candidate)) {
      return candidate;
    }
  }
  return undefined;
}

function resolveCompilerPath(context: vscode.ExtensionContext): string | undefined {
  const cfg = vscode.workspace.getConfiguration("mirelia");
  const configured = cfg.get<string>("compilerPath", "").trim();
  if (configured.length > 0 && isExecutableFile(configured)) {
    return configured;
  }

  // 1. Check workspace folders (repo build / ccb build / nested Mirelia)
  const folders = vscode.workspace.workspaceFolders;
  if (folders && folders.length > 0) {
    for (const folder of folders) {
      const candidates = [
        path.join(folder.uri.fsPath, "build", BIN_NAME),
        path.join(folder.uri.fsPath, "compiler_mirs", "build", BIN_NAME),
        path.join(folder.uri.fsPath, "Mirelia", "build", BIN_NAME),
      ];
      for (const c of candidates) {
        if (isExecutableFile(c)) return c;
      }
    }
  }

  // 2. Walk up from currently open .mirs file
  const activeDoc = vscode.window.activeTextEditor?.document;
  if (activeDoc && activeDoc.uri.scheme === "file") {
    let dir = path.dirname(activeDoc.uri.fsPath);
    for (let depth = 0; depth < 6; depth++) {
      const c1 = path.join(dir, "build", BIN_NAME);
      if (isExecutableFile(c1)) return c1;
      const c2 = path.join(dir, "compiler_mirs", "build", BIN_NAME);
      if (isExecutableFile(c2)) return c2;
      const parent = path.dirname(dir);
      if (parent === dir) break;
      dir = parent;
    }
  }

  // 3. $MIRELIA_HOME (explicit ctmd home)
  const envHome = process.env.MIRELIA_HOME;
  if (envHome && envHome.trim().length > 0) {
    const found = findInCtmdHome(envHome.trim());
    if (found) return found;
  }

  // 4. Default ctmd install directory (~/.mirelia)
  const defaultHome = path.join(os.homedir(), ".mirelia");
  const ctmdFound = findInCtmdHome(defaultHome);
  if (ctmdFound) return ctmdFound;

  // 5. System PATH lookup
  const pathFound = findInPathEnv();
  if (pathFound) return pathFound;

  // 6. Common system locations (macOS Homebrew / Linux /usr/local/bin)
  if (process.platform !== "win32") {
    for (const p of ["/opt/homebrew/bin/mireliac", "/usr/local/bin/mireliac"]) {
      if (isExecutableFile(p)) return p;
    }
  }

  // 7. Relative to extension realpath (dev / symlinked extension)
  try {
    const extRealDir = fs.realpathSync(context.extensionPath);
    const repoCandidate = path.resolve(extRealDir, "..", "build", BIN_NAME);
    if (isExecutableFile(repoCandidate)) {
      return repoCandidate;
    }
  } catch {
    // ignore
  }

  return undefined;
}

async function startServer(context: vscode.ExtensionContext): Promise<void> {
  const command = resolveCompilerPath(context);
  if (!command) {
    if (statusBar) {
      statusBar.text = "$(warning) Mirelia LSP (Not Found)";
      statusBar.tooltip = "mireliac not found. Click to configure or install via ctmd.";
      statusBar.show();
    }
    const choice = await vscode.window.showWarningMessage(
      "Mirelia Language Server (mireliac) was not found in ~/.mirelia, workspace, or PATH.",
      "Set compilerPath",
      "Install via CTMD"
    );
    if (choice === "Set compilerPath") {
      await vscode.commands.executeCommand("workbench.action.openSettings", "mirelia.compilerPath");
    } else if (choice === "Install via CTMD") {
      await vscode.env.openExternal(vscode.Uri.parse("https://github.com/FireGuo1145/Mirelia#installation"));
    }
    return;
  }

  const serverOptions: ServerOptions = {
    run: { command, args: ["lsp"], transport: TransportKind.stdio },
    debug: { command, args: ["lsp"], transport: TransportKind.stdio },
  };

  const clientOptions: LanguageClientOptions = {
    documentSelector: [{ scheme: "file", language: "mirelia" }],
    synchronize: {
      fileEvents: vscode.workspace.createFileSystemWatcher("**/*.mirs"),
    },
  };

  client = new LanguageClient(
    "mireliaLanguageServer",
    "Mirelia Language Server (mireliac lsp)",
    serverOptions,
    clientOptions
  );

  await client.start();

  if (statusBar) {
    statusBar.text = "$(check) Mirelia LSP";
    statusBar.tooltip = `Mirelia Language Server: ${command} lsp\nClick to restart`;
    statusBar.show();
  }
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  statusBar.command = "mirelia.restartServer";
  context.subscriptions.push(statusBar);

  await startServer(context);

  const restartCmd = vscode.commands.registerCommand("mirelia.restartServer", async () => {
    if (client) {
      await client.stop();
      client = undefined;
    }
    await startServer(context);
    if (client) {
      vscode.window.showInformationMessage("Mirelia Language Server restarted.");
    }
  });

  context.subscriptions.push(restartCmd);
}

export function deactivate(): Thenable<void> | undefined {
  if (!client) {
    return undefined;
  }
  return client.stop();
}
