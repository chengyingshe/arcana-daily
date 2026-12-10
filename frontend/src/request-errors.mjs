// Preserve the API's structured error contract for JSON and SSE callers.
export function apiError(data = {}, status) {
  const detail = data?.error ?? data?.detail;
  const object = detail && typeof detail === 'object' ? detail : {};
  const code = object.code ?? data?.code;
  const message = typeof detail === 'string' ? detail : object.message ?? data?.message ?? code;
  const error = new Error(typeof message === 'string' ? message : 'Request failed');
  error.code = code;
  error.status = status;
  error.data = data;
  return error;
}

export function isLoginRequired(error) {
  return String(error.code || '').toUpperCase() === 'LOGIN_REQUIRED' ||
    error.message === 'guest_free_tries_exhausted';
}

export function needsCrisisFallback(error, screening = false) {
  const data = error.data || {};
  const detail = data.error || data.detail || {};
  if (data.crisis || detail.crisis || /crisis|screening|safety|classifier/i.test(`${error.code || ''} ${error.message || ''}`)) return true;
  // A completed safety check may legitimately reach a business/authentication gate.
  if (isLoginRequired(error) || [401, 402, 403, 422, 429].includes(error.status)) return false;
  // Network failures, invalid responses and 5xx cannot establish that screening completed.
  return screening;
}

export function isProLimit(error) {
  const data = error.data || {};
  return error.code === 'free_limit_reached' &&
    (data.error ?? data.detail ?? data).upgrade === false;
}
