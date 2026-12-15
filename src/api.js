import { CHUNK_UPLOAD_THRESHOLD_BYTES, UPLOAD_CHUNK_BYTES } from './utils/uploadLimits';

// Backend origin. Same-origin '/api' by default (the Vercel rewrite -> the
// serverless function). When VITE_API_BASE_URL is set (build-time), the UI
// calls an always-on FastAPI host instead — required for full research runs,
// because the serverless bundle deliberately excludes pandas/sklearn and a
// 30s function limit cannot host a multi-minute training pipeline.
const API_BASE = `${(import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')}/api`;
export const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

const LOCAL_HISTORY_DB = 'atlas-history';
function openLocalHistory() {
  if (!('indexedDB' in globalThis)) return Promise.reject(new Error('IndexedDB unavailable'));
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(LOCAL_HISTORY_DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore('chats', { keyPath: 'id' });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
async function localHistoryAll() {
  const db = await openLocalHistory();
  return new Promise((resolve, reject) => { const req = db.transaction('chats').objectStore('chats').getAll(); req.onsuccess = () => resolve(req.result || []); req.onerror = () => reject(req.error); });
}
export async function saveLocalConversation(chat) {
  const db = await openLocalHistory();
  return new Promise((resolve, reject) => { const req = db.transaction('chats', 'readwrite').objectStore('chats').put(chat); req.onsuccess = () => resolve(chat); req.onerror = () => reject(req.error); });
}
export async function clearLocalHistory() {
  try {
    const db = await openLocalHistory();
    return await new Promise((resolve) => {
      const req = db.transaction('chats', 'readwrite').objectStore('chats').clear();
      req.onsuccess = () => resolve(true);
      req.onerror = () => resolve(false);
    });
  } catch {
    return false;
  }
}

// Accounts/auth were removed. The server issues an anonymous HttpOnly session
// cookie and namespaces data by it; requests only need to send cookies along
// (credentials: 'include'), never an Authorization header.
async function safeFetchJson(url, options = {}) {
  try {
    const res = await fetch(url, { credentials: 'include', ...options, headers: options.headers });
    const rawText = await res.text();
    let data;

    try {
      data = JSON.parse(rawText);
    } catch (e) {
      if (res.status === 413) {
        const err = new Error('File exceeds the 10 MB upload limit (HTTP 413).');
        err.status = 413;
        err.category = 'oversized_file';
        err.stage = 'uploading';
        err.detail = 'File exceeds the 10 MB upload limit (HTTP 413).';
        throw err;
      }
      console.error(`[API NON-JSON RESPONSE] Status: ${res.status}, Raw text:`, rawText.slice(0, 200));
      throw new Error(`Server returned non-JSON response (Status ${res.status}): ${rawText.slice(0, 120)}`);
    }

    if (!res.ok) {
      const msg = data.error || data.detail || data.message || `Server error (${res.status})`;
      const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
      err.status = res.status;
      err.category = data.category || (res.status === 413 ? 'oversized_file' : 'server_error');
      err.stage = data.stage || (res.status === 413 ? 'uploading' : 'processing');
      err.detail = data.detail || msg;
      throw err;
    }

    return data;
  } catch (err) {
    console.error(`[API FETCH FAILED] ${url}:`, err.message);
    throw err;
  }
}

export async function fetchHealth() {
  return safeFetchJson(`${API_BASE}/health`);
}

export async function fetchConfig() {
  return safeFetchJson(`${API_BASE}/config`);
}

export async function fetchSettings() {
  try {
    return await safeFetchJson(`${API_BASE}/settings`);
  } catch (err) {
    return { llmProvider: "Not configured", dockerAvailable: false };
  }
}

export async function updateSettings(settings) {
  return safeFetchJson(`${API_BASE}/settings`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(settings)
  });
}

export async function fetchConversationMessages(conversationId) {
  try {
    return await safeFetchJson(`${API_BASE}/conversations/${conversationId}/messages`);
  } catch {
    return [];
  }
}

export async function checkAnswerConfidence(answer, sources = [], question = '') {
  return safeFetchJson(`${API_BASE}/confidence/check`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ answer, sources, question })
  });
}

export async function fetchConversations() {
  try {
    return await safeFetchJson(`${API_BASE}/conversations`, { cache: 'no-store' });
  } catch (err) {
    if (err?.status === 401) return [];
    throw err;
  }
}

export async function deleteConversation(conversationId) {
  return safeFetchJson(`${API_BASE}/conversations/${encodeURIComponent(conversationId)}`, {
    method: 'DELETE',
  });
}

export async function renameConversation(conversationId, title) {
  return safeFetchJson(`${API_BASE}/conversations/${encodeURIComponent(conversationId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
}

export async function fetchCurrentUser() {
  try {
    return await safeFetchJson(`${API_BASE}/auth/me`, { cache: 'no-store' });
  } catch (err) {
    return {
      authenticated: false,
      user: null,
      unavailable: true,
      status: err?.status || 503,
      error: err?.message || 'Account storage is temporarily unavailable.',
    };
  }
}

export async function signUpAccount({ email, password, name }) {
  return safeFetchJson(`${API_BASE}/auth/signup`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password, name }),
  });
}

export async function signInAccount({ email, password }) {
  return safeFetchJson(`${API_BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });
}

export async function signOutAccount() {
  return safeFetchJson(`${API_BASE}/auth/logout`, {
    method: 'POST',
  });
}

export async function updateDisplayName(displayName) {
  return safeFetchJson(`${API_BASE}/auth/profile`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ displayName }),
  });
}

export async function fetchGoogleAuthConfig() {
  try {
    return await safeFetchJson(`${API_BASE}/auth/google/config`, { cache: 'no-store' });
  } catch (err) {
    return {
      enabled: false,
      tokenSignInEnabled: false,
      clientId: null,
      unavailable: true,
      error: err?.message || 'Unable to verify Google Sign-In status right now.',
    };
  }
}

export function getGoogleAuthStartUrl() {
  return `${API_BASE}/auth/google/start`;
}

export async function fetchProjects() {
  try {
    return await safeFetchJson(`${API_BASE}/projects`);
  } catch (err) {
    return [];
  }
}

export async function fetchProjectDetails(id) {
  try {
    return await safeFetchJson(`${API_BASE}/projects/${id}`);
  } catch (err) {
    return null;
  }
}

export async function createResearchProject(formData) {
  return safeFetchJson(`${API_BASE}/research`, {
    method: 'POST',
    body: formData
  });
}

export function getClientTimezone() {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return tz && typeof tz === 'string' ? tz : null;
  } catch {
    return null;
  }
}

export async function sendChatMessage(message, projectId = null, conversationId = null, pendingAction = null, lastTopic = null, correlation = {}, conversationHistory = []) {
  const timezone = correlation.timezone ?? getClientTimezone();
  return safeFetchJson(`${API_BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, projectId, conversationId, pendingAction, lastTopic, conversationHistory, ...(timezone ? { timezone } : {}), ...correlation })
  });
}

// Shared SSE reader for /api/chat/stream. Emits three frame kinds:
//   activity -> onActivity(data)   (real planner/retrieval/synthesis steps)
//   token    -> onToken(text)      (incremental answer text from the provider)
//   final    -> resolves with the authoritative result dict
//   error    -> rejects
async function streamChat(body, { onActivity = () => {}, onToken = () => {}, signal } = {}) {
  const lifecycleStarted = typeof performance !== 'undefined' ? performance.now() : Date.now();
  let firstDeltaLogged = false;
  console.debug('[Atlas stream request]', {
    at: lifecycleStarted,
    messageLength: String(body.message || '').length,
  });
  const response = await fetch(`${API_BASE}/chat/stream`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
    ,signal
  });
  if (!response.ok || !response.body) {
    let detail = '';
    try { detail = (await response.clone().text()).slice(0, 500); } catch { detail = ''; }
    console.error('[API STREAM ERROR]', { status: response.status, body: detail });
    let message = `Server error (${response.status})`;
    try {
      const parsed = JSON.parse(detail);
      message = parsed.detail || parsed.error || parsed.message || message;
    } catch { /* keep status-only message for non-JSON responses */ }
    const err = new Error(message);
    err.status = response.status;
    throw err;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = ''; let finalResult = null; let reconstructed = '';
  const consumeFrame = (frame) => {
    const normalized = String(frame || '').replace(/\r\n/g, '\n');
    const kind = ((normalized.match(/^event:\s*(.+)$/m) || [])[1] || '').trim();
    const dataLines = normalized
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart());
    const raw = dataLines.join('\n').trim();
    if (!raw) return;
    let data;
    try {
      data = JSON.parse(raw);
    } catch (parseErr) {
      console.warn('[Atlas SSE malformed JSON frame skipped]', parseErr?.message);
      return;
    }
    if (kind === 'activity' || ['plan','search_start','search_result','read_source','source_checked','synthesizing','verifying','progress'].includes(kind)) onActivity(data);
    else if (kind === 'reset') {
      reconstructed = data.text || '';
      onToken(data.text || '', { replace: true });
    }
    else if (kind === 'token' || kind === 'answer_delta') {
      if (data.text) {
        reconstructed += data.text;
        if (!firstDeltaLogged) {
          firstDeltaLogged = true;
          console.debug('[Atlas stream first delta]', { at: performance.now(), elapsed: performance.now() - lifecycleStarted });
        }
        onToken(data.text);
      }
    }
    else if (kind === 'sources') onActivity({ ...data, stage: 'sources', label: 'Sources retrieved', status: 'completed', eventType: kind });
    else if (kind === 'final') {
      finalResult = data;
      console.debug('[Atlas stream message complete]', { at: performance.now(), elapsed: performance.now() - lifecycleStarted });
    }
    else if (kind === 'error') throw new Error(data.error || 'Stream failed');
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      const frames = buffer.split('\n\n'); buffer = frames.pop() || '';
      frames.forEach(consumeFrame);
    }
    // A proxy/serverless runtime can close immediately after the final event;
    // consume a valid unterminated final frame instead of reporting a false error.
    buffer += decoder.decode().replace(/\r\n/g, '\n');
    if (buffer.trim()) consumeFrame(buffer);
  } finally {
    try { await reader.cancel(); } catch { /* already closed */ }
    try { reader.releaseLock(); } catch { /* already released */ }
  }
  if (!finalResult) {
    if (reconstructed && reconstructed.trim()) {
      finalResult = {
        response: reconstructed,
        answer: reconstructed,
        sources: [],
        activity: [],
        activityTier: 'none',
        taskCategory: 'GENERAL_KNOWLEDGE',
        incomplete: true,
      };
    } else {
      throw new Error('Stream ended without a final response.');
    }
  }
  // Permanent transport safety check. The server hash covers the exact saved
  // response; compare it to the text reconstructed from every delta.
  if (finalResult.contentHash && typeof crypto !== 'undefined' && crypto.subtle) {
    const normFinal = String(finalResult.response || '').replace(/\r\n/g, '\n');
    const normReconstructed = String(reconstructed || '').replace(/\r\n/g, '\n');
    const bytes = new TextEncoder().encode(normFinal);
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const hash = Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, '0')).join('');
    const reconstructedHashBytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(normReconstructed));
    const reconstructedHash = Array.from(new Uint8Array(reconstructedHashBytes)).map((b) => b.toString(16).padStart(2, '0')).join('');
    const matched = hash === finalResult.contentHash && (hash === reconstructedHash || normReconstructed.trim() === normFinal.trim());
    finalResult.streamIntegrity = { matched, displayedHash: reconstructedHash, savedHash: hash };
    if (!matched && normReconstructed) console.warn('[Atlas stream integrity mismatch]', finalResult.streamIntegrity);
  }
  return finalResult;
}

export async function sendDeepResearchStream(message, projectId = null, conversationId = null, pendingAction = null, lastTopic = null, correlation = {}, conversationHistory = [], onActivity = () => {}, onToken = () => {}, signal = undefined, attachments = []) {
  const timezone = correlation.timezone ?? getClientTimezone();
  return streamChat(
    { message, projectId, conversationId, pendingAction, lastTopic, conversationHistory, attachments, ...(timezone ? { timezone } : {}), ...correlation },
    { onActivity, onToken, signal }
  );
}

// Normal-answer path over SSE so answer text renders token-by-token. The final
// frame still carries the authoritative, post-processed response for reconcile.
export async function sendChatStream(message, projectId = null, conversationId = null, { onToken = () => {}, onActivity = () => {}, conversationHistory = [], correlation = {}, signal, variation = false, previousAnswer = '', model = null, searchMode = 'auto', ragMode = 'auto', mode = 'auto', deepResearch = false, attachments = [] } = {}) {
  const timezone = correlation.timezone ?? getClientTimezone();
  return streamChat(
    { message, projectId, conversationId, pendingAction: null, lastTopic: null, conversationHistory, variation, previousAnswer, model, searchMode, ragMode, mode, deepResearch, attachments, ...(timezone ? { timezone } : {}), ...correlation },
    { onActivity, onToken, signal }
  );
}

export async function uploadRagDocument(file, workflow = 'knowledge_base') {
  if (file && Number(file.size || 0) > CHUNK_UPLOAD_THRESHOLD_BYTES && typeof file.slice === 'function') {
    const uploadId = `upl_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
    const totalChunks = Math.ceil(file.size / UPLOAD_CHUNK_BYTES);
    for (let idx = 0; idx < totalChunks; idx += 1) {
      const start = idx * UPLOAD_CHUNK_BYTES;
      const end = Math.min(file.size, start + UPLOAD_CHUNK_BYTES);
      const chunkForm = new FormData();
      chunkForm.append('chunk', file.slice(start, end), file.name || 'document');
      chunkForm.append('upload_id', uploadId);
      chunkForm.append('chunk_index', String(idx));
      await safeFetchJson(`${API_BASE}/files/chunk`, {
        method: 'POST',
        body: chunkForm,
      });
    }
    return safeFetchJson(`${API_BASE}/files/chunk/complete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        upload_id: uploadId,
        filename: file.name || 'document',
        total_chunks: totalChunks,
        workflow,
      }),
    });
  }
  const formData = new FormData();
  formData.append('file', file);
  formData.append('workflow', workflow);
  return safeFetchJson(`${API_BASE}/files`, {
    method: 'POST',
    body: formData,
  });
}

export async function fetchVoiceConfig() {
  return safeFetchJson(`${API_BASE}/voice/config`);
}

export async function transcribeVoiceAudio(audioBlob, filename = 'voice.webm') {
  const formData = new FormData();
  formData.append('file', audioBlob, filename);
  return safeFetchJson(`${API_BASE}/voice/transcribe`, {
    method: 'POST',
    body: formData,
  });
}

export function getDocumentDownloadUrl(fileId) {
  return `${API_BASE}/files/${encodeURIComponent(fileId)}/download`;
}

export async function listRagDocuments() {
  return safeFetchJson(`${API_BASE}/documents`);
}

export async function deleteRagDocument(fileId) {
  return safeFetchJson(`${API_BASE}/documents/${encodeURIComponent(fileId)}`, {
    method: 'DELETE',
  });
}

export async function sendControlSignal(projectId, signal) {
  return safeFetchJson(`${API_BASE}/projects/${projectId}/control`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ signal })
  });
}

export async function searchDatasets(query, limit = 6) {
  const params = new URLSearchParams({ q: query, limit: String(limit) });
  return safeFetchJson(`${API_BASE}/datasets/search?${params.toString()}`);
}

export async function inspectDataset(urlOrRepoId) {
  return safeFetchJson(`${API_BASE}/datasets/inspect`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url: urlOrRepoId })
  });
}

export async function approveDataset(repoId, researchQuery, opts = {}) {
  return safeFetchJson(`${API_BASE}/datasets/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      repoId,
      researchQuery,
      budget: opts.budget ?? 60,
      maxExperiments: opts.maxExperiments ?? 5
    })
  });
}

export async function fetchProjectDataset(id) {
  try {
    return await safeFetchJson(`${API_BASE}/projects/${id}/dataset`);
  } catch (err) {
    return null;
  }
}

export async function fetchProjectBaselines(id) {
  try {
    return await safeFetchJson(`${API_BASE}/projects/${id}/baselines`);
  } catch (err) {
    return [];
  }
}

export async function fetchProjectTree(id) {
  try {
    return await safeFetchJson(`${API_BASE}/projects/${id}/tree`);
  } catch (err) {
    return [];
  }
}

export async function fetchProjectErrorAnalysis(id) {
  try {
    return await safeFetchJson(`${API_BASE}/projects/${id}/error-analysis`);
  } catch (err) {
    return null;
  }
}

export async function fetchProjectLiterature(id) {
  try {
    return await safeFetchJson(`${API_BASE}/projects/${id}/literature`);
  } catch (err) {
    return [];
  }
}

export async function fetchProjectReport(id) {
  try {
    const data = await safeFetchJson(`${API_BASE}/projects/${id}/report`);
    return data ? data.report : null;
  } catch (err) {
    return null;
  }
}

// Structured research state (§14): the single endpoint that serves the full
// researchSession/goal/questions/literature/datasets/hypotheses/experiments/
// results/analysis/pipeline/reasoning shape. The workspace currently derives
// the same view client-side from the per-artifact endpoints; this keeps the
// server-side structured state available to any client (mobile, API, tests).
export async function fetchResearchState(id) {
  try {
    return await safeFetchJson(`${API_BASE}/projects/${id}/research-state`);
  } catch (err) {
    return null;
  }
}

export async function fetchFinetuningStatus() {
  try {
    return await safeFetchJson(`${API_BASE}/finetuning/status`);
  } catch (err) {
    return null;
  }
}
