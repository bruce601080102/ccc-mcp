'use strict';

// The VS Code LM API accepts User and Assistant turns. Keep instructions in
// order and pair each tool result with its original call, including parallel calls.
function messages(v, turns) {
  const result = [];
  for (const m of turns) {
    const content = Array.isArray(m.content) ? m.content.map(p => {
      if (p.type !== 'text') throw Error('Unsupported content');
      return p.text;
    }).join('\n') : m.content ?? '';
    if (typeof content !== 'string') throw Error('Invalid content');
    if (m.role === 'assistant') {
      const parts = content ? [new v.LanguageModelTextPart(content)] : [];
      for (const call of m.tool_calls || []) {
        parts.push(new v.LanguageModelToolCallPart(call.id, call.function.name,
          JSON.parse(call.function.arguments || '{}')));
      }
      result.push(v.LanguageModelChatMessage.Assistant(parts));
    } else {
      let part;
      if (m.role === 'tool') {
        part = new v.LanguageModelToolResultPart(m.tool_call_id, [new v.LanguageModelTextPart(content)]);
      } else if (['system', 'developer', 'user'].includes(m.role)) {
        part = new v.LanguageModelTextPart(m.role === 'user' ? content : '[' + m.role + ' instructions]\n' + content + '\n\n');
      } else throw Error('Invalid role');
      const previous = result.at(-1);
      if (previous?.role === v.LanguageModelChatMessageRole.User) previous.content.push(part);
      else result.push(v.LanguageModelChatMessage.User([part]));
    }
  }
  return result;
}

async function complete(v, model, body, res, token) {
  const tools = (body.tools || []).map(({function: fn}) => ({
    name: fn.name, description: fn.description || fn.name, inputSchema: fn.parameters
  }));
  const input = messages(v, body.messages);
  const options = tools.length ? {tools} : {};
  // VS Code forwards configuration to the provider as modelConfiguration.
  // Omit the key altogether to respect an existing editor default.
  if (body.effortPreference) options.configuration = {reasoningEffort:body.effortPreference};
  const response = await model.sendRequest(input, options, token);
  const meta = {id:'chatcmpl-' + require('node:crypto').randomUUID(), model:model.id,
    created:Math.floor(Date.now()/1000), object:body.stream ? 'chat.completion.chunk' : 'chat.completion'};
  function chunk(delta, finish_reason = null) {
    if (!body.stream) return;
    if (!res.headersSent) res.writeHead(200, {'Content-Type':'text/event-stream'});
    res.write('data: ' + JSON.stringify({...meta, choices:[{index:0, delta, finish_reason}]}) + '\n\n');
  }
  const answer = {role:'assistant', content:''};
  const calls = [];
  chunk({role:'assistant'});
  for await (const part of response.stream) {
    if (token.isCancellationRequested) return;
    if (part instanceof v.LanguageModelTextPart) {
      answer.content += part.value;
      chunk({content:part.value});
    } else if (part instanceof v.LanguageModelToolCallPart) {
      const call = {type:'function', id:part.callId,
        function:{name:part.name, arguments:JSON.stringify(part.input)}};
      chunk({tool_calls:[{index:calls.length, ...call}]});
      calls.push(call);
    }
  }
  if (!answer.content && !calls.length) throw Error('No response');
  if (calls.length) answer.tool_calls = calls;
  const finish_reason = calls.length ? 'tool_calls' : 'stop';
  if (body.stream) {
    chunk({}, finish_reason);
    res.end('data: [DONE]\n\n');
  } else {
    res.writeHead(200, {'Content-Type':'application/json'});
    res.end(JSON.stringify({...meta, choices:[{index:0, message:answer, finish_reason}]}));
  }
}

module.exports = {complete};
