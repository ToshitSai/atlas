export const CHAT_MODEL_OPTIONS = [
  {
    id: 'Atlas Research (Gen-4 Local)',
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

export function findChatModelOption(selectedModel) {
  return (
    CHAT_MODEL_OPTIONS.find(
      (m) => m.id === selectedModel || m.name === selectedModel || m.label === selectedModel
    ) || CHAT_MODEL_OPTIONS[0]
  );
}
