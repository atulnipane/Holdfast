// Keep a message that could not be logged, and warn (decisions B2, 6A-D; DF-4, 20 Nov):
// - the risk engine did not answer after 4 tries: kept here as 'waiting' and resent automatically;
// - the engine answered but could not store it (ok: false): the engine kept it itself (its failed/ folder,
//   eng journal-replay), so it is recorded here as 'engine_kept' and NOT resent (no duplicates).
const input = $('When Called').first().json;
const e = $input.first().json || {};
const engineKept = e.ok === false;
let raw;
if (engineKept) {
  raw = (e.error || 'the engine could not store it')
      + (e.failure_id ? ` (engine failure ID ${e.failure_id})` : '')
      + (e.saved_for_replay === false ? ' (the engine could NOT save it for replay)' : '');
} else {
  raw = e.error ? (e.error.message || e.error.description || JSON.stringify(e.error)) : (e.message || 'the risk engine did not answer');
}
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const payload = { text: input.text || '', workflow: input.workflow || '', kind: input.kind || null,
                  from_user: !!input.from_user, sent_at: input.sent_at || $now.setZone('Asia/Kolkata').toFormat("yyyy-MM-dd'T'HH:mm:ss") };
return [{ json: { key: `${$execution.id}-${Date.now()}`, failed_day: $now.setZone('Asia/Kolkata').toFormat('yyyy-MM-dd'),
                  failed_at: $now.setZone('Asia/Kolkata').toFormat('yyyy-MM-dd HH:mm:ss'),
                  status: engineKept ? 'engine_kept' : 'waiting', engine_kept: engineKept,
                  payload: JSON.stringify(payload), error: esc(String(raw).slice(0, 500)), chatId: input.chatId || '' } }];
