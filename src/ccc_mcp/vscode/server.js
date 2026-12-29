'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const {complete} = require('./chat');

function matches(a, b) {
  const value = Buffer.from(a || '');
  const expected = Buffer.from(b);
  return value.length === expected.length && crypto.timingSafeEqual(value, expected);
}

async function start(v, models, home = os.homedir(), quota) {
  const folder = path.join(home, '.memowagon-vscode');
  const file = path.join(folder, 'connection.json');
  fs.mkdirSync(folder, {recursive:true, mode:0o700});
  const dir = fs.lstatSync(folder);
  if (!dir.isDirectory() || (process.platform !== 'win32' &&
      ((dir.mode & 0o077) || dir.uid !== process.getuid()))) throw Error('Private folder required');

  const key = crypto.randomBytes(32).toString('hex');
  const sign = value => crypto.createHmac('sha256', key).update(value).digest('hex');
  const catalog = new Map(models.map(m => [m.id, m]));
  const efforts = ['low', 'medium', 'high', 'xhigh'];
  const changed = v.lm?.onDidChangeChatModels?.(async () => {
    try {
      const latest = await v.lm.selectChatModels({vendor:'copilot'});
      if (closed) return;
      catalog.clear();
      for (const m of latest) if (m.vendor === 'copilot') catalog.set(m.id, m);
    } catch { /* Keep the last valid catalog until VS Code reports another change. */ }
  });
  const pending = new Set();
  let port, closed = false;
  const server = http.createServer(async (req, res) => {
    const fail = status => {
      if (res.headersSent) return res.destroy();
      res.writeHead(status, {'Content-Type':'application/json'});
      res.end(JSON.stringify({error:{message:'Check the VS Code Copilot connection and model access.'}}));
    };
    if (closed || req.headers.origin !== undefined || req.headers.host !== '127.0.0.1:' + port) return fail(403);
    if (req.method === 'GET' && ['/v1/models', '/v1/quota'].includes(req.url)) {
      // Authenticate the listener before sending prompts to a possibly recycled port.
      const nonce = req.headers['x-memowagon-nonce'] || '';
      if (!/^[0-9a-f]{64}$/.test(nonce) || !matches(req.headers.authorization, 'Bearer ' + sign('client:' + req.url + ':' + nonce))) return fail(401);
      const data = [...catalog.values()].map(m => ({id:m.id, name:m.name, max_input:m.maxInputTokens, efforts}));
      res.writeHead(200, {'Content-Type':'application/json', 'Cache-Control':'no-store',
        'X-MemoWagon-Proof':sign('server:' + req.url + ':' + nonce)});
      if (req.url === '/v1/quota') {
        try {
          return res.end(JSON.stringify(quota ? await quota() : {status:'unauthorized'}));
        } catch { return res.end('{"status":"unavailable"}'); }
      }
      return res.end(JSON.stringify({data}));
    }
    if (req.method !== 'POST' || req.url !== '/v1/chat/completions') return fail(404);
    if (!matches(req.headers.authorization, 'Bearer ' + sign('chat'))) return fail(401);
    const cancel = new v.CancellationTokenSource();
    pending.add(cancel);
    res.on('close', () => { if (!res.writableEnded && pending.has(cancel)) cancel.cancel(); });
    try {
      let size = 0;
      const parts = [];
      for await (const block of req) {
        if ((size += block.length) > 16 * 1024 * 1024) return fail(413);
        parts.push(block);
      }
      const body = JSON.parse(Buffer.concat(parts).toString('utf8'));
      if (!catalog.has(body.model) || !Array.isArray(body.messages)) return fail(400);
      const effort = req.headers['x-memowagon-effort'];
      if (effort && !efforts.includes(effort)) return fail(400);
      body.effortPreference = effort;
      if (!closed && !cancel.token.isCancellationRequested)
        await complete(v, catalog.get(body.model), body, res, cancel.token);
    } catch (error) {
      fail(error instanceof SyntaxError ? 400 : error?.code === 'NoPermissions' ? 403 : 502);
    } finally {
      pending.delete(cancel);
      cancel.dispose();
    }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  port = server.address().port;
  const temporary = file + '.' + crypto.randomUUID();
  try {
    fs.writeFileSync(temporary, JSON.stringify({port, key}), {mode:0o600, flag:'wx'});
    fs.renameSync(temporary, file);
  } catch (err) {
    server.close();
    fs.rmSync(temporary, {force:true});
    throw err;
  }
  return {dispose() {
    if (closed) return;
    closed = true;
    changed?.dispose();
    for (const c of pending) c.cancel();
    server.close();
    server.closeAllConnections();
    try {
      if (JSON.parse(fs.readFileSync(file, 'utf8')).key === key) fs.unlinkSync(file);
    } catch { /* A second VS Code window may own the connection now. */ }
  }};
}
module.exports = {start};
