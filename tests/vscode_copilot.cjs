// Fake only the editor-owned language model. Exercise the actual HTTP transport.
const {start} = require('../src/ccc_mcp/vscode/server');
const assert = require('node:assert/strict');
class Text { constructor(value) { this.value = value; } }
class Call { constructor(callId, name, input) { Object.assign(this, {callId, name, input}); } }
class Result { constructor(callId, content) { Object.assign(this, {callId, content}); } }
function notify(name) {
  require('node:fs').writeFileSync(require('node:path').join(process.argv[2], name), '');
}
const api = {
  LanguageModelTextPart:Text, LanguageModelToolCallPart:Call, LanguageModelToolResultPart:Result,
  LanguageModelChatMessageRole:{User:1, Assistant:2},
  LanguageModelChatMessage:{User:content => ({role:1, content}), Assistant:content => ({role:2, content})},
  CancellationTokenSource:class {
    token = {isCancellationRequested:false};
    cancel() { this.token.isCancellationRequested = true; this.token.onCancel?.(); }
    dispose() {}
  }
};
const model = {
  id:'test-model', name:'Demo Copilot', maxInputTokens:100000,
  async sendRequest(input, options, token) {
    const parts = input.flatMap(m => m.content);
    const result = parts.find(p => p instanceof Result);
    if (result) {
      assert.equal(result.callId, 'call_123');
      assert.ok(result.content[0].value.includes('probe-ok'));
      assert.ok(parts.some(p => p instanceof Call && p.name === 'connection_probe'));
      return {stream:[new Text('probe-'), new Text('ok')]};
    }
    if (parts.some(p => p.value === 'effort')) {
      assert.equal(options.configuration.reasoningEffort, 'high');
      return {stream:[new Text('high')]};
    }
    if (parts.some(p => p.value === 'cancel')) {
      notify('started');
      return new Promise(resolve => { token.onCancel = () => {
        notify('cancelled');
        resolve({stream:[]});
      }; });
    }
    if (parts.some(p => p.value?.includes('connection_probe once'))) {
      assert.ok(options.tools.some(t => t.name === 'connection_probe' && t.inputSchema));
      return {stream:[new Call('call_123','connection_probe',{})]};
    }
    return {stream:[new Text('O'), new Text('K')]};
  }
};
const {authorize, snapshot} = require('../src/ccc_mcp/vscode/quota');
const session = {id:'demo', accessToken:'private'};
api.authentication = {getSession:async () => session};
const credit = snapshot({quota_snapshots:{premium_interactions:{token_based_billing:true, percent_remaining:12.5}}});
assert.equal(credit.windows[0].kind, 'ai_credits');
assert.equal(credit.windows[0].category, 'premium_interactions');
assert.equal(credit.windows[0].used_percent, 87.5);
assert.equal(snapshot({quota_snapshots:{chat:{percent_remaining:150}}}).status,'unavailable');
let queries = 0;
async function init() {
  const quota = await authorize(api, async () => {
    queries++;
    return {login:'private', quota_snapshots:{
      premium_interactions:{entitlement:300,remaining:228,percent_remaining:76,quota_reset_at:2051222400},
      chat:{unlimited:true},completions:{remaining:0,entitlement:200}}};
  });
  await Promise.all([quota(),quota()]);
  assert.equal(queries, 1);
  session.id = 'other';
  assert.equal((await quota()).status,'unauthorized');
  session.id = 'demo';
  return start(api, [model], process.argv[2], quota);
}
init().then(bridge => {
  process.stdin.on('data', () => { bridge.dispose(); process.stdin.destroy(); });
  process.stdin.on('end', () => bridge.dispose());
});
