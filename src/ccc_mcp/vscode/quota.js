'use strict';
const https = require('node:https');

// Match the editor's Copilot entitlement endpoint. This is not the personal
// billing report (which excludes seats paid for by organizations).
function entitlements(session) {
  return new Promise((resolve, reject) => {
    const req = https.get('https://api.github.com/copilot_internal/user', {
      headers:{Authorization:'Bearer ' + session.accessToken, Accept:'application/json',
        'User-Agent':'MemoWagon-VSCode'}
    }, res => {
      if (res.statusCode !== 200) {
        res.resume();
        reject(Error('No quota'));
        return;
      }
      let data = '';
      res.setEncoding('utf8');
      res.on('error', reject);
      res.on('data', part => {
        data += part;
        if (data.length > 512000) req.destroy(Error('Too large'));
      });
      res.on('end', () => {
        try { resolve(JSON.parse(data)); } catch { reject(Error('Invalid quota')); }
      });
    });
    const timeout = setTimeout(() => req.destroy(Error('Timeout')), 7000);
    req.on('close', () => clearTimeout(timeout));
    req.on('error', reject);
  });
}

function snapshot(raw) {
  const windows = [];
  for (const kind of ['premium_interactions','chat','completions']) {
    const item = raw.quota_snapshots?.[kind];
    if (!item) continue;
    const unlimited = item.unlimited === true || item.entitlement === -1;
    const left = item.quota_remaining ?? item.remaining;
    const total = item.entitlement;
    const counts = Number.isFinite(total) && total > 0 && Number.isFinite(left) && left >= 0 && left <= total;
    const percent = item.percent_remaining ?? (counts ? 100 * left / total : null);
    if (!unlimited && (!Number.isFinite(percent) || percent < 0 || percent > 100)) continue;
    const reset = Number.isFinite(item.quota_reset_at) ? item.quota_reset_at :
      Date.parse(raw.quota_reset_date_utc || raw.quota_reset_date) / 1000;
    const row = {kind:item.token_based_billing === true ? 'ai_credits' : kind,
      unlimited, used_percent:unlimited ? null : 100 - percent,
      resets_at:Number.isFinite(reset) && reset > 0 ? Math.floor(reset) : null};
    if (row.kind === 'ai_credits') row.category = kind;
    // Request counts and AI credit units are not interchangeable.
    if (counts && !unlimited && !item.token_based_billing && Math.abs(100 * left / total - percent) <= 1) {
      row.total = total;
      row.used = total - left;
    }
    windows.push(row);
  }
  if (!windows.length) return {status:'unavailable'};
  return {status:'ready', windows, captured_at:Math.floor(Date.now()/1000)};
}

async function authorize(v, read = entitlements) {
  // Ask only inside the explicit Connect command. Refusal leaves chat usable.
  const session = await v.authentication.getSession('github', ['read:user'], {createIfNone:true});
  if (!session) return;
  const id = session.id;
  let cached, pending, expires = 0;
  return async () => {
    const current = await v.authentication.getSession('github', ['read:user'], {silent:true});
    if (!current || current.id !== id) return {status:'unauthorized'};
    if (cached && Date.now() < expires) return cached;
    if (!pending) {
      pending = read(current).then(snapshot).catch(() => ({status:'unavailable'})).then(result => {
        cached = result;
        expires = Math.min(Date.now() + 60000, ...(result.windows || [])
          .map(w => w.resets_at * 1000).filter(x => x > Date.now()));
        return result;
      }).finally(() => { pending = undefined; });
    }
    return pending;
  };
}
module.exports = {authorize, snapshot};
