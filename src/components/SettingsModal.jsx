import React, { useEffect, useState } from 'react';

const TABS = [
  { id: 'general', label: 'General' },
  { id: 'account', label: 'Account' },
  { id: 'research', label: 'Research & Models' },
  { id: 'privacy', label: 'Data & Privacy' },
];

const PROVIDER_OPTIONS = [
  { value: '', label: 'Auto (Recommended)' },
  { value: 'Atlas Research (Gen-4 Local)', label: 'Atlas Research (Gen-4 Local)' },
  { value: 'Atlas Large', label: 'Atlas Large (Claude Frontier)' },
  { value: 'Atlas Balanced', label: 'Atlas Balanced (OpenAI Frontier)' },
  { value: 'Atlas Fast', label: 'Atlas Fast (Gemini Frontier)' },
];

/**
 * Claude / ChatGPT-style Settings Modal with working backend & UI controls.
 */
export default function SettingsModal({
  isOpen = false,
  onClose,
  settings = {},
  onSaveSettings,
  theme = 'system',
  onSetTheme,
  currentUser = null,
  onRenameUser,
  onSignOut,
  onOpenAuth,
  historyItems = [],
  onExportHistory,
  onClearLocalCache,
}) {
  const [activeTab, setActiveTab] = useState('general');
  const [nameInput, setNameInput] = useState('');
  const [nameSaving, setNameSaving] = useState(false);
  const [nameStatus, setNameStatus] = useState('');

  const [llmProvider, setLlmProvider] = useState('');
  const [maxExperiments, setMaxExperiments] = useState(5);
  const [timeBudgetMins, setTimeBudgetMins] = useState(15);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [settingsStatus, setSettingsStatus] = useState('');

  const [privacyStatus, setPrivacyStatus] = useState('');
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    setNameInput(currentUser?.displayName || '');
    setNameStatus('');
    setLlmProvider(settings?.llmProvider || '');
    setMaxExperiments(Number(settings?.maxExperiments || 5));
    setTimeBudgetMins(Number(settings?.timeBudgetMins || 15));
    setSettingsStatus('');
    setPrivacyStatus('');
  }, [isOpen, currentUser?.displayName, settings?.llmProvider, settings?.maxExperiments, settings?.timeBudgetMins]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose?.();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const handleSaveName = async (e) => {
    e.preventDefault();
    const trimmed = nameInput.trim();
    if (!trimmed) {
      setNameStatus('error:Display name cannot be empty.');
      return;
    }
    setNameSaving(true);
    setNameStatus('');
    try {
      await onRenameUser?.(trimmed);
      setNameStatus('saved:Display name updated.');
    } catch (err) {
      setNameStatus(`error:${err?.message || 'Could not update name.'}`);
    } finally {
      setNameSaving(false);
    }
  };

  const handlePersistSettings = async (patch) => {
    setSettingsSaving(true);
    setSettingsStatus('');
    try {
      await onSaveSettings?.(patch);
      setSettingsStatus('saved:Preferences saved.');
    } catch (err) {
      setSettingsStatus(`error:${err?.message || 'Could not save preferences.'}`);
    } finally {
      setSettingsSaving(false);
    }
  };

  const handleExport = async () => {
    if (!currentUser) {
      setPrivacyStatus('error:Sign in to export your saved conversations.');
      return;
    }
    setExporting(true);
    setPrivacyStatus('');
    try {
      await onExportHistory?.();
      setPrivacyStatus('saved:Export downloaded.');
    } catch (err) {
      setPrivacyStatus(`error:${err?.message || 'Could not export history.'}`);
    } finally {
      setExporting(false);
    }
  };

  const handleClearCache = async () => {
    setPrivacyStatus('');
    try {
      await onClearLocalCache?.();
      setPrivacyStatus('saved:Local browser cache cleared.');
    } catch {
      setPrivacyStatus('error:Could not clear local cache.');
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/50 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-label="Settings"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div className="w-full max-w-2xl rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface)] text-[var(--text-main)] shadow-2xl overflow-hidden font-sans flex flex-col max-h-[88vh]">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--border-subtle)]">
          <h2 className="text-base font-semibold text-[var(--text-main)]">Settings</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="h-8 w-8 rounded-lg flex items-center justify-center text-[var(--text-secondary)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)] cursor-pointer"
          >
            <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Body: Left tab rail + Right content */}
        <div className="flex flex-col sm:flex-row flex-1 min-h-0 overflow-hidden">
          <nav
            aria-label="Settings sections"
            className="sm:w-48 shrink-0 border-b sm:border-b-0 sm:border-r border-[var(--border-subtle)] bg-[var(--surface-alt)] p-2.5 flex sm:flex-col gap-1 overflow-x-auto"
          >
            {TABS.map((tab) => {
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`px-3 py-2 rounded-xl text-xs font-medium text-left whitespace-nowrap transition-colors cursor-pointer ${
                    active
                      ? 'bg-[var(--text-main)] text-[var(--bg-main)] font-semibold'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-main)] hover:bg-[var(--surface-hover)]'
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </nav>

          <div className="flex-1 p-5 overflow-y-auto space-y-5 text-xs">
            {activeTab === 'general' && (
              <div className="space-y-5">
                <div>
                  <h3 className="text-sm font-semibold text-[var(--text-main)] mb-1">Appearance</h3>
                  <p className="text-[var(--text-secondary)] mb-3">
                    Choose how Atlas looks on this device.
                  </p>
                  <div className="grid grid-cols-3 gap-2 p-1 rounded-xl bg-[var(--surface-alt)] border border-[var(--border-subtle)]">
                    {['system', 'light', 'dark'].map((mode) => {
                      const active = theme === mode;
                      return (
                        <button
                          key={mode}
                          type="button"
                          onClick={() => onSetTheme?.(mode)}
                          className={`py-2 rounded-lg text-xs font-medium capitalize transition-colors cursor-pointer ${
                            active
                              ? 'bg-[var(--surface)] text-[var(--text-main)] shadow-xs font-semibold'
                              : 'text-[var(--text-secondary)] hover:text-[var(--text-main)]'
                          }`}
                        >
                          {mode}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="pt-4 border-t border-[var(--border-subtle)]">
                  <h3 className="text-sm font-semibold text-[var(--text-main)] mb-1">Default AI Engine</h3>
                  <p className="text-[var(--text-secondary)] mb-3">
                    Select your preferred default provider for new chats.
                  </p>
                  <div className="flex items-center gap-2">
                    <select
                      aria-label="Default AI Engine"
                      value={llmProvider}
                      onChange={(e) => {
                        const next = e.target.value;
                        setLlmProvider(next);
                        handlePersistSettings({ llmProvider: next });
                      }}
                      className="flex-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-main)] px-3 py-2 text-xs text-[var(--text-main)] focus:outline-none focus:border-[var(--accent-amber)]"
                    >
                      {PROVIDER_OPTIONS.map((opt) => (
                        <option key={opt.value || 'auto'} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {settingsStatus && (
                    <p className={`mt-2 text-[11px] ${settingsStatus.startsWith('error:') ? 'text-red-500' : 'text-emerald-500'}`}>
                      {settingsStatus.replace(/^(error:|saved:)/, '')}
                    </p>
                  )}
                </div>
              </div>
            )}

            {activeTab === 'account' && (
              <div className="space-y-5">
                {currentUser ? (
                  <>
                    <form onSubmit={handleSaveName} className="space-y-3">
                      <div>
                        <h3 className="text-sm font-semibold text-[var(--text-main)] mb-1">Profile Name</h3>
                        <p className="text-[var(--text-secondary)]">
                          This is the name displayed in your Atlas sidebar and greeting.
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <input
                          type="text"
                          value={nameInput}
                          onChange={(e) => setNameInput(e.target.value)}
                          maxLength={80}
                          aria-label="Profile display name"
                          placeholder="Your display name"
                          className="flex-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-main)] px-3 py-2 text-xs text-[var(--text-main)] focus:outline-none focus:border-[var(--accent-amber)]"
                        />
                        <button
                          type="submit"
                          disabled={nameSaving}
                          className="px-4 py-2 rounded-xl bg-[var(--text-main)] text-[var(--bg-main)] font-semibold text-xs hover:opacity-90 disabled:opacity-60 cursor-pointer"
                        >
                          {nameSaving ? 'Saving…' : 'Save'}
                        </button>
                      </div>
                      {nameStatus && (
                        <p className={`text-[11px] ${nameStatus.startsWith('error:') ? 'text-red-500' : 'text-emerald-500'}`}>
                          {nameStatus.replace(/^(error:|saved:)/, '')}
                        </p>
                      )}
                    </form>

                    <div className="pt-4 border-t border-[var(--border-subtle)] space-y-2">
                      <div className="flex items-center justify-between py-1">
                        <span className="text-[var(--text-secondary)]">Email</span>
                        <span className="font-medium text-[var(--text-main)]">{currentUser.email}</span>
                      </div>
                      <div className="flex items-center justify-between py-1">
                        <span className="text-[var(--text-secondary)]">Sign-in method</span>
                        <span className="font-medium capitalize text-[var(--text-main)]">
                          {currentUser.authProvider === 'google' ? 'Google' : 'Email & Password'}
                        </span>
                      </div>
                    </div>

                    {onSignOut && (
                      <div className="pt-4 border-t border-[var(--border-subtle)] flex items-center justify-between">
                        <div>
                          <div className="font-medium text-[var(--text-main)]">Sign out</div>
                          <div className="text-[var(--text-secondary)]">End your session on this browser.</div>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            onClose?.();
                            onSignOut();
                          }}
                          className="px-3.5 py-2 rounded-xl bg-red-500/10 text-red-500 hover:bg-red-500/20 border border-red-500/30 font-semibold text-xs cursor-pointer"
                        >
                          Sign out
                        </button>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-alt)] p-4 space-y-3">
                    <h3 className="text-sm font-semibold text-[var(--text-main)]">Sign in to manage your account</h3>
                    <p className="text-[var(--text-secondary)]">
                      Sign in or create an account to save chat history, customize your name, and sync preferences.
                    </p>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          onClose?.();
                          onOpenAuth?.('signin');
                        }}
                        className="px-4 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface)] text-[var(--text-main)] font-medium cursor-pointer"
                      >
                        Sign in
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          onClose?.();
                          onOpenAuth?.('signup');
                        }}
                        className="px-4 py-2 rounded-xl bg-[var(--text-main)] text-[var(--bg-main)] font-semibold cursor-pointer"
                      >
                        Sign up
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {activeTab === 'research' && (
              <div className="space-y-4">
                <div>
                  <h3 className="text-sm font-semibold text-[var(--text-main)] mb-1">Research Run Limits</h3>
                  <p className="text-[var(--text-secondary)] mb-3">
                    Configure default budget and experiment count for Deep Research runs.
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block space-y-1">
                      <span className="text-[var(--text-secondary)] font-medium">Max experiments</span>
                      <input
                        type="number"
                        min={1}
                        max={20}
                        value={maxExperiments}
                        onChange={(e) => setMaxExperiments(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
                        className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-main)] px-3 py-2 text-xs text-[var(--text-main)]"
                      />
                    </label>
                    <label className="block space-y-1">
                      <span className="text-[var(--text-secondary)] font-medium">Time budget (mins)</span>
                      <input
                        type="number"
                        min={1}
                        max={120}
                        value={timeBudgetMins}
                        onChange={(e) => setTimeBudgetMins(Math.max(1, Math.min(120, Number(e.target.value) || 1)))}
                        className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-main)] px-3 py-2 text-xs text-[var(--text-main)]"
                      />
                    </label>
                  </div>
                  <div className="mt-3 flex items-center gap-3">
                    <button
                      type="button"
                      disabled={settingsSaving}
                      onClick={() => handlePersistSettings({ maxExperiments, timeBudgetMins })}
                      className="px-4 py-2 rounded-xl bg-[var(--text-main)] text-[var(--bg-main)] font-semibold text-xs hover:opacity-90 disabled:opacity-60 cursor-pointer"
                    >
                      {settingsSaving ? 'Saving…' : 'Save research limits'}
                    </button>
                    {settingsStatus && (
                      <span className={`text-[11px] ${settingsStatus.startsWith('error:') ? 'text-red-500' : 'text-emerald-500'}`}>
                        {settingsStatus.replace(/^(error:|saved:)/, '')}
                      </span>
                    )}
                  </div>
                </div>

                <div className="pt-4 border-t border-[var(--border-subtle)] space-y-2.5">
                  <h3 className="text-sm font-semibold text-[var(--text-main)]">Runtime Telemetry</h3>
                  <div className="flex items-center justify-between p-2.5 rounded-xl bg-[var(--surface-alt)] border border-[var(--border-subtle)]">
                    <span className="text-[var(--text-secondary)]">Active Engine</span>
                    <span className="font-mono text-[var(--text-main)]">{settings.llmEffectiveProvider || 'Local / Auto'}</span>
                  </div>
                  <div className="flex items-center justify-between p-2.5 rounded-xl bg-[var(--surface-alt)] border border-[var(--border-subtle)]">
                    <span className="text-[var(--text-secondary)]">Sandbox Mode</span>
                    <span className="text-[var(--text-main)]">{settings.sandboxMode || 'Process Sandbox'}</span>
                  </div>
                  <div className="flex items-center justify-between p-2.5 rounded-xl bg-[var(--surface-alt)] border border-[var(--border-subtle)]">
                    <span className="text-[var(--text-secondary)]">ML Training Worker</span>
                    <span className={settings.mlRuntimeAvailable ? 'text-emerald-500 font-medium' : 'text-[var(--text-secondary)]'}>
                      {settings.mlRuntimeAvailable ? 'Available' : 'Worker required for full runs'}
                    </span>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'privacy' && (
              <div className="space-y-4">
                <div>
                  <h3 className="text-sm font-semibold text-[var(--text-main)] mb-1">Data & Privacy</h3>
                  <p className="text-[var(--text-secondary)]">
                    Your chat history is strictly isolated to your authenticated account and never shared across sessions.
                  </p>
                </div>

                <div className="flex items-center justify-between p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-alt)]">
                  <div>
                    <div className="font-medium text-[var(--text-main)]">Export chat history</div>
                    <div className="text-[var(--text-secondary)]">
                      Download {currentUser ? `${historyItems.length} saved conversation(s)` : 'your chats'} as JSON.
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={exporting}
                    onClick={handleExport}
                    className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface)] hover:bg-[var(--surface-hover)] text-[var(--text-main)] font-medium cursor-pointer disabled:opacity-60"
                  >
                    {exporting ? 'Exporting…' : 'Export'}
                  </button>
                </div>

                <div className="flex items-center justify-between p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-alt)]">
                  <div>
                    <div className="font-medium text-[var(--text-main)]">Clear local browser cache</div>
                    <div className="text-[var(--text-secondary)]">
                      Remove cached local drafts stored in this browser.
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={handleClearCache}
                    className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface)] hover:bg-[var(--surface-hover)] text-[var(--text-main)] font-medium cursor-pointer"
                  >
                    Clear cache
                  </button>
                </div>

                {privacyStatus && (
                  <p className={`text-[11px] ${privacyStatus.startsWith('error:') ? 'text-red-500' : 'text-emerald-500'}`}>
                    {privacyStatus.replace(/^(error:|saved:)/, '')}
                  </p>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
