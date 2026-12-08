import React, { useMemo, useState } from 'react';

/**
 * Theme-aware History View displaying saved conversations with search, active state, and delete.
 */
export default function HistoryView({
  historyItems = [],
  activeConversationId = null,
  currentUser = null,
  historyLoadState = 'idle',
  onRetryLoad,
  onSelectHistoryItem,
  onDeleteHistoryItem,
  onRenameHistoryItem,
}) {
  const [query, setQuery] = useState('');
  const [editingId, setEditingId] = useState(null);
  const [titleDraft, setTitleDraft] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return historyItems;
    return historyItems.filter((item) => {
      const title = String(item.title || item.question || '').toLowerCase();
      const summary = String(item.summary || '').toLowerCase();
      return title.includes(q) || summary.includes(q);
    });
  }, [historyItems, query]);

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4 max-w-4xl mx-auto w-full select-none font-sans min-w-0 pb-32 animate-panel-entrance text-[var(--text-body)]">
      <div className="border-b border-[var(--border-subtle)] pb-3 flex items-center justify-between font-sans">
        <div>
          <h2 className="text-base font-semibold text-[var(--text-main)] font-sans flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-[var(--accent-amber)]" />
            Conversation History
          </h2>
          <p className="text-xs text-[var(--text-secondary)] mt-0.5 font-sans">
            Your saved chats and research sessions
          </p>
        </div>
        <span className="text-xs font-mono text-[var(--text-muted)]">
          Total: {historyItems.length}
        </span>
      </div>

      {historyItems.length > 0 && (
        <div>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search conversations…"
            aria-label="Search conversations"
            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--surface)] px-3.5 py-2 text-xs text-[var(--text-main)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-amber)]"
          />
        </div>
      )}

      {!currentUser ? (
        <div className="bg-[var(--surface)] border border-[var(--border-subtle)] rounded-xl p-8 text-center space-y-2 font-sans">
          <p className="text-xs text-[var(--text-secondary)] font-sans">
            Sign in to view saved chats.
          </p>
          <p className="text-xs text-[var(--text-muted)] font-sans">
            Your conversation history is private to your account.
          </p>
        </div>
      ) : historyLoadState === 'loading' ? (
        <div className="bg-[var(--surface)] border border-[var(--border-subtle)] rounded-xl p-8 text-center space-y-2 font-sans">
          <p className="text-xs text-[var(--text-secondary)] font-sans">
            Loading saved chats…
          </p>
        </div>
      ) : historyLoadState === 'unavailable' ? (
        <div className="bg-[var(--surface)] border border-[var(--border-subtle)] rounded-xl p-8 text-center space-y-3 font-sans">
          <p className="text-xs text-[var(--text-secondary)] font-sans">
            Conversation history is temporarily unavailable.
          </p>
          {onRetryLoad && (
            <button
              type="button"
              onClick={onRetryLoad}
              className="px-3 py-1.5 text-xs font-medium rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-alt)] text-[var(--text-main)] hover:bg-[var(--surface-hover)] cursor-pointer"
            >
              Retry
            </button>
          )}
        </div>
      ) : filtered.length === 0 ? (
        <div className="bg-[var(--surface)] border border-[var(--border-subtle)] rounded-xl p-8 text-center space-y-2 font-sans">
          <p className="text-xs text-[var(--text-secondary)] font-sans">
            {historyItems.length === 0 ? 'No conversation history recorded yet.' : 'No matching conversations found.'}
          </p>
          <p className="text-xs text-[var(--text-muted)] font-sans">
            Your submitted questions and research sessions will appear here.
          </p>
        </div>
      ) : (
        <div className="space-y-2.5 font-sans">
          {filtered.map((item, idx) => {
            const id = item.conversationId || item.id;
            const isActive = activeConversationId && id === activeConversationId;
            const displayTitle = typeof (item.title || item.question) === 'string'
              ? (item.title || item.question)
              : (item.title?.main || 'Research Session');
            const isEditing = Boolean(id && editingId === id);
            return (
              <div
                key={id || idx}
                className={`group flex items-center gap-2 rounded-xl border p-3.5 nav-item-transition font-sans ${
                  isActive
                    ? 'bg-[var(--surface-hover)] border-[var(--accent-amber)]'
                    : 'bg-[var(--surface)] hover:bg-[var(--surface-hover)] border-[var(--border-subtle)]'
                }`}
              >
                {isEditing ? (
                  <form
                    className="flex-1 flex items-center gap-2 min-w-0"
                    onSubmit={(e) => {
                      e.preventDefault();
                      const next = titleDraft.trim();
                      if (next && onRenameHistoryItem) onRenameHistoryItem(id, next);
                      setEditingId(null);
                    }}
                  >
                    <input
                      type="text"
                      value={titleDraft}
                      autoFocus
                      aria-label="Edit conversation title"
                      onChange={(e) => setTitleDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') setEditingId(null);
                      }}
                      className="flex-1 min-w-0 rounded-lg border border-[var(--accent-amber)] bg-[var(--bg-main)] px-2.5 py-1 text-xs text-[var(--text-main)] focus:outline-none"
                    />
                    <button
                      type="submit"
                      className="px-2.5 py-1 rounded-lg bg-[var(--text-main)] text-[var(--bg-main)] text-xs font-medium cursor-pointer"
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingId(null)}
                      className="px-2 py-1 rounded-lg border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)] cursor-pointer"
                    >
                      Cancel
                    </button>
                  </form>
                ) : (
                  <button
                    type="button"
                    onClick={() => onSelectHistoryItem?.(item)}
                    className="flex-1 min-w-0 text-left space-y-1 cursor-pointer"
                  >
                    <div className="flex items-center justify-between gap-2 text-xs font-sans">
                      <span className="font-semibold text-[var(--text-main)] truncate">
                        {displayTitle}
                      </span>
                      <span className="text-[11px] font-normal text-[var(--text-muted)] shrink-0">
                        {typeof item.timestamp === 'string' ? item.timestamp : 'Recent'}
                      </span>
                    </div>
                    {item.summary && (
                      <p className="text-xs text-[var(--text-secondary)] line-clamp-2 font-sans">
                        {typeof item.summary === 'string' ? item.summary : JSON.stringify(item.summary)}
                      </p>
                    )}
                  </button>
                )}
                {!isEditing && onRenameHistoryItem && id && (
                  <button
                    type="button"
                    onClick={() => {
                      setEditingId(id);
                      setTitleDraft(displayTitle);
                    }}
                    aria-label="Rename conversation"
                    title="Rename conversation"
                    className="opacity-70 group-hover:opacity-100 p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--text-main)] hover:bg-[var(--surface-alt)] transition-colors cursor-pointer shrink-0"
                  >
                    <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                      <path d="M12 20h9" />
                      <path d="M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z" />
                    </svg>
                  </button>
                )}
                {!isEditing && onDeleteHistoryItem && id && (
                  <button
                    type="button"
                    onClick={() => onDeleteHistoryItem(id)}
                    aria-label="Delete conversation"
                    title="Delete conversation"
                    className="opacity-70 group-hover:opacity-100 p-1.5 rounded-lg text-[var(--text-muted)] hover:text-red-500 hover:bg-red-500/10 transition-colors cursor-pointer shrink-0"
                  >
                    <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                      <polyline points="3 6 5 6 21 6" />
                      <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                      <path d="M10 11v6M14 11v6" />
                    </svg>
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
