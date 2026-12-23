import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import {
  LanguageClient,
  LanguageClientOptions,
  ServerOptions,
  TransportKind,
} from "vscode-languageclient/node";

let client: LanguageClient | undefined;

function resolveCompilerPath(context: vscode.ExtensionContext): string {
  const cfg = vscode.workspace.getConfiguration("mirelia");
  const configured = cfg.get<string>("compilerPath", "").trim();
  if (configured.length > 0) {
    return configured;
  }

  // 1. Check workspace folders
  const folders = vscode.workspace.workspaceFolders;
  if (folders && folders.length > 0) {
    for (const folder of folders) {
      const candidate = path.join(folder.uri.fsPath, "build", "mireliac");
      if (fs.existsSync(candidate)) {
        return candidate;
      }
      const nestedCandidate = path.join(folder.uri.fsPath, "Mirelia", "build", "mireliac");
      if (fs.existsSync(nestedCandidate)) {
        return nestedCandidate;
      }
    }
  }

  // 2. Walk up from the currently open .mirs file (handles single-file mode)
  const activeDoc = vscode.window.activeTextEditor?.document;
  if (activeDoc && activeDoc.uri.scheme === "file") {
    let dir = path.dirname(activeDoc.uri.fsPath);
    for (let depth = 0; depth < 6; depth++) {
      const candidate = path.join(dir, "build", "mireliac");
      if (fs.existsSync(candidate)) {
        return candidate;
      }
      const parent = path.dirname(dir);
      if (parent === dir) break;
      dir = parent;
    }
  }

  // 3. Resolve relative to extension realpath (works even when symlinked in ~/.vscode/extensions)
  try {
    const extRealDir = fs.realpathSync(context.extensionPath);
    const repoCandidate = path.resolve(extRealDir, "..", "build", "mireliac");
    if (fs.existsSync(repoCandidate)) {
      return repoCandidate;
    }
  } catch {
    // ignore realpath errors
  }

  return "mireliac";
}

function createClient(context: vscode.ExtensionContext): LanguageClient {
  const command = resolveCompilerPath(context);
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

  return new LanguageClient(
    "mireliaLanguageServer",
    "Mirelia Language Server (mireliac lsp)",
    serverOptions,
    clientOptions
  );
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  client = createClient(context);
  await client.start();

  const restartCmd = vscode.commands.registerCommand("mirelia.restartServer", async () => {
    if (client) {
      await client.stop();
    }
    client = createClient(context);
    await client.start();
    vscode.window.showInformationMessage("Mirelia Language Server restarted.");
  });

  context.subscriptions.push(restartCmd);
}

export function deactivate(): Thenable<void> | undefined {
  if (!client) {
    return undefined;
  }
  return client.stop();
}
