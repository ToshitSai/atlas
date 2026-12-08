import React, { useEffect, useRef, useState } from 'react';

export default function AuthModal({
  isOpen = false,
  initialMode = 'signin',
  promptReason = '',
  asPage = false,
  onClose,
  onSignIn,
  onSignUp,
  onModeChange,
}) {
  const [mode, setMode] = useState(initialMode);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const previousFocusRef = useRef(null);
  const emailInputRef = useRef(null);

  useEffect(() => {
    if (!isOpen && !asPage) return;
    previousFocusRef.current = document.activeElement;
    setMode(initialMode || 'signin');
    setError('');
    setTimeout(() => { emailInputRef.current?.focus(); }, 0);
  }, [isOpen, asPage, initialMode]);

  useEffect(() => {
    if (!isOpen || asPage) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') {
        onClose?.();
        previousFocusRef.current?.focus?.();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [isOpen, asPage, onClose]);

  if (!isOpen && !asPage) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      setError('Please enter a valid email address.');
      return;
    }
    if (!password || password.length < 6) {
      setError('Password must be at least 6 characters.');
      return;
    }
    if (mode === 'signup' && !name.trim()) {
      setError('Please enter your name.');
      return;
    }
    setSubmitting(true);
    try {
      if (mode === 'signup') {
        await onSignUp?.({ email: trimmedEmail, password, name: name.trim() });
      } else {
        await onSignIn?.({ email: trimmedEmail, password });
      }
      setPassword('');
      onClose?.();
    } catch (err) {
      setError(err?.message || 'Authentication failed. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const switchMode = (nextMode) => {
    setMode(nextMode);
    setError('');
    onModeChange?.(nextMode);
  };

  const card = (
    <div className="w-full max-w-md rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] p-5 sm:p-6 shadow-2xl text-[var(--text-main)] font-sans">
      <div className="flex items-center justify-between mb-4">
        <div>
          {asPage && (
            <div className="text-[11px] font-medium uppercase tracking-wider text-[var(--text-secondary)] mb-1">
              Atlas Research
            </div>
          )}
          <h1 className="text-lg font-semibold text-[var(--text-main)]">
            {mode === 'signup' ? 'Create your Atlas account' : 'Sign in to Atlas'}
          </h1>
        </div>
        {asPage ? (
          <a
            href="/atlas"
            onClick={(e) => {
              e.preventDefault();
              onClose?.();
            }}
            className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-main)] px-2.5 py-1.5 rounded-lg hover:bg-[var(--surface-hover)] transition-colors"
          >
            Back to Atlas
          </a>
        ) : (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--text-secondary)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)] cursor-pointer"
          >
            <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        )}
      </div>

      {promptReason && (
        <div className="mb-4 rounded-xl border border-[var(--accent-amber)]/40 bg-[var(--accent-amber)]/10 px-3 py-2 text-xs text-[var(--text-main)]">
          {promptReason}
        </div>
      )}

      <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-[var(--surface-alt)] border border-[var(--border-subtle)] mb-5" role="tablist" aria-label="Authentication mode">
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'signin'}
          onClick={() => switchMode('signin')}
          className={`py-2 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
            mode === 'signin'
              ? 'bg-[var(--surface)] text-[var(--text-main)] shadow-xs'
              : 'text-[var(--text-secondary)] hover:text-[var(--text-main)]'
          }`}
        >
          Sign in
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'signup'}
          onClick={() => switchMode('signup')}
          className={`py-2 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
            mode === 'signup'
              ? 'bg-[var(--surface)] text-[var(--text-main)] shadow-xs'
              : 'text-[var(--text-secondary)] hover:text-[var(--text-main)]'
          }`}
        >
          Sign up
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3.5" noValidate aria-busy={submitting}>
        {mode === 'signup' && (
          <div>
            <label htmlFor="atlas-auth-name" className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
              Name
            </label>
            <input
              id="atlas-auth-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Your display name"
              maxLength={80}
              autoComplete="name"
              required
              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-main)] px-3 py-2.5 text-sm text-[var(--text-main)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-amber)]"
            />
          </div>
        )}

        <div>
          <label htmlFor="atlas-auth-email" className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
            Email
          </label>
          <input
            ref={emailInputRef}
            id="atlas-auth-email"
            type="email"
            autoFocus={mode !== 'signup'}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            autoComplete="email"
            required
            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-main)] px-3 py-2.5 text-sm text-[var(--text-main)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-amber)]"
          />
        </div>

        <div>
          <label htmlFor="atlas-auth-password" className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
            Password
          </label>
          <input
            id="atlas-auth-password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="At least 6 characters"
            autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
            required
            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-main)] px-3 py-2.5 text-sm text-[var(--text-main)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-amber)]"
          />
        </div>

        {error && (
          <p className="text-xs text-red-500 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2" role="alert" aria-live="polite">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="w-full py-2.5 rounded-xl bg-[var(--text-main)] text-[var(--bg-main)] text-sm font-semibold hover:opacity-90 transition-opacity cursor-pointer disabled:opacity-60"
        >
          {submitting
            ? (mode === 'signup' ? 'Creating account…' : 'Signing in…')
            : (mode === 'signup' ? 'Create account' : 'Sign in')}
        </button>
      </form>
    </div>
  );

  if (asPage) {
    return (
      <main className="min-h-screen w-full flex items-center justify-center p-4 sm:p-6 bg-[var(--bg-main)] text-[var(--text-main)]">
        {card}
      </main>
    );
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-label={mode === 'signup' ? 'Sign up for Atlas' : 'Sign in to Atlas'}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      {card}
    </div>
  );
}
