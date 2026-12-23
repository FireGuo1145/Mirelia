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

function resolveCompilerPath(): string {
  const cfg = vscode.workspace.getConfiguration("mirelia");
  const configured = cfg.get<string>("compilerPath", "").trim();
  if (configured.length > 0) {
    return configured;
  }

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

  return "mireliac";
}

function createClient(): LanguageClient {
  const command = resolveCompilerPath();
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
  client = createClient();
  await client.start();

  const restartCmd = vscode.commands.registerCommand("mirelia.restartServer", async () => {
    if (client) {
      await client.stop();
    }
    client = createClient();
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
