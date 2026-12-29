'use strict';
const vscode = require('vscode');
const {start} = require('./server');
const {authorize} = require('./quota');

let active, connecting;
const text = (en, zh) => vscode.env.language.startsWith('zh') ? zh : en;

function disconnect() {
  active?.dispose();
  active = undefined;
}

async function connect() {
  if (connecting) return;
  connecting = true;
  try {
    if (!vscode.workspace.isTrusted) return;
    const allow = text('Connect', '連線');
    const choice = await vscode.window.showInformationMessage(
      text('Use VS Code Copilot with MemoWagon?', '允許 MemoWagon 使用 VS Code 的 Copilot 嗎？'),
      {modal: true, detail: text(
        'While connected, local programs running as you can send prompts, code and tool results to Copilot using your quota. Allow GitHub profile access to show your Copilot quota. Choose the same account you use for Copilot. Click the status bar to disconnect.',
        '連線期間，以你身分執行的本機程式可以將問題、程式碼與工具結果送給 Copilot，會使用你的額度。若要顯示額度，請授權讀取 GitHub 個人資料，並選擇 Copilot 使用的帳號。點狀態列即可中斷。')},
      allow);
    if (choice !== allow) return;
    const models = await vscode.lm.selectChatModels({vendor:'copilot'});
    const available = models.filter(m => m.vendor === 'copilot' && m.capabilities?.toolCalling !== false);
    if (!available.length) {
      vscode.window.showWarningMessage(text('Sign in to Copilot in VS Code and check model access, then try again.',
        '請先在 VS Code 登入 Copilot，確認能使用模型後再試一次。'));
      return;
    }
    disconnect();
    const quota = await authorize(vscode).catch(() => undefined);
    const bridge = await start(vscode, available, undefined, quota);
    const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right);
    status.text = '$(plug) MemoWagon';
    status.tooltip = text('Disconnect MemoWagon from Copilot', '中斷 MemoWagon 與 Copilot 的連線');
    status.command = 'memowagon.disconnect';
    status.show();
    active = {dispose() { status.dispose(); bridge.dispose(); }};
    vscode.window.showInformationMessage(text('Connected. Choose a VS Code model in MemoWagon.',
      '已連線。請回 MemoWagon 選擇 VS Code 模型。'));
  } catch {
    vscode.window.showErrorMessage(text('Could not connect. Check Copilot permissions and local file access, then retry.',
      '連線失敗，請確認 Copilot 授權與本機檔案權限後再試一次。'));
  } finally {
    connecting = false;
  }
}

exports.activate = context => {
  context.subscriptions.push(
    vscode.window.registerUriHandler({handleUri(uri) {
      if (uri.path === '/connect' && !uri.query && !uri.fragment) return connect();
    }}),
    vscode.commands.registerCommand('memowagon.connect', connect),
    vscode.commands.registerCommand('memowagon.disconnect', disconnect),
    {dispose: disconnect});
};
exports.deactivate = disconnect;
