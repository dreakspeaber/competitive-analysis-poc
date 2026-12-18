// Failure: turns the first error from any step into the "failed" event. Codes are prefixed in brackets by the steps.
const KNOWN = ['invalid_request', 'research_failed', 'llm_error', 'invalid_result'];
const j = $input.first().json || {};
const e = j.error;
let raw = typeof e === 'string' ? e : (e && (e.message || e.description)) || j.message || 'unknown error';
raw = String(raw);
const m = /\[([a-z_]+)\]\s*([\s\S]*)/.exec(raw);
const code = m && KNOWN.includes(m[1]) ? m[1] : 'workflow_error';
const message = (m ? m[2] : raw)
  .replace(/\s*\[line \d+(, for item \d+)?\]\s*$/i, '')
  .replace(/(Bearer|x-api-key|api[_-]?key)\s*[:=]?\s*\S+/gi, '$1 [redacted]')
  .trim()
  .slice(0, 500);

return [{ json: { event: 'failed', execution_id: String($execution.id), error_code: code, error_message: message || 'workflow failed' } }];
