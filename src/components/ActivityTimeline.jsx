import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';

/**
 * Intelligent AI Activity Timeline.
 * Supports Tier 0 (hidden), Tier 1 (compact indicator), and Tier 2 (full expandable research timeline).
 * Never displays misleading confidence labels or stale "Working..." states.
 */
export default function ActivityTimeline({
  activities = [],
  isLoading = false,
  mode = 'normal', // 'normal' | 'deep'
  tier = 'full',   // 'none' | 'compact' | 'full'
}) {
  const [isExpanded, setIsExpanded] = useState(isLoading);

  // Sanitize and filter activities: remove unverified confidence & stale placeholders
  const validActivities = (activities || []).filter((act) => {
    if (!act || typeof act !== 'object') return false;
    const label = String(act.label || '').toLowerCase();
    if (label.includes('not checked against sources') || label.includes('not checked')) return false;
    if (!isLoading && label === 'working…' && !act.detail) return false;
    return true;
  });

  // Tier 0: Direct answers have no activity display
  if (tier === 'none' || mode === 'hidden') return null;

  // Tier 1: Compact single-line indicator for targeted tool/retrieval operations
  if (tier === 'compact') {
    if (!isLoading) {
      const lastDone = validActivities.filter((a) => a.status === 'completed').pop();
      if (!lastDone) return null;
      return (
        <motion.div
          initial={{ opacity: 0, y: 2 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2, ease: 'easeOut' }}
          className="my-1.5 flex items-center gap-1.5 text-xs text-[var(--text-muted)]"
        >
          <svg className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400 flex-shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
            <polyline points="20 6 9 17 4 12" />
          </svg>
          <span className="truncate">{typeof lastDone.label === 'string' ? lastDone.label : 'Operation completed'}</span>
        </motion.div>
      );
    }

    const active = validActivities.find((a) => a.status === 'running') || validActivities[validActivities.length - 1];
    const text = active?.label || 'Thinking…';
    return (
      <motion.div
        initial={{ opacity: 0, y: 3 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.2, ease: 'easeOut' }}
        className="my-2 flex items-center gap-2 text-[13px] w-fit"
      >
        <span className="inline-block h-2 w-2 rounded-full bg-[var(--text-secondary)] animate-pulse flex-shrink-0" />
        <span className="atlas-thinking-shimmer font-medium truncate max-w-xs">{text}</span>
        {active?.detail && active.detail !== text && (
          <span className="text-[var(--text-muted)] text-xs truncate max-w-sm hidden sm:inline">· {active.detail}</span>
        )}
      </motion.div>
    );
  }

  // Tier 2: Full Deep Research Activity Timeline
  if (validActivities.length === 0) {
    if (!isLoading) return null;
    return (
      <motion.div
        initial={{ opacity: 0, y: 3 }}
        animate={{ opacity: 1, y: 0 }}
        className="flex items-center gap-2 text-[13px] my-2 w-fit"
      >
        <span className="inline-block h-2 w-2 rounded-full bg-[var(--text-secondary)] animate-pulse flex-shrink-0" />
        <span className="atlas-thinking-shimmer font-medium">Thinking…</span>
      </motion.div>
    );
  }

  // Identify latest or active step (when !isLoading, all running steps are treated as completed)
  const activeStep = isLoading
    ? (validActivities.find((a) => a.status === 'running') || validActivities[validActivities.length - 1])
    : validActivities[validActivities.length - 1];
  const completedCount = isLoading
    ? validActivities.filter((a) => a.status === 'completed').length
    : validActivities.length;

  return (
    <div className="my-2.5 w-full max-w-xl">
      {/* Minimalist GPT / Claude-style Collapsible Thinking Header */}
      <button
        type="button"
        onClick={() => setIsExpanded((prev) => !prev)}
        className="group flex items-center gap-2 py-1 text-[13px] text-[var(--text-secondary)] hover:text-[var(--text-main)] transition-colors cursor-pointer"
        aria-expanded={isExpanded}
        aria-label="Toggle research activity details"
      >
        <div className="flex items-center gap-2 min-w-0">
          {isLoading ? (
            <span className="inline-block h-2 w-2 rounded-full bg-[var(--text-secondary)] animate-pulse flex-shrink-0" />
          ) : (
            <svg className="h-3.5 w-3.5 text-[var(--text-muted)] flex-shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
              <circle cx="12" cy="12" r="9" />
              <polyline points="9 12 11.2 14.2 15.5 9.8" />
            </svg>
          )}

          <span className={`font-medium truncate ${isLoading ? 'atlas-thinking-shimmer' : 'text-[var(--text-secondary)] group-hover:text-[var(--text-main)]'}`}>
            {isLoading
              ? (typeof activeStep?.label === 'string' && activeStep.label !== 'Working…' ? activeStep.label : 'Evaluating sources…')
              : `${completedCount} step${completedCount === 1 ? '' : 's'} completed`}
          </span>

          {activeStep?.detail && isLoading && (
            <span className="text-[var(--text-muted)] text-xs truncate hidden sm:inline">
              · {typeof activeStep.detail === 'string' ? activeStep.detail : JSON.stringify(activeStep.detail)}
            </span>
          )}
        </div>

        <svg
          className={`h-3.5 w-3.5 text-[var(--text-muted)] group-hover:text-[var(--text-main)] transform transition-transform duration-200 ${isExpanded ? 'rotate-180' : ''}`}
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <polyline points="6 9 12 15 18 9" />
        </svg>
      </button>

      {/* Expanded Chronological Timeline */}
      <AnimatePresence>
        {isExpanded && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
            className="overflow-hidden"
          >
            <div className="mt-1.5 ml-1 pl-3.5 py-1.5 border-l border-[var(--border-subtle)] space-y-2 text-xs">
              {validActivities.map((act, idx) => {
                const isRunning = isLoading && act.status === 'running';
                const isFailed = act.status === 'failed';
                const labelText = typeof act.label === 'string' ? act.label : JSON.stringify(act.label || '');
                // Sanitize label so "Working…" never appears after completion
                const displayLabel = !isLoading && labelText === 'Working…' ? (act.detail || 'Step completed') : labelText;

                return (
                  <motion.div
                    key={act.id || idx}
                    initial={{ opacity: 0, x: -4 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ duration: 0.18, delay: Math.min(idx * 0.03, 0.15) }}
                    className="flex items-start gap-2"
                  >
                    {/* Status Glyph */}
                    <div className="pt-0.5 flex-shrink-0">
                      {isRunning ? (
                        <span className="inline-block h-2 w-2 mt-1 rounded-full bg-[var(--text-secondary)] animate-pulse" />
                      ) : isFailed ? (
                        <svg className="h-3.5 w-3.5 text-rose-500" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                          <line x1="18" y1="6" x2="6" y2="18" />
                          <line x1="6" y1="6" x2="18" y2="18" />
                        </svg>
                      ) : (
                        <span className="inline-block h-1.5 w-1.5 mt-1.5 rounded-full bg-[var(--text-muted)]" />
                      )}
                    </div>

                    {/* Step Content */}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className={`font-medium leading-snug ${isRunning ? 'atlas-thinking-shimmer' : isFailed ? 'text-rose-500' : 'text-[var(--text-secondary)]'}`}>
                          {displayLabel}
                        </span>
                        {act.timestamp && (
                          <span className="text-[10px] text-[var(--text-muted)] flex-shrink-0">
                            {typeof act.timestamp === 'number'
                              ? new Date(act.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
                              : String(act.timestamp)}
                          </span>
                        )}
                      </div>

                      {act.detail && act.detail !== act.label && (
                        <p className="text-[11px] text-[var(--text-muted)] mt-0.5 break-words">
                          {typeof act.detail === 'string' ? act.detail : JSON.stringify(act.detail)}
                        </p>
                      )}
                    </div>
                  </motion.div>
                );
              })}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
