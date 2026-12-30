'use strict';
const el = id => document.getElementById(id);
let reviewer = '', timer = null, refreshing = false;
async function api(path, key, body) {
  const response = await fetch(path, {method: body ? 'POST' : 'GET', headers: {'Authorization': 'Bearer ' + key, ...(body ? {'Content-Type': 'application/json'} : {})}, ...(body ? {body: JSON.stringify(body)} : {})});
  const data = await response.json();
  if (!response.ok) throw new Error(data.reason || 'Request failed');
  return data;
}
function display(data) { el('result').textContent = typeof data === 'string' ? data : JSON.stringify(data, null, 2); }
async function refresh() {
  if (!reviewer || refreshing) return;
  refreshing = true;
  const sessionKey = reviewer;
  try {
    const state = await api('/api/status', sessionKey);
    if (sessionKey !== reviewer) return;
    el('connection').textContent = 'Connected · updated ' + new Date().toLocaleTimeString();
    el('count').textContent = state.pending_count;
    el('queue').replaceChildren();
    if (!state.pending.length) el('queue').textContent = 'No requests waiting for review.';
    for (const request of state.pending) {
      const box = document.createElement('div'); box.className = 'request';
      const details = document.createElement('small'); details.textContent = request.reason + ' · expires ' + new Date(request.expires_at * 1000).toLocaleTimeString() + ' · ' + request.request_id;
      const prompt = document.createElement('pre'); prompt.textContent = request.prompt;
      box.append(details, prompt);
      for (const decision of ['approve', 'deny']) {
        const button = document.createElement('button'); button.textContent = decision === 'approve' ? 'Approve once' : 'Deny';
        button.addEventListener('click', async () => {
          box.querySelectorAll('button').forEach(b => b.disabled = true);
          try { display(await api('/api/decisions', reviewer, {request_id: request.request_id, decision})); }
          catch (error) { display(error.message); }
          await refresh();
        }); box.append(button);
      }
      el('queue').append(box);
    }
    el('events').replaceChildren();
    for (const event of state.events) {
      const row = document.createElement('tr');
      for (const value of [new Date(event.timestamp * 1000).toLocaleTimeString(), event.action, event.reason, event.actor, event.request_id.slice(0, 12)]) {
        const cell = document.createElement('td'); cell.textContent = value; row.append(cell);
      }
      el('events').append(row);
    }
  } catch (error) { el('connection').textContent = 'Disconnected: ' + error.message; clearInterval(timer); reviewer = ''; el('queue').textContent = 'Reconnect to review requests.'; }
  finally { refreshing = false; }
}
el('connect').addEventListener('click', () => { reviewer = el('reviewer').value; el('reviewer').value = ''; clearInterval(timer); refresh(); timer = setInterval(refresh, 3000); });
el('disconnect').addEventListener('click', () => { reviewer = ''; clearInterval(timer); el('client').value = ''; el('reviewer').value = ''; el('prompt').value = ''; el('events').replaceChildren(); el('queue').textContent = 'Disconnected'; el('count').textContent = '0'; el('connection').textContent = 'Disconnected'; display('Disconnected'); });
el('send').addEventListener('click', async () => {
  el('send').disabled = true;
  try { display(await api('/api/chat', el('client').value, {prompt: el('prompt').value})); }
  catch (error) { display(error.message); }
  finally { el('send').disabled = false; await refresh(); }
});
document.querySelectorAll('[data-sample]').forEach(button => button.addEventListener('click', () => { el('prompt').value = button.dataset.sample; }));
