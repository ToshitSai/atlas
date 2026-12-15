export const CLOUDFLARE_MODEL_ID = 'Atlas Cloud (Qwen 3.8)';
export const CLOUDFLARE_MODEL_KEY = '@cf/qwen/qwen3.8-27b';
export const LOCAL_DEFAULT_MODEL_ID = 'Atlas Research (Gen-4 Local)';

export const CHAT_MODEL_OPTIONS = [
  {
    id: CLOUDFLARE_MODEL_ID,
    modelKey: CLOUDFLARE_MODEL_KEY,
    label: 'Atlas Cloud',
    name: 'Atlas Cloud (Qwen 3.8)',
    tag: 'Qwen 3.8',
    provider: 'Cloudflare Workers AI',
    desc: 'General-purpose reasoning, coding, research, and writing.',
    contextLabel: 'Long context',
    isLocal: false,
    badge: 'CLOUD',
  },
  {
    id: LOCAL_DEFAULT_MODEL_ID,
    modelKey: 'qwen3-1.7b-gen4',
    label: 'Atlas Research',
    name: 'Atlas Research (Gen-4)',
    tag: 'Gen-4 · Qwen3',
    provider: 'Local Qwen3',
    desc: 'Specialized scientific planning and experiment analysis.',
    contextLabel: 'Compact context',
    isLocal: true,
    badge: 'LOCAL',
  },
  {
    id: 'Qwen 3 (Local)',
    modelKey: 'qwen3-1.7b-gen4',
    label: 'Qwen 3',
    name: 'Qwen 3 (Gen-4)',
    tag: 'Qwen3',
    provider: 'Qwen Local',
    desc: 'Direct Qwen 3 model for reasoning, synthesis, and coding.',
    contextLabel: 'Compact context',
    isLocal: true,
    badge: 'QWEN',
  },
  {
    id: 'Atlas Large',
    modelKey: 'claude-sonnet-4-6',
    label: 'Atlas Large',
    name: 'Atlas Large (Claude)',
    tag: 'Claude',
    provider: 'Anthropic Cloud',
    desc: 'Advanced reasoning, coding and complex tasks.',
    contextLabel: 'Extended context',
    isLocal: false,
    badge: 'CLOUD',
  },
  {
    id: 'Atlas Balanced',
    modelKey: 'gpt-4o-mini',
    label: 'Atlas Balanced',
    name: 'Atlas Balanced (GPT-4o)',
    tag: 'GPT-4o',
    provider: 'OpenAI Cloud',
    desc: 'General-purpose intelligence and multimodal tasks.',
    contextLabel: 'Long context',
    isLocal: false,
    badge: 'CLOUD',
  },
  {
    id: 'Atlas Fast',
    modelKey: 'gemini-2.5-flash-lite',
    label: 'Atlas Fast',
    name: 'Atlas Fast (Gemini)',
    tag: 'Gemini',
    provider: 'Google Cloud',
    desc: 'Fast responses and everyday assistance.',
    contextLabel: 'Very long context',
    isLocal: false,
    badge: 'CLOUD',
  },
  {
    id: 'Mistral',
    modelKey: 'mistral-large-latest',
    label: 'Mistral',
    name: 'Mistral (Cloud)',
    tag: 'Mistral',
    provider: 'Mistral Cloud',
    desc: 'Fast multilingual and analytical reasoning.',
    contextLabel: 'Long context',
    isLocal: false,
    badge: 'CLOUD',
  },
];

const LOCAL_ONLY_ALIASES = new Set([
  'atlas research (gen-4 local)',
  'atlas research (gen-4)',
  'atlas research',
  'qwen 3 (local)',
  'qwen 3 (gen-4)',
  'qwen 3',
  'qwen3-1.7b-gen4',
]);

export function isHostedDeployment(hostname = undefined) {
  const host = String(
    hostname !== undefined
      ? hostname
      : (typeof window !== 'undefined' && window.location ? window.location.hostname : '')
  ).trim().toLowerCase();
  if (!host) return false;
  if (
    host === 'localhost' ||
    host === '127.0.0.1' ||
    host === '::1' ||
    host === '[::1]' ||
    host.endsWith('.localhost')
  ) {
    return false;
  }
  return true;
}

export function getDefaultModelId(hostname = undefined) {
  return isHostedDeployment(hostname) ? CLOUDFLARE_MODEL_ID : LOCAL_DEFAULT_MODEL_ID;
}

export function isLocalOnlyModelSelection(selectedModel) {
  const norm = String(selectedModel || '').trim().toLowerCase();
  return Boolean(norm && LOCAL_ONLY_ALIASES.has(norm));
}

export function resolveInitialSelectedModel(savedValue, hostname = undefined) {
  const defaultId = getDefaultModelId(hostname);
  const raw = String(savedValue || '').trim();
  if (!raw) return defaultId;
  if (isHostedDeployment(hostname) && isLocalOnlyModelSelection(raw)) {
    return CLOUDFLARE_MODEL_ID;
  }
  return raw;
}

export function findChatModelOption(selectedModel, hostname = undefined) {
  const target = String(selectedModel || '').trim();
  const matched = CHAT_MODEL_OPTIONS.find(
    (m) => m.id === target || m.name === target || m.label === target || m.modelKey === target
  );
  if (matched) return matched;
  const defaultId = getDefaultModelId(hostname);
  return CHAT_MODEL_OPTIONS.find((m) => m.id === defaultId) || CHAT_MODEL_OPTIONS[0];
}

export function resolveBackendModelIdentifier(selectedModel, hostname = undefined) {
  const opt = findChatModelOption(selectedModel, hostname);
  return opt?.modelKey || selectedModel || CLOUDFLARE_MODEL_KEY;
}
