import React, { useEffect, useMemo, useState } from 'react';
import AtlasLogo from './AtlasLogo';

/**
 * Sidebar Navigation & Mobile Drawer:
 * Fixed 328px left rail on desktop, 86vw slide-in drawer on mobile.
 */
export default function Sidebar({
  activeNav = 'research',
  onSelectNav,
  onNewQuestion,
  onOpenSettings,
  isMobileOpen = false,
  onMobileClose,
  historyItems = [],
  activeConversationId = null,
  onSelectHistoryItem,
  onDeleteHistoryItem,
  currentUser = null,
  onOpenAuth,
  onSignOut,
  onRenameUser,
  theme = 'system',
  onThemeChange,
  isOpen = true,
  onToggleSidebar,
}) {
  const [historySearch, setHistorySearch] = useState('');
  const [isRenaming, setIsRenaming] = useState(false);
  const [nameDraft, setNameDraft] = useState('');
  const [renameBusy, setRenameBusy] = useState(false);
  const [renameError, setRenameError] = useState('');

  const filteredHistory = useMemo(() => {
    const q = historySearch.trim().toLowerCase();
    if (!q) return historyItems;
    return historyItems.filter((chat) => {
      const label = typeof (chat.title || chat.question) === 'string'
        ? (chat.title || chat.question)
        : (chat.title?.main || '');
      return label.toLowerCase().includes(q);
    });
  }, [historyItems, historySearch]);

  const startRename = () => {
    setNameDraft(currentUser?.displayName || '');
    setRenameError('');
    setIsRenaming(true);
  };

  const submitRename = async (e) => {
    e?.preventDefault();
    const trimmed = nameDraft.trim();
    if (!trimmed) {
      setRenameError('Name cannot be empty.');
      return;
    }
    setRenameBusy(true);
    setRenameError('');
    try {
      await onRenameUser?.(trimmed);
      setIsRenaming(false);
    } catch (err) {
      setRenameError(err?.message || 'Could not update name.');
    } finally {
      setRenameBusy(false);
    }
  };
  useEffect(() => {
    if (!isMobileOpen) return undefined;
    const closeOnEscape = (event) => { if (event.key === 'Escape') onMobileClose?.(); };
    document.addEventListener('keydown', closeOnEscape);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', closeOnEscape);
      document.body.style.overflow = previousOverflow;
    };
  }, [isMobileOpen, onMobileClose]);
  const navItems = [
    {
      id: 'research',
      label: 'Research',
      icon: <AtlasLogo className="w-4 h-4" />,
    },
    {
      id: 'experiments',
      label: 'Experiments',
      icon: (
        <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M9 3v2m6-2v2M9 19v2m6-2v2M3 9h2m-2 6h2m14-6h2m-2 6h2" />
          <rect x="7" y="7" width="10" height="10" rx="2" />
        </svg>
      ),
    },
    {
      id: 'sources',
      label: 'Sources',
      icon: (
        <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
          <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
        </svg>
      ),
    },
    {
      id: 'hypotheses',
      label: 'Hypotheses',
      icon: (
        <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 1 1 7.072 0l-.548.547A3.374 3.374 0 0 0 14 18.469V19a2 2 0 1 1-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z" />
        </svg>
      ),
    },
    {
      id: 'reports',
      label: 'Reports',
      icon: (
        <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <polyline points="14 2 14 8 20 8" />
          <line x1="16" y1="13" x2="8" y2="13" />
          <line x1="16" y1="17" x2="8" y2="17" />
          <polyline points="10 9 9 9 8 9" />
        </svg>
      ),
    },
    {
      id: 'history',
      label: 'History',
      icon: (
        <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="10" />
          <polyline points="12 6 12 12 16 14" />
        </svg>
      ),
    },
    {
      id: 'training',
      label: 'Model Training',
      icon: (
        <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83" />
        </svg>
      ),
    },
  ];

  const content = (
    <div style={{ width: 'var(--sidebar-w, 328px)', minWidth: 'var(--sidebar-w, 328px)', flex: '0 0 var(--sidebar-w, 328px)' }} className="sidebar-inner relative flex min-w-0 flex-col h-full select-none bg-[var(--bg-left-nav)] box-border whitespace-nowrap">
      {/* Top Header & New Chat Action */}
      <div className="w-full box-border px-[19px] pt-[20px] pb-0 shrink-0">
        {/* Brand Mark & Title */}
          <div className="flex items-center justify-between gap-2 px-1 pt-1">
          <div className="flex items-center gap-2 min-w-0">
            <span className="grid grid-cols-3 gap-[2px] w-[31px] h-5 shrink-0" aria-hidden="true">
              <i className="rounded-[1px] bg-[#FFD800]" /><i className="rounded-[1px] bg-[#0D0C0A]" /><i className="rounded-[1px] bg-[#FFD800]" />
              <i className="rounded-[1px] bg-[#FFD800]" /><i className="rounded-[1px] bg-[#FFD800]" /><i className="rounded-[1px] bg-[#FFD800]" />
            </span>
            <div className="min-w-0">
              <span className="font-bold text-[19px] tracking-normal text-[var(--text-main)] block leading-none truncate font-sans">
                Atlas
              </span>
            </div>
          </div>

          {onToggleSidebar && (
            <button type="button" onClick={onToggleSidebar} aria-label="Hide sidebar" title="Hide sidebar" className="hidden md:flex absolute top-4 right-[19px] h-9 w-9 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text-main)]">
              <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="4" y="4" width="6" height="6"/><rect x="14" y="4" width="6" height="6"/><rect x="4" y="14" width="6" height="6"/><rect x="14" y="14" width="6" height="6"/></svg>
            </button>
          )}

          {/* Close drawer button for mobile */}
          {onMobileClose && (
            <button
              type="button"
              onClick={onMobileClose}
              aria-label="Close navigation"
              className="md:hidden p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)] transition-colors cursor-pointer"
            >
              <svg className="w-5 h-5" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
                <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          )}
        </div>

        {/* New Chat Control */}
        <button
          type="button"
          onClick={() => {
            onNewQuestion();
            onMobileClose?.();
          }}
          className="mt-[20px] w-full h-[51px] py-2.5 px-3 rounded-2xl bg-[var(--surface)] hover:bg-[var(--surface-hover)] border border-[var(--border-subtle)] text-[var(--text-main)] text-[16px] font-semibold flex items-center justify-center gap-2.5 btn-transition cursor-pointer shadow-sm font-sans"
          aria-label="New chat"
        >
          <svg className="w-4 h-4 text-[var(--text-main)]" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          New chat
        </button>
      </div>

      {(!historyItems || historyItems.length === 0) && <div className="mt-4 h-4 shrink-0 bg-[var(--surface-alt)] border-b border-[var(--border-subtle)]" aria-hidden="true" />}

      {/* Navigation & History List */}
      <nav className="sidebar-scroll-area flex-1 min-h-0 overflow-y-auto px-3 py-3 space-y-1" aria-label="Primary navigation">
        {historyItems && historyItems.length > 3 && (
          <div className="px-1 pb-2">
            <input
              type="search"
              value={historySearch}
              onChange={(e) => setHistorySearch(e.target.value)}
              placeholder="Search chats…"
              aria-label="Search chat history"
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--surface)] px-3 py-1.5 text-xs text-[var(--text-main)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-amber)]"
            />
          </div>
        )}

        {/* Recent Chat History Items */}
        <div className="space-y-1">
          <div className="flex items-center justify-between px-2 text-[11px] font-medium uppercase tracking-wide text-[var(--text-muted)] mb-1 font-sans">
            <span>History</span>
            {historyItems.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  onSelectNav?.('history');
                  onMobileClose?.();
                }}
                className="text-[11px] normal-case tracking-normal text-[var(--text-secondary)] hover:text-[var(--text-main)] cursor-pointer"
              >
                View all ({historyItems.length})
              </button>
            )}
          </div>

          {filteredHistory.length === 0 ? (
            <p className="px-2 py-2 text-xs text-[var(--text-muted)] whitespace-normal">
              {historyItems.length === 0 ? 'No saved chats yet.' : 'No matching chats.'}
            </p>
          ) : (
            filteredHistory.slice(0, 25).map((chat, idx) => {
              const chatId = chat.conversationId || chat.id;
              const isActive = activeConversationId && chatId === activeConversationId;
              const label = typeof (chat.title || chat.question) === 'string'
                ? (chat.title || chat.question)
                : (chat.title?.main || 'Untitled chat');
              return (
                <div
                  key={chatId || idx}
                  className={`group flex items-center gap-1 rounded-xl pr-1 transition-colors ${
                    isActive
                      ? 'bg-[var(--surface)] text-[var(--text-main)] shadow-xs border-l-2 border-[var(--accent-amber)]'
                      : 'text-[var(--text-body)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)]'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => {
                      onSelectHistoryItem?.(chat);
                      onMobileClose?.();
                    }}
                    className="flex-1 min-w-0 text-left px-2.5 py-2 text-[13px] truncate cursor-pointer font-normal"
                    title={label}
                  >
                    {label}
                  </button>
                  {onDeleteHistoryItem && chatId && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteHistoryItem(chatId);
                      }}
                      aria-label={`Delete ${label}`}
                      title="Delete chat"
                      className="opacity-0 group-hover:opacity-100 focus:opacity-100 p-1 rounded-md text-[var(--text-muted)] hover:text-red-500 hover:bg-red-500/10 transition-opacity cursor-pointer shrink-0"
                    >
                      <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                        <polyline points="3 6 5 6 21 6" />
                        <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                      </svg>
                    </button>
                  )}
                </div>
              );
            })
          )}
        </div>

        <div className="pt-3 mt-2 border-t border-[var(--border-subtle)] space-y-0.5">
          <div className="px-2 text-[11px] font-medium uppercase tracking-wide text-[var(--text-muted)] mb-1 font-sans">
            Workspace
          </div>
          {navItems.filter((item) => ['research', 'history', 'training'].includes(item.id)).map((item) => {
            const isActive = activeNav === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  onSelectNav(item.id);
                  onMobileClose?.();
                }}
                aria-current={isActive ? 'page' : undefined}
                className={`w-full flex items-center gap-2.5 px-2.5 py-1.5 rounded-lg text-xs text-left nav-item-transition cursor-pointer ${
                  isActive
                    ? 'bg-[var(--surface)] text-[var(--text-main)] font-semibold shadow-xs'
                    : 'text-[var(--text-body)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)] font-normal'
                }`}
              >
                <span className={isActive ? 'text-[var(--accent-amber)]' : 'text-[var(--text-muted)]'}>
                  {item.icon}
                </span>
                <span className="truncate min-w-0">{item.label}</span>
              </button>
            );
          })}
          {onOpenSettings && (
            <button
              type="button"
              onClick={() => {
                onOpenSettings();
                onMobileClose?.();
              }}
              className="w-full flex items-center gap-2.5 px-2.5 py-1.5 rounded-lg text-xs text-left text-[var(--text-body)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)] font-normal font-sans cursor-pointer"
            >
              <span className="text-[var(--text-muted)]">
                <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.38a2 2 0 0 0-.73-2.73l-.15-.09a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
                  <circle cx="12" cy="12" r="3" />
                </svg>
              </span>
              <span className="truncate min-w-0">Settings</span>
            </button>
          )}
        </div>
      </nav>

      <div className="h-px w-full shrink-0 bg-[var(--border-subtle)]" aria-hidden="true" />

      {/* Account Section (Sign in / Sign up / Logged-in Profile + Rename) */}
      <div className="px-3 pt-2.5 pb-1 shrink-0">
        {currentUser ? (
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface)] p-2.5 space-y-2">
            {isRenaming ? (
              <form onSubmit={submitRename} className="space-y-1.5">
                <input
                  type="text"
                  value={nameDraft}
                  onChange={(e) => setNameDraft(e.target.value)}
                  maxLength={80}
                  aria-label="New display name"
                  placeholder="Enter your name"
                  autoFocus
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-main)] px-2.5 py-1.5 text-xs text-[var(--text-main)] focus:outline-none focus:border-[var(--accent-amber)]"
                />
                {renameError && <p className="text-[11px] text-red-500 whitespace-normal">{renameError}</p>}
                <div className="flex items-center gap-1.5">
                  <button
                    type="submit"
                    disabled={renameBusy}
                    className="flex-1 rounded-lg bg-[var(--text-main)] text-[var(--bg-main)] py-1 text-[11px] font-medium cursor-pointer disabled:opacity-60"
                  >
                    {renameBusy ? 'Saving…' : 'Save'}
                  </button>
                  <button
                    type="button"
                    onClick={() => setIsRenaming(false)}
                    className="rounded-lg border border-[var(--border-subtle)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-main)] cursor-pointer"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            ) : (
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="h-7 w-7 rounded-full bg-[var(--accent-amber)]/20 text-[var(--accent-amber)] text-xs font-semibold flex items-center justify-center shrink-0">
                    {(currentUser.displayName || currentUser.email || 'U').slice(0, 1).toUpperCase()}
                  </span>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-[var(--text-main)] truncate">
                      {currentUser.displayName || 'Atlas User'}
                    </div>
                    <div className="text-[11px] text-[var(--text-muted)] truncate">
                      {currentUser.email}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={startRename}
                    aria-label="Rename display name"
                    title="Rename your name"
                    className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)] cursor-pointer"
                  >
                    <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                      <path d="M12 20h9" />
                      <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
                    </svg>
                  </button>
                  <button
                    type="button"
                    onClick={() => onSignOut?.()}
                    aria-label="Sign out"
                    title="Sign out"
                    className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-red-500 hover:bg-red-500/10 cursor-pointer"
                  >
                    <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                      <polyline points="16 17 21 12 16 7" />
                      <line x1="21" y1="12" x2="9" y2="12" />
                    </svg>
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : (
          onOpenAuth && (
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => {
                  onOpenAuth('signin');
                  onMobileClose?.();
                }}
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface)] hover:bg-[var(--surface-hover)] py-2 text-xs font-medium text-[var(--text-main)] transition-colors cursor-pointer"
              >
                Sign in
              </button>
              <button
                type="button"
                onClick={() => {
                  onOpenAuth('signup');
                  onMobileClose?.();
                }}
                className="rounded-xl bg-[var(--text-main)] text-[var(--bg-main)] hover:opacity-90 py-2 text-xs font-semibold transition-opacity cursor-pointer"
              >
                Sign up
              </button>
            </div>
          )
        )}
      </div>

      {/* Theme switch button */}
      {onThemeChange && (
        <div className="px-3 py-2.5 shrink-0">
          <button
            type="button"
            onClick={onThemeChange}
            className="w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs text-[var(--text-secondary)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)] transition-colors cursor-pointer"
            aria-label={`Theme: ${theme}. Switch theme`}
            title="Switch theme"
          >
            <span className="flex items-center gap-2">
              <span className="theme-toggle-icon" aria-hidden="true">
                {theme === 'dark' ? <svg className="h-4 w-4" viewBox="0 0 24 24" fill="currentColor"><path d="M20.7 15.3A8.5 8.5 0 0 1 8.7 3.3 8.5 8.5 0 1 0 20.7 15.3Z"/></svg> : theme === 'light' ? <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2m-3.5-7.5-1.4 1.4M6.9 17.1l-1.4 1.4m0-14 1.4 1.4m10.2 10.2 1.4 1.4"/></svg> : <svg className="h-4 w-4" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3a9 9 0 1 0 0 18V3Z"/><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="1.4"/></svg>}
              </span>
              <span>{theme === 'dark' ? 'Dark theme' : theme === 'light' ? 'Light theme' : 'System theme'}</span>
            </span>
          </button>
        </div>
      )}
    </div>
  );

  return (
    <>
      {/* Desktop Fixed Left Rail (~262px) */}
      <aside aria-hidden={!isOpen} inert={!isOpen ? '' : undefined} style={{ '--sidebar-w': '328px', width: isOpen ? 'var(--sidebar-w)' : '0px', minWidth: 0, flex: isOpen ? '0 0 var(--sidebar-w)' : '0 0 0px', boxSizing: 'border-box', background: 'var(--bg-left-nav)', height: '100dvh', overflow: 'hidden', visibility: isOpen ? 'visible' : 'hidden', borderColor: isOpen ? 'var(--border-subtle)' : 'transparent', transition: 'width 220ms ease-out, flex-basis 220ms ease-out, border-color 220ms ease-out' }} className="hidden md:flex shrink-0 border-r z-20 sidebar-desktop-rail">
        {content}
      </aside>

      {/* Mobile Drawer Slide-in (<1024px) */}
      <div className={`md:hidden fixed inset-0 z-50 flex transition-opacity duration-200 ${isMobileOpen ? 'opacity-100 pointer-events-auto' : 'opacity-0 pointer-events-none invisible'}`} role="dialog" aria-modal="true" aria-label="Navigation drawer" aria-hidden={!isMobileOpen} inert={!isMobileOpen ? '' : undefined}>
          <div className="fixed inset-0 bg-black/35 transition-opacity duration-200" onClick={onMobileClose} aria-hidden="true" />
          <aside className={`relative w-[min(86vw,320px)] max-w-[320px] h-full bg-[var(--bg-left-nav)] border-r border-[var(--border-subtle)] shadow-2xl z-10 transform transition-transform duration-[220ms] ease-out ${isMobileOpen ? 'translate-x-0' : '-translate-x-full'}`}>
            {content}
          </aside>
      </div>
    </>
  );
}

