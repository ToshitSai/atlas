import React, { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import Sidebar from './components/Sidebar';
import QuestionComposer from './components/QuestionComposer';
import NormalAnswerView from './components/NormalAnswerView';
import ResearchWorkspaceView from './components/ResearchWorkspaceView';
import ExperimentsView from './components/ExperimentsView';
import SourcesView from './components/SourcesView';
import HypothesesView from './components/HypothesesView';
import ReportsView from './components/ReportsView';
import HistoryView from './components/HistoryView';
import TrainingDashboardView from './components/TrainingDashboardView';
import SettingsModal from './components/SettingsModal';
import AuthModal from './components/AuthModal';
import AtlasLogin from './components/AtlasLogin';
import AtlasHomeScreen from './components/AtlasHomeScreen';
import AtlasLanding from './components/AtlasLanding';
import { getDynamicGreeting, ROTATING_PLACEHOLDERS } from './utils/greeting';
import { getDefaultModelId, resolveInitialSelectedModel, resolveBackendModelIdentifier } from './utils/modelOptions';

import {
  fetchHealth,
  fetchSettings,
  updateSettings,
  fetchConversations,
  fetchConversationMessages,
  deleteConversation,
  renameConversation,
  fetchCurrentUser,
  signUpAccount,
  signInAccount,
  signOutAccount,
  updateDisplayName,
  fetchGoogleAuthConfig,
  getGoogleAuthStartUrl,
  saveLocalConversation,
  clearLocalHistory,
  sendDeepResearchStream,
  sendChatStream,
  checkAnswerConfidence,
} from './api';

function createConversationId() {
  return 'conv-' + (globalThis.crypto?.randomUUID?.() || Math.random().toString(36).slice(2));
}

function mergeConversationHistory(items) {
  const byId = new Map();
  (Array.isArray(items) ? items : []).forEach((item) => {
    const id = item?.conversationId || item?.id;
    if (!id || byId.has(id)) return;
    const rawTitle = typeof item.title === 'string'
      ? item.title
      : (typeof item.question === 'string'
          ? item.question
          : (typeof item.title === 'object' && item.title?.main ? item.title.main : 'Conversation'));
    const rawQuestion = typeof item.question === 'string'
      ? item.question
      : rawTitle;
    byId.set(id, {
      ...item,
      id,
      conversationId: id,
      title: rawTitle,
      question: rawQuestion,
      timestamp: typeof item.timestamp === 'string' ? item.timestamp : (item.updatedAt || item.createdAt || 'Recent'),
    });
  });
  return [...byId.values()].sort((a, b) => String(b.updatedAt || b.timestamp || '').localeCompare(String(a.updatedAt || a.timestamp || '')));
}

function isCasualGreeting(text) {
  const t = String(text || '').trim().toLowerCase();
  return /^(hi|hello|hey|howdy|greetings|good\s+(morning|afternoon|evening|day)|how are you|who are you|what is atlas|what can you do)[\s!.,?]*$/i.test(t);
}

function isLikelyDeepResearch(text) {
  const value = String(text || '').toLowerCase();
  return (
    !/\b(just answer briefly|brief answer|don't research|do not research)\b/.test(value) &&
    (/\b(deep research|investigate|literature review|research gap|analyze multiple papers|recent papers|design experiments|run experiments|error analysis|reproduce|benchmark|autonomous ml research|determine whether|statistically significant|significantly improve|performance degradation|experimentally|try several)\b/.test(value) ||
      /\b(improve|optimi[sz]e|diagnose|figure out|find out)\b.*\b(model|fraud|recall|minority.class|detection|performance|overfitting|features?)\b/.test(value) ||
      (/\b(dataset|datasets)\b.*\b(evaluate|experiment|test|benchmark)\b/.test(value) || /\bcompare\b.*\b(xgboost|random forest|models?|dataset|approach)\b/.test(value)))
  );
}

// Stage mapping to the 13 Scientific Inquiry stages.
// Keys cover BOTH emitters: the orchestrator path (uppercase stages from
// agents/orchestrator.py) and the deep-research path (lowercase stages from
// backend/step_trace.py Stages). Without the lowercase keys every deep-research
// event collapsed onto step 2, so steps 03/04/09 never lit up even though the
// literature search, source evaluation and synthesis really ran.
const STAGE_NAME_MAP = {
  // Orchestrator (dataset + experiment) path — uppercase
  PLANNING: 2,
  DATASET_SEARCH: 5,
  DATASET_EVALUATION: 5,
  DATASET_SELECTED: 5,
  WAITING_FOR_USER: 6,
  HYPOTHESIS_GEN: 11,
  EXPERIMENT_DESIGN: 7,
  EXPERIMENT_EXEC: 8,
  ERROR_ANALYSIS: 10,
  REPORT_GEN: 13,
  // Deep-research (literature) path — lowercase step_trace.Stages
  research_question: 1,
  planning: 2,
  web_search: 3,
  literature_search: 3,
  source_reading: 4,
  verification: 4,
  cross_checking: 11,
  synthesis: 9,
  dataset_search: 5,
  dataset_inspection: 5,
  dataset_ranking: 5,
  dataset_selection: 5,
  dataset_analysis: 6,
  baseline_training: 6,
  hypothesis_generation: 7,
  experiment_execution: 8,
  error_analysis: 10,
  report_generation: 13,
  report: 13,
};

// Experiment/dataset stages that require an attached dataset target. On the
// literature-only deep-research path they legitimately never execute, so they
// are marked "skipped — not applicable" rather than left as ambiguous unchecked
// circles next to a completion header.
const DATASET_DEPENDENT_STAGES = [5, 6, 7, 8, 10, 11, 12];

function WorkspaceApp({ onSignOut, onNavigateAuth, initialUser = null }) {
  useEffect(() => {
    if (globalThis.__ATLAS_BUILD_VERSION_LOGGED__) return;
    globalThis.__ATLAS_BUILD_VERSION_LOGGED__ = true;
    console.info('[Atlas build]', typeof __ATLAS_BUILD_VERSION__ !== 'undefined' ? __ATLAS_BUILD_VERSION__ : { commit: 'unknown' });
  }, []);
  const [theme, setTheme] = useState(() => {
    try { return localStorage.getItem('atlas-theme') || 'system'; } catch { return 'system'; }
  });

  useEffect(() => {
    const applyTheme = () => {
      const isSystemDark = typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
      const effective = theme === 'system' ? (isSystemDark ? 'dark' : 'light') : theme;
      document.documentElement.dataset.theme = effective;
      document.documentElement.classList.toggle('dark', effective === 'dark');
    };
    applyTheme();
    try { localStorage.setItem('atlas-theme', theme); } catch { /* storage may be unavailable */ }

    if (theme === 'system' && typeof window !== 'undefined' && window.matchMedia) {
      const media = window.matchMedia('(prefers-color-scheme: dark)');
      const listener = () => applyTheme();
      if (media.addEventListener) media.addEventListener('change', listener);
      else media.addListener(listener);
      return () => {
        if (media.removeEventListener) media.removeEventListener('change', listener);
        else media.removeListener(listener);
      };
    }
  }, [theme]);

  // Dynamic Time-Based Greeting & Placeholder States
  const [greeting, setGreeting] = useState(() => getDynamicGreeting());
  const [placeholderIdx, setPlaceholderIdx] = useState(0);

  // Rotate input placeholders when in empty state
  useEffect(() => {
    const timer = setInterval(() => {
      setPlaceholderIdx((prev) => (prev + 1) % ROTATING_PLACEHOLDERS.length);
    }, 8000);
    return () => clearInterval(timer);
  }, []);

  // Navigation & Active View
  const [activeNav, setActiveNav] = useState('research'); // 'research' | 'experiments' | 'sources' | 'hypotheses' | 'reports' | 'history'
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(() => {
    try {
      if (typeof window !== 'undefined' && window.innerWidth < 768) return false;
      return localStorage.getItem('atlas-sidebar-open') !== '0';
    } catch { return true; }
  });
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);

  // System & Connection State
  const [backendConnected, setBackendConnected] = useState(false);
  const [connectionState, setConnectionState] = useState('CONNECTING');
  const [sysSettings, setSysSettings] = useState({});
  const connectionFailureTimer = useRef(null);

  // Active Session & Research State
  const [conversationId, setConversationId] = useState(createConversationId());
  const [activeProject, setActiveProject] = useState(null);
  const [userQuestion, setUserQuestion] = useState('');
  const [routingMode, setRoutingMode] = useState('AUTO');
  const [isDeepResearch, setIsDeepResearch] = useState(false);
  const [sessionState, setSessionState] = useState('IDLE'); // 'IDLE' | 'QUEUED' | 'IN_PROGRESS' | 'COMPLETE' | 'FAILED' | 'CANCELLED'
  const [isPending, setIsPending] = useState(false);
  const [errorFeedback, setErrorFeedback] = useState(null);

  // Answer & Data Payload
  const [normalAnswer, setNormalAnswer] = useState('');
  const [normalSources, setNormalSources] = useState([]);
  const [isBuiltInExplanation, setIsBuiltInExplanation] = useState(false);
  const [responseConfidence, setResponseConfidence] = useState(null);
  const [confidenceChecking, setConfidenceChecking] = useState(false);

  // Deep Research Workspace Data
  const [stageEvents, setStageEvents] = useState([]);
  const [experiments, setExperiments] = useState([]);
  const [currentExperiment, setCurrentExperiment] = useState(null);
  const [validatedSources, setValidatedSources] = useState([]);
  const [latestInsight, setLatestInsight] = useState(null);
  const [nextHypothesis, setNextHypothesis] = useState(null);
  const [nextExperiment, setNextExperiment] = useState(null);
  const [reportMd, setReportMd] = useState(null);
  const [streamedResearchAnswer, setStreamedResearchAnswer] = useState('');

  // Session History List & Account State
  const [historyItems, setHistoryItems] = useState([]);
  const [historyLoadState, setHistoryLoadState] = useState('idle');
  const [currentUser, setCurrentUser] = useState(initialUser || null);
  const [authResolved, setAuthResolved] = useState(Boolean(initialUser));
  const [selectedModel, setSelectedModel] = useState(() => {
    try {
      const saved = localStorage.getItem('atlas-model');
      const resolved = resolveInitialSelectedModel(saved);
      if (saved && saved !== resolved) {
        localStorage.setItem('atlas-model', resolved);
      }
      return resolved;
    } catch {
      return getDefaultModelId();
    }
  });
  const authEpochRef = useRef(0);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState('signin');
  const [authPromptReason, setAuthPromptReason] = useState('');
  const pendingChatRequestRef = useRef(null);
  // Keep every exchange in the visible session thread; the current response
  // payload below is only the active turn's workspace state.
  const [conversationTurns, setConversationTurns] = useState([]);
  const requestControllerRef = useRef(null);
  const sendingRef = useRef(false);

  // Check Backend Connection on Mount & Periodically
  const checkBackend = async () => {
    try {
      const health = await fetchHealth();
      if (!health || health.status !== 'healthy') throw new Error('Health check failed');

      if (connectionFailureTimer.current) {
        clearTimeout(connectionFailureTimer.current);
        connectionFailureTimer.current = null;
      }
      setBackendConnected(true);
      setConnectionState('CONNECTED');

      try {
        const settings = await fetchSettings();
        setSysSettings(settings);
      } catch {
        // Health is authoritative for the connection status.
      }
    } catch (e) {
      if (connectionFailureTimer.current) clearTimeout(connectionFailureTimer.current);
      connectionFailureTimer.current = setTimeout(() => {
        setBackendConnected(false);
        setConnectionState('OFFLINE');
      }, 1500);
    }
  };

  useEffect(() => {
    checkBackend();
    const interval = setInterval(checkBackend, 5000);
    return () => {
      clearInterval(interval);
      if (connectionFailureTimer.current) clearTimeout(connectionFailureTimer.current);
    };
  }, []);

  // Hydrate the real authenticated conversation list only after auth resolves.
  // Discard late responses if the account changes or logs out mid-flight.
  const refreshConversations = async (userOverride = undefined) => {
    const activeUser = userOverride !== undefined ? userOverride : currentUser;
    if (!activeUser) {
      setHistoryItems([]);
      setHistoryLoadState('idle');
      return;
    }
    const requestEpoch = authEpochRef.current;
    setHistoryLoadState('loading');
    try {
      const items = await fetchConversations();
      if (requestEpoch !== authEpochRef.current) return;
      if (!Array.isArray(items)) {
        setHistoryLoadState('unavailable');
        return;
      }
      setHistoryItems(mergeConversationHistory(items).map((item) => ({
        id: item.id || item.conversationId,
        conversationId: item.id || item.conversationId,
        title: item.title || item.question || 'Conversation',
        question: item.title || item.question || 'Conversation',
        timestamp: item.updatedAt || item.createdAt || 'Recent',
        isDeep: Boolean(item.isDeep || item.mode === 'deep_research'),
      })));
      setHistoryLoadState('ready');
    } catch {
      if (requestEpoch === authEpochRef.current) {
        setHistoryLoadState('unavailable');
      }
    }
  };

  useEffect(() => {
    let cancelled = false;
    const requestEpoch = authEpochRef.current;
    if (initialUser) {
      setCurrentUser(initialUser);
      setAuthResolved(true);
      refreshConversations(initialUser);
    }
    fetchCurrentUser().then((res) => {
      if (cancelled || requestEpoch !== authEpochRef.current) return;
      if (res?.unavailable) {
        setAuthResolved(true);
        setErrorFeedback(res.error || 'Account storage is temporarily unavailable. Please retry.');
        return;
      }
      const resolvedUser = res?.user || null;
      if (resolvedUser) {
        setCurrentUser(resolvedUser);
        setAuthResolved(true);
        refreshConversations(resolvedUser);
      } else if (!initialUser) {
        setCurrentUser(null);
        setAuthResolved(true);
        setHistoryItems([]);
        setHistoryLoadState('idle');
        clearLocalHistory();
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSignIn = async ({ email, password }) => {
    const res = await signInAccount({ email, password });
    const loggedInUser = res?.user || null;
    if (currentUser?.id && loggedInUser?.id && currentUser.id !== loggedInUser.id) {
      handleNewQuestion();
    }
    authEpochRef.current += 1;
    setHistoryItems([]);
    await clearLocalHistory();
    setCurrentUser(loggedInUser);
    setAuthResolved(true);
    setAuthPromptReason('');
    await refreshConversations(loggedInUser);
    if (loggedInUser && pendingChatRequestRef.current) {
      const queued = pendingChatRequestRef.current;
      pendingChatRequestRef.current = null;
      try { sessionStorage.removeItem('atlas_pending_prompt'); } catch { /* ignore */ }
      setTimeout(() => handleSendQuestion(queued.queryText, queued.rawOptions, queued.actualOptions, true), 0);
    }
  };

  const handleSignUp = async ({ email, password, name }) => {
    const res = await signUpAccount({ email, password, name });
    const loggedInUser = res?.user || null;
    if (currentUser?.id && loggedInUser?.id && currentUser.id !== loggedInUser.id) {
      handleNewQuestion();
    }
    authEpochRef.current += 1;
    setHistoryItems([]);
    await clearLocalHistory();
    setCurrentUser(loggedInUser);
    setAuthResolved(true);
    setAuthPromptReason('');
    await refreshConversations(loggedInUser);
    if (loggedInUser && pendingChatRequestRef.current) {
      const queued = pendingChatRequestRef.current;
      pendingChatRequestRef.current = null;
      try { sessionStorage.removeItem('atlas_pending_prompt'); } catch { /* ignore */ }
      setTimeout(() => handleSendQuestion(queued.queryText, queued.rawOptions, queued.actualOptions, true), 0);
    }
  };

  const handleSignOutAccount = async () => {
    authEpochRef.current += 1;
    try {
      await signOutAccount();
    } catch { /* ignore */ }
    setCurrentUser(null);
    setAuthResolved(true);
    setHistoryItems([]);
    setHistoryLoadState('idle');
    await clearLocalHistory();
    handleNewQuestion();
    onSignOut?.();
  };

  const handleRenameUser = async (newName) => {
    const res = await updateDisplayName(newName);
    if (res?.user) setCurrentUser(res.user);
  };

  const handleSaveSettings = async (patch) => {
    const res = await updateSettings(patch);
    if (res?.settings) {
      setSysSettings((prev) => ({ ...prev, ...res.settings }));
    }
    if (typeof patch?.llmProvider === 'string') {
      const nextModel = patch.llmProvider || getDefaultModelId();
      setSelectedModel(nextModel);
      try {
        if (patch.llmProvider) localStorage.setItem('atlas-model', patch.llmProvider);
        else localStorage.removeItem('atlas-model');
      } catch {}
    }
  };

  const handleExportHistory = async () => {
    const exported = [];
    for (const item of historyItems) {
      const cid = item.conversationId || item.id;
      const msgs = await fetchConversationMessages(cid);
      exported.push({ ...item, messages: Array.isArray(msgs) ? msgs : [] });
    }
    const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `atlas-history-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const handleDeleteConversation = async (id) => {
    if (!id) return;
    try {
      await deleteConversation(id);
    } catch { /* also remove from UI if local-only */ }
    setHistoryItems((prev) => prev.filter((item) => (item.conversationId || item.id) !== id));
    if (conversationId === id) {
      handleNewQuestion();
    }
  };

  const handleRenameConversation = async (id, title) => {
    const cleanTitle = String(title || '').trim();
    if (!id || !cleanTitle) return;
    setHistoryItems((prev) =>
      prev.map((item) =>
        (item.conversationId || item.id) === id ? { ...item, title: cleanTitle } : item
      )
    );
    try {
      await renameConversation(id, cleanTitle);
    } catch {
      refreshConversations();
    }
  };

  useEffect(() => {
    try { localStorage.setItem('atlas-sidebar-open', sidebarOpen ? '1' : '0'); } catch { /* unavailable */ }
  }, [sidebarOpen]);
  useEffect(() => {
    const toggle = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'b') {
        event.preventDefault();
        setSidebarOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', toggle);
    return () => window.removeEventListener('keydown', toggle);
  }, []);

  // Handle New Question / Reset State
  const handleNewQuestion = () => {
    if (window.location.pathname !== '/') window.history.pushState({}, '', '/');
    setGreeting(getDynamicGreeting());
    setUserQuestion('');
    setNormalAnswer('');
    setNormalSources([]);
    setResponseConfidence(null);
    setIsDeepResearch(false);
    setSessionState('IDLE');
    setErrorFeedback(null);
    setStageEvents([]);
    setExperiments([]);
    setCurrentExperiment(null);
    setValidatedSources([]);
    setLatestInsight(null);
    setNextHypothesis(null);
    setNextExperiment(null);
    setReportMd(null);
    setStreamedResearchAnswer('');
    setActiveProject(null);
    setConversationTurns([]);
    setConversationId(createConversationId());
    setActiveNav('research');
  };

  // Main Question Submission Handler
  const handleSendQuestion = async (queryText, onSuccess, options = {}, bypassAuthCheck = false) => {
    // Gracefully handle calling with (queryText, options)
    let actualSuccess = typeof onSuccess === 'function' ? onSuccess : undefined;
    let actualOptions = options || {};
    if (onSuccess && typeof onSuccess === 'object' && (!options || Object.keys(options).length === 0)) {
      actualOptions = onSuccess;
      actualSuccess = undefined;
    }

    const rawQuery = typeof queryText === 'string'
      ? queryText
      : (queryText && typeof queryText === 'object'
          ? (typeof queryText.question === 'string'
              ? queryText.question
              : (typeof queryText.query === 'string'
                  ? queryText.query
                  : (typeof queryText.text === 'string' ? queryText.text : '')))
          : String(queryText || ''));

    if (!rawQuery.trim() || sendingRef.current) return;
    if (actualOptions?.model) {
      setSelectedModel(actualOptions.model);
      try { localStorage.setItem('atlas-model', actualOptions.model); } catch {}
    }
    if (!bypassAuthCheck && !currentUser) {
      pendingChatRequestRef.current = { queryText, rawOptions: onSuccess, actualOptions };
      try {
        sessionStorage.setItem('atlas_draft_prompt', JSON.stringify({
          text: rawQuery.trim(),
          mode: actualOptions?.mode || 'auto',
          model: actualOptions?.model || selectedModel,
        }));
      } catch { /* ignore */ }
      if (onNavigateAuth) {
        onNavigateAuth('signin');
        return;
      }
      setAuthPromptReason('Please sign in or create an account to chat with Atlas.');
      setAuthModalMode('signin');
      setAuthModalOpen(true);
      return;
    }
    sendingRef.current = true;
    const cleanQuery = rawQuery.trim();

    setUserQuestion(cleanQuery);
    setIsPending(true);
    requestControllerRef.current?.abort();
    const requestController = new AbortController();
    requestControllerRef.current = requestController;
    setErrorFeedback(null);
    setActiveNav('research');
    const isCasual = isCasualGreeting(cleanQuery);
    const requestedMode = actualOptions.mode || (actualOptions.deepResearch === true ? 'thinking' : 'auto');
    const deepCheck = requestedMode === 'thinking'
      ? true
      : requestedMode === 'fast'
        ? false
        : (!isCasual && isLikelyDeepResearch(cleanQuery));
    const turnId = `${conversationId}:${Date.now()}`;
    const turnTimestamp = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const requestId = createConversationId();
    const messageId = turnId;
    const attachments = Array.isArray(actualOptions.attachments) ? actualOptions.attachments : [];
    let selectedModelName = actualOptions.model || selectedModel;
    if (!selectedModelName) {
      try {
        selectedModelName = resolveInitialSelectedModel(localStorage.getItem('atlas-model'));
      } catch {
        selectedModelName = getDefaultModelId();
      }
    }
    const backendModelId = resolveBackendModelIdentifier(selectedModelName);
    const sourceTurns = Array.isArray(actualOptions.historyOverride) ? actualOptions.historyOverride : conversationTurns;
    const priorHistory = sourceTurns.flatMap((turn) => [
      {
        role: 'user',
        content: turn.question,
        ...(Array.isArray(turn.attachments) && turn.attachments.length > 0
          ? {
              attachments: turn.attachments.map((a) => ({
                document_id: a.document_id || a.id,
                id: a.document_id || a.id,
                filename: a.filename || a.name || 'document',
              })),
            }
          : {}),
      },
      ...(turn.answer ? [{ role: 'assistant', content: turn.answer }] : []),
    ]).slice(-20);

    // A submitted turn owns the response area immediately. Clearing every
    // previous response payload prevents one question's answer from being
    // displayed under another question while the next request is running.
    setNormalAnswer('');
    setNormalSources([]);
    setIsBuiltInExplanation(false);
    setResponseConfidence(null);
    setReportMd(null);
    setStreamedResearchAnswer('');
    setLatestInsight(null);
    setStageEvents([]);

    // Do not discard a real user request while the startup health probe is
    // still running. The chat request is the authoritative connectivity check;
    // failures are surfaced by the request error handler below, and `actualSuccess`
    // is invoked only after the response succeeds so drafts & attachments survive errors.

    setConversationTurns((prev) => [...prev, {
      id: turnId, question: cleanQuery, answer: '', sources: [], confidence: null,
      mode: deepCheck ? 'deep' : 'normal', isLoading: true, attachments,
      activities: [],
      activityTier: deepCheck ? 'full' : 'none',
      timestamp: turnTimestamp,
      createdAt: new Date().toISOString(),
      model: selectedModelName,
    }]);

    // Determine initial routing intention
    setIsDeepResearch(deepCheck);
    setRoutingMode(deepCheck ? 'AUTO: Deep Research' : 'AUTO: Normal Answer');
    setSessionState(deepCheck ? 'QUEUED' : 'IN_PROGRESS');

    // Create history item entry
    const newHistoryEntry = {
      id: conversationId,
      conversationId,
      question: cleanQuery,
      title: cleanQuery.slice(0, 80),
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      isDeep: deepCheck,
    };
    setHistoryItems((prev) => mergeConversationHistory([newHistoryEntry, ...prev]));
    saveLocalConversation({ ...newHistoryEntry, messages: [{ role: 'user', content: cleanQuery, created_at: new Date().toISOString() }] }).catch(() => {});

    // The timeline starts in a queued state.  A synthetic "running" stage
    // here used to remain stuck while later backend stages completed.  Only
    // backend activity is allowed to mark a stage in progress now.
    // The research panel is driven exclusively by backend lifecycle events;
    // do not fabricate pending stages before the server has emitted one.
    setStageEvents([]);

    let streamedAnyText = false;
    try {
      if (deepCheck) {
        // Deep Research Path - Stream activities
        setSessionState('IN_PROGRESS');
        
        const onActivity = (activity) => {
          const idx = STAGE_NAME_MAP[activity.stage] || 2;
          setConversationTurns((prev) => prev.map((turn) => {
            if (turn.id !== turnId) return turn;
            const currentActs = Array.isArray(turn.activities) ? [...turn.activities] : [];
            const eventKey = activity.id || `${activity.stage || 'res'}-${currentActs.length}`;
            const existingIdx = activity.id
              ? currentActs.findIndex((a) => a.id === eventKey)
              : currentActs.findIndex((a) => a.stage === activity.stage);
            const actItem = {
              id: eventKey,
              stage: activity.stage,
              label: activity.label || activity.detail || 'Researching…',
              detail: activity.detail || activity.label || '',
              status: activity.status === 'completed' ? 'completed' : activity.status === 'failed' ? 'failed' : 'running',
              timestamp: activity.timestamp || Date.now(),
            };
            if (existingIdx >= 0) currentActs[existingIdx] = { ...currentActs[existingIdx], ...actItem };
            else currentActs.push(actItem);
            return { ...turn, activities: currentActs };
          }));
          setStageEvents((prev) => {
            const updated = [...prev];
            const eventKey = activity.id || `${activity.stage || idx}`;
            const existing = updated.findIndex((e) => e.eventKey === eventKey);
            const evtObj = {
              eventKey,
              stage: activity.stage,
              label: activity.label,
              metadata: activity.metadata,
              stageIndex: idx,
              status: activity.status === 'completed' ? 'completed' : activity.status === 'failed' ? 'failed' : 'running',
              detail: activity.detail || activity.label,
              timestamp: activity.timestamp || new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
            };
            if (existing >= 0) updated[existing] = evtObj;
            else updated.push(evtObj);
            // The backend trace is ordered, but browser/event delivery can
            // batch frames. A later stage is not allowed to coexist with an
            // earlier pending/running stage: close those earlier stages at
            // the moment the backend proves that the pipeline advanced.
            for (let prior = 1; prior < idx; prior += 1) {
              const priorIndex = updated.findIndex((e) => e.stageIndex === prior);
              if (priorIndex >= 0 && ['running', 'pending'].includes(updated[priorIndex].status)) {
                updated[priorIndex] = {
                  ...updated[priorIndex],
                  status: 'completed',
                  detail: updated[priorIndex].detail || 'Completed before the next research stage began',
                };
              }
            }
            return updated;
          });
        };

        const onResearchToken = (delta, meta) => {
          const replace = Boolean(meta?.replace);
          if (delta && String(delta).trim()) streamedAnyText = true;
          setStreamedResearchAnswer((prev) => (replace ? delta : prev + delta));
          setConversationTurns((prev) => prev.map((turn) => turn.id === turnId
            ? { ...turn, answer: replace ? delta : `${turn.answer || ''}${delta}` }
            : turn));
        };

        const res = await sendDeepResearchStream(
          cleanQuery,
          activeProject?.id,
          conversationId,
          null,
          null,
          { requestId, messageId, mode: requestedMode, deepResearch: true, ...(backendModelId ? { model: backendModelId } : {}) },
          priorHistory,
          onActivity,
          onResearchToken,
          requestController.signal,
          attachments
        );

        if (res?.incomplete) {
          setSessionState('FAILED');
          setErrorFeedback('Response stream was interrupted before completion. Please retry.');
          setConversationTurns((prev) => prev.map((turn) => turn.id === turnId
            ? {
                ...turn,
                answer: res.report || res.response || turn.answer || '',
                isLoading: false,
                error: 'Response stream was interrupted before completion.',
              }
            : turn));
        } else if (res) {
          setSessionState('COMPLETE');
          const reportText = res.report || res.response || '';
          if (reportText) {
            streamedAnyText = true;
            setReportMd(reportText);
            setStreamedResearchAnswer(reportText);
            setLatestInsight(reportText.slice(0, 300) + '…');
          }
          setConversationTurns((prev) => prev.map((turn) => turn.id === turnId
            ? { ...turn, answer: reportText, sources: res.sources || [], confidence: res.confidence || null, fallbackNotice: res.fallbackNotice || null, isLoading: false, completedAt: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }
            : turn));
          if (res.sources && Array.isArray(res.sources)) {
            setValidatedSources(res.sources);
          }
          setResponseConfidence(res.confidence || null);
          setConfidenceChecking(true);
          checkAnswerConfidence(reportText, res.sources || [], cleanQuery).then((checked) => {
            const confidence = checked?.confidence;
            if (!confidence) return;
            setResponseConfidence(confidence);
            setConversationTurns((prev) => prev.map((turn) => turn.id === turnId ? { ...turn, confidence } : turn));
            saveLocalConversation({ ...newHistoryEntry, updatedAt: new Date().toISOString(), messages: [{ role: 'user', content: cleanQuery }, { role: 'assistant', content: reportText, sources: res.sources || [], confidence }] }).catch(() => {});
          }).catch((error) => console.warn('[confidence check failed]', error.message)).finally(() => setConfidenceChecking(false));
          saveLocalConversation({ ...newHistoryEntry, updatedAt: new Date().toISOString(), messages: [
            { role: 'user', content: cleanQuery, created_at: new Date().toISOString() },
            { role: 'assistant', content: reportText, sources: res.sources || [], confidence: res.confidence || null, created_at: new Date().toISOString() },
          ] }).catch(() => {});

          if (res.project) {
            setActiveProject(res.project);
          }

          if (actualSuccess) {
            try { actualSuccess(); } catch (e) { console.warn('onSuccess callback error:', e); }
          }
        }
      } else {
        // Simple Question / Normal Answer Path — stream real answer tokens so
        // text renders incrementally instead of a skeleton followed by the whole
        // answer at once.
        let streamed = '';
        const onChatActivity = (activity) => {
          if (!activity || typeof activity !== 'object') return;
          const actLabel = String(activity.label || activity.detail || '');
          if (actLabel.toLowerCase().includes('not checked against sources')) return;

          setConversationTurns((prev) => prev.map((turn) => {
            if (turn.id !== turnId) return turn;
            const currentActs = Array.isArray(turn.activities) ? [...turn.activities] : [];
            const eventKey = activity.id || `${activity.stage || 'chat'}-${currentActs.length}`;
            const existingIdx = activity.id
              ? currentActs.findIndex((a) => a.id === eventKey)
              : currentActs.findIndex((a) => a.stage === activity.stage);
            const actItem = {
              id: eventKey,
              stage: activity.stage,
              label: activity.label || activity.detail || (activity.stage === 'sources' ? 'Sources retrieved' : (activity.stage ? `Processing ${activity.stage}` : 'Processing…')),
              detail: activity.detail || activity.label || '',
              status: activity.status === 'completed' ? 'completed' : activity.status === 'failed' ? 'failed' : 'running',
              timestamp: activity.timestamp || Date.now(),
            };
            if (existingIdx >= 0) currentActs[existingIdx] = { ...currentActs[existingIdx], ...actItem };
            else currentActs.push(actItem);
            return {
              ...turn,
              activities: currentActs,
              // GEN-3.3.12: Never promote activityTier during streaming for turns that
              // the backend explicitly set to 'none' (time/date/utility queries).
              // The final response at line ~622 will apply the definitive activityTier.
              activityTier: turn.activityTierLocked ? turn.activityTier : (turn.activityTier === 'none' && currentActs.length > 0 ? 'compact' : (turn.activityTier || 'compact'))
            };
          }));
        };

        const res = await sendChatStream(cleanQuery, activeProject?.id, conversationId, {
          onToken: (delta, meta) => {
            const replace = Boolean(meta?.replace);
            streamed = replace ? delta : streamed + delta;
            if (streamed && streamed.trim()) streamedAnyText = true;
            setNormalAnswer(() => streamed);
            setConversationTurns((prev) => prev.map((turn) => turn.id === turnId ? { ...turn, answer: streamed } : turn));
          },
          onActivity: onChatActivity,
          conversationHistory: priorHistory,
          correlation: { requestId, messageId, mode: requestedMode, deepResearch: false, ...(backendModelId ? { model: backendModelId } : {}) },
          signal: requestController.signal,
          variation: Boolean(actualOptions.variation),
          previousAnswer: actualOptions.previousAnswer || '',
          attachments,
          mode: requestedMode,
          deepResearch: false,
        });

        if (res?.incomplete) {
          setSessionState('FAILED');
          setErrorFeedback('Response stream was interrupted before completion. Please retry.');
          setConversationTurns((prev) => prev.map((turn) => turn.id === turnId
            ? {
                ...turn,
                answer: res.response || streamed || '',
                isLoading: false,
                error: 'Response stream was interrupted before completion.',
              }
            : turn));
          return;
        }

        setSessionState('COMPLETE');
        const finalAnswer = res.response || streamed || 'No response returned.';
        // GEN-3.3.12: Utility responses (time/date) explicitly send sources:[] — respect that.
        const finalTaskCategory = res.taskCategory || 'GENERAL_KNOWLEDGE';
        const isUtility = finalTaskCategory === 'TIME_AND_DATE' || finalTaskCategory === 'LOCAL_ONLY' || res.taskType === 'datetime' || Boolean(res.noSearch);
        const finalSources = isUtility ? [] : (Array.isArray(res.sources) ? res.sources : []);
        setNormalAnswer(finalAnswer);
        setNormalSources(finalSources);
        const finalConfidence = (!isUtility && finalSources.length > 0 && res.confidence) ? res.confidence : null;
        setResponseConfidence(finalConfidence);
        setConversationTurns((prev) => prev.map((turn) => turn.id === turnId
          ? {
              ...turn,
              answer: finalAnswer,
              sources: finalSources,
              confidence: finalConfidence,
              isLoading: false,
              completedAt: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
              retrievalDiagnostics: res.retrievalDiagnostics || null,
            }
          : turn));

        if (!isUtility && res.sources && res.sources.length > 0) {
          setConfidenceChecking(true);
          checkAnswerConfidence(res.response || streamed || '', res.sources, cleanQuery).then((checked) => {
            const confidence = checked?.confidence;
            if (!confidence || String(confidence?.overall?.level || '').toLowerCase().includes('not checked')) return;
            setResponseConfidence(confidence);
            setConversationTurns((prev) => prev.map((turn) => turn.id === turnId ? { ...turn, confidence } : turn));
          }).catch((error) => console.warn('[confidence check failed]', error.message)).finally(() => setConfidenceChecking(false));
        }

        saveLocalConversation({ ...newHistoryEntry, updatedAt: new Date().toISOString(), messages: [
          { role: 'user', content: cleanQuery, created_at: new Date().toISOString() },
          { role: 'assistant', content: res.response || streamed || '', sources: res.sources || [], confidence: finalConfidence, created_at: new Date().toISOString() },
        ] }).catch(() => {});

        setConversationTurns((prev) => prev.map((turn) => {
          if (turn.id !== turnId) return turn;
          const finalizedActs = (turn.activities || []).map((act) => ({
            ...act,
            status: act.status === 'running' ? 'completed' : act.status,
          })).filter((act) => !String(act.label || '').toLowerCase().includes('not checked'));
          // GEN-3.3.12: Utility responses (TIME_AND_DATE, etc.) explicitly send
          // activityTier:'none' and sources:[]. Respect that — never show source
          // indicators or activity panels for deterministic utility answers.
          const finalTaskCategory = res.taskCategory || 'GENERAL_KNOWLEDGE';
          const isUtilityResponse = finalTaskCategory === 'TIME_AND_DATE' || res.taskType === 'datetime';
          const finalActivityTier = isUtilityResponse
            ? 'none'
            : (res.activityTier || (res.sources?.length ? 'compact' : 'none'));
          const finalSrcs = isUtilityResponse ? [] : (res.sources || []);
          return {
            ...turn,
            answer: res.response || streamed || 'No response returned.',
            sources: finalSrcs,
            confidence: isUtilityResponse ? null : finalConfidence,
            fallbackNotice: res.fallbackNotice || null,
            activities: isUtilityResponse ? [] : finalizedActs,
            activityTier: finalActivityTier,
            activityTierLocked: true,  // prevent streaming re-upgrade
            taskCategory: finalTaskCategory,
            isLoading: false,
          };
        }));
        setIsBuiltInExplanation(res.action === 'NONE' || !sysSettings.apiKeySet);

        if (res.citationPolicy === 'required' && res.sources) {
          setNormalSources(res.sources);
        }

        if (actualSuccess) {
          try { actualSuccess(); } catch (e) { console.warn('onSuccess callback error:', e); }
        }
      }
    } catch (err) {
      if (err?.status === 503) {
        setConversationTurns((prev) => prev.map((turn) => turn.id === turnId
          ? { ...turn, isLoading: false, error: err.message || 'Service is temporarily unavailable. Please retry.' }
          : turn));
        setSessionState('FAILED');
        setErrorFeedback(err.message || 'Service is temporarily unavailable. Please retry.');
        return;
      }
      if (err?.status === 401 || String(err?.message || '').toLowerCase().includes('please sign in')) {
        setCurrentUser(null);
        pendingChatRequestRef.current = { queryText, rawOptions: onSuccess, actualOptions };
        try {
          sessionStorage.setItem('atlas_draft_prompt', JSON.stringify({
            text: rawQuery.trim(),
            mode: actualOptions?.mode || 'auto',
            model: actualOptions?.model || selectedModel,
          }));
        } catch { /* ignore */ }
        setConversationTurns((prev) => prev.filter((turn) => turn.id !== turnId));
        setSessionState('IDLE');
        setErrorFeedback(null);
        if (onNavigateAuth) {
          onNavigateAuth('signin');
        } else {
          setAuthPromptReason('Your session expired. Please sign in again to continue.');
          setAuthModalMode('signin');
          setAuthModalOpen(true);
        }
        return;
      }
      if (err?.name === 'AbortError' || requestController.signal.aborted) {
        setConversationTurns((prev) => prev.map((turn) => turn.id === turnId ? { ...turn, isLoading: false, stopped: true } : turn));
        setSessionState((prev) => (prev === 'IN_PROGRESS' ? 'CANCELLED' : prev));
        if (requestControllerRef.current === requestController) {
          setErrorFeedback('Stopped');
        }
        return;
      }
      // If streamed content was already captured, do not spoil a valid answer with an error banner
      setConversationTurns((prev) => prev.map((turn) => {
        if (turn.id !== turnId) return turn;
        if (turn.answer && turn.answer.trim().length > 0) {
          return {
            ...turn,
            isLoading: false,
            incomplete: true,
            error: typeof err?.message === 'string' ? err.message : 'Response interrupted before completion',
          };
        }
        return {
          ...turn,
          isLoading: false,
          error: typeof err?.message === 'string' ? err.message : 'Error generating response'
        };
      }));
      setSessionState('FAILED');
      setErrorFeedback(() => {
        if (err?.name === 'TypeError') return 'Connection lost';
        return typeof err?.message === 'string' ? err.message : 'Submission failed';
      });
    } finally {
      if (requestControllerRef.current === requestController) {
        setIsPending(false);
        requestControllerRef.current = null;
        sendingRef.current = false;
      }
    }
  };

  const handleStopRequest = () => requestControllerRef.current?.abort();

  const handleEditMessage = (index, text) => {
    requestControllerRef.current?.abort();
    sendingRef.current = false;
    const retained = conversationTurns.slice(0, index);
    setConversationTurns(retained);
    setUserQuestion(text);
    handleSendQuestion(text, undefined, { deepResearch: false, historyOverride: retained });
  };
  const handleRegenerate = (question, previousAnswer) => {
    handleSendQuestion(question, undefined, { deepResearch: false, variation: true, previousAnswer });
  };

  const handleSelectConversation = async (item, updateUrl = true) => {
    if (!currentUser) return;
    const selectedId = item?.conversationId || item?.id;
    if (!selectedId) return;
    const requestEpoch = authEpochRef.current;
    setSidebarOpen(false);
    if (updateUrl) window.history.pushState({ chatId: selectedId }, '', `/chat/${encodeURIComponent(selectedId)}`);
    setHistoryLoadState('loading');
    const messages = await fetchConversationMessages(selectedId);
    if (requestEpoch !== authEpochRef.current) return;
    const rows = Array.isArray(messages) ? messages : (messages?.messages || []);
    const turns = [];
    let current = null;
    for (const message of rows) {
      if (message.role === 'user') {
        current = { id: message.id || `${selectedId}:${turns.length}`, question: message.content || '', answer: '', sources: [], confidence: null, activity: [], isLoading: false, mode: 'normal', loadedFromHistory: true };
        turns.push(current);
      } else if (message.role === 'assistant' && current) {
        current.answer = message.content || '';
        current.sources = message.sources || message.metadata?.sources || [];
        current.confidence = message.confidence || message.metadata?.confidence || null;
        current.activity = message.activity || message.research_steps || message.metadata?.activity || [];
        current.activities = current.activity;
        const docAttachments = (current.sources || [])
          .filter((s) => s && (s.document_id || s.type === 'document'))
          .map((s) => ({
            id: s.document_id || s.id,
            document_id: s.document_id || s.id,
            filename: s.source || s.title || 'document',
          }));
        current.attachments = message.attachments || message.metadata?.attachments || (current.attachments?.length ? current.attachments : docAttachments);
        current.completedAt = message.created_at ? new Date(message.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : (message.timestamp || '');
      }
    }
    if (!turns.length) {
      setHistoryLoadState('not_found');
      setErrorFeedback('Conversation not found');
      return;
    }
    setHistoryLoadState('ready');
    setConversationId(selectedId);
    setConversationTurns(turns);
    setUserQuestion(turns.at(-1)?.question || '');
    setNormalAnswer(turns.at(-1)?.answer || '');
    setIsDeepResearch(false);
    setSessionState(turns.length ? 'COMPLETE' : 'IDLE');
    setErrorFeedback(null);
    setActiveNav('research');
  };

  useEffect(() => {
    const onPopState = () => {
      const match = window.location.pathname.match(/^\/chat\/([^/]+)/);
      if (!match) {
        handleNewQuestion();
        return;
      }
      const item = historyItems.find((entry) => String(entry.conversationId || entry.id) === decodeURIComponent(match[1]));
      if (item) handleSelectConversation(item, false);
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [historyItems]);

  useEffect(() => {
    if (!historyItems.length) return;
    const match = window.location.pathname.match(/^\/chat\/([^/]+)/);
    if (match && !conversationTurns.length) {
      const id = decodeURIComponent(match[1]);
      const item = historyItems.find((entry) => String(entry.conversationId || entry.id) === id);
      if (item) handleSelectConversation(item, false);
      else setHistoryLoadState('not_found');
    }
  }, [historyItems]);

  // Initialize and synchronize URL path (/atlas, /atlas/experiments, etc.)
  useEffect(() => {
    const path = window.location.pathname;
    if (path.startsWith('/atlas')) {
      const sub = path.replace(/^\/atlas\/?/, '');
      if (['research', 'experiments', 'sources', 'hypotheses', 'reports', 'history', 'training'].includes(sub)) {
        setActiveNav(sub);
      }
    } else if (!path.startsWith('/chat/')) {
      window.history.replaceState(null, '', '/atlas');
    }

    const handlePopState = () => {
      const p = window.location.pathname;
      if (p.startsWith('/atlas')) {
        const sub = p.replace(/^\/atlas\/?/, '');
        if (['research', 'experiments', 'sources', 'hypotheses', 'reports', 'history', 'training'].includes(sub)) {
          setActiveNav(sub);
          return;
        }
      }
      setActiveNav('research');
    };

    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  const handleSelectNav = (nav) => {
    setActiveNav(nav);
    const targetPath = nav === 'research' ? '/atlas' : `/atlas/${nav}`;
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, '', targetPath);
    }
  };

  // Download Report as Markdown (.md) file
  const handleDownloadReport = () => {
    if (!reportMd) return;
    const blob = new Blob([reportMd], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `Atlas_Research_Report_${Date.now()}.md`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  // Title for top header based on active navigation item
  const navTitles = {
    research: 'Research Workspace',
    experiments: 'Experiments Directory',
    sources: 'Primary Sources',
    hypotheses: 'Scientific Hypotheses',
    reports: 'Scientific Reports',
    history: 'Session History',
  };

  if (activeNav === 'research' && conversationTurns.length === 0) {
    return (
      <div className="flex h-screen w-screen bg-[var(--bg-main)] text-[var(--text-main)] font-sans overflow-hidden select-none">
        <Sidebar
          activeNav={activeNav}
          onSelectNav={handleSelectNav}
          onNewQuestion={handleNewQuestion}
          onOpenSettings={() => setIsSettingsOpen(true)}
          isMobileOpen={isMobileNavOpen}
          onMobileClose={() => setIsMobileNavOpen(false)}
          historyItems={historyItems}
          activeConversationId={conversationId}
          onSelectHistoryItem={handleSelectConversation}
          onDeleteHistoryItem={handleDeleteConversation}
          onRenameHistoryItem={handleRenameConversation}
          currentUser={currentUser}
          onOpenAuth={(mode) => {
            if (onNavigateAuth) {
              onNavigateAuth(mode || 'signin');
              return;
            }
            setAuthPromptReason('');
            setAuthModalMode(mode || 'signin');
            setAuthModalOpen(true);
          }}
          onSignOut={handleSignOutAccount}
          onRenameUser={handleRenameUser}
          backendConnected={backendConnected}
          connectionState={connectionState}
          theme={theme}
          onThemeChange={() => setTheme((current) => current === 'system' ? 'light' : current === 'light' ? 'dark' : 'system')}
          isOpen={sidebarOpen}
          onToggleSidebar={() => setSidebarOpen((open) => !open)}
        />
        <div className="flex-1 min-w-0 h-screen overflow-hidden relative">
          <AtlasHomeScreen
            currentUser={currentUser}
            selectedModel={selectedModel}
            onSelectModel={(m) => {
              setSelectedModel(m);
              try { localStorage.setItem('atlas-model', m); } catch {}
            }}
            onOpenMobileMenu={() => setIsMobileNavOpen(true)}
            sidebarOpen={sidebarOpen}
            onToggleSidebar={() => setSidebarOpen((open) => !open)}
            onLogIn={() => onNavigateAuth ? onNavigateAuth('signin') : setAuthModalOpen(true)}
            onSignUp={() => onNavigateAuth ? onNavigateAuth('signup') : setAuthModalOpen(true)}
            onSubmitQuery={(q, onSuccessOrOpts, maybeOpts) => handleSendQuestion(q, onSuccessOrOpts, maybeOpts)}
          />
        </div>
        <SettingsModal
          isOpen={isSettingsOpen}
          onClose={() => setIsSettingsOpen(false)}
          settings={sysSettings}
          onSaveSettings={handleSaveSettings}
          theme={theme}
          onSetTheme={setTheme}
          currentUser={currentUser}
          onRenameUser={handleRenameUser}
          onSignOut={handleSignOutAccount}
          onOpenAuth={(mode) => {
            if (onNavigateAuth) {
              onNavigateAuth(mode || 'signin');
              return;
            }
            setAuthModalMode(mode || 'signin');
            setAuthModalOpen(true);
          }}
          historyItems={historyItems}
          onExportHistory={handleExportHistory}
          onClearLocalCache={clearLocalHistory}
        />
        <AuthModal
          isOpen={authModalOpen}
          initialMode={authModalMode}
          promptReason={authPromptReason}
          onClose={() => { setAuthModalOpen(false); setAuthPromptReason(''); }}
          onSignIn={handleSignIn}
          onSignUp={handleSignUp}
        />
      </div>
    );
  }

  if (activeNav === 'research') {
    return (
      <div className="flex h-screen w-screen bg-[var(--bg-main)] text-[var(--text-main)] font-sans overflow-hidden select-none">
        <Sidebar
          activeNav={activeNav}
          onSelectNav={handleSelectNav}
          onNewQuestion={handleNewQuestion}
          onOpenSettings={() => setIsSettingsOpen(true)}
          isMobileOpen={isMobileNavOpen}
          onMobileClose={() => setIsMobileNavOpen(false)}
          historyItems={historyItems}
          activeConversationId={conversationId}
          onSelectHistoryItem={handleSelectConversation}
          onDeleteHistoryItem={handleDeleteConversation}
          onRenameHistoryItem={handleRenameConversation}
          currentUser={currentUser}
          onOpenAuth={(mode) => {
            if (onNavigateAuth) {
              onNavigateAuth(mode || 'signin');
              return;
            }
            setAuthPromptReason('');
            setAuthModalMode(mode || 'signin');
            setAuthModalOpen(true);
          }}
          onSignOut={handleSignOutAccount}
          onRenameUser={handleRenameUser}
          backendConnected={backendConnected}
          connectionState={connectionState}
          theme={theme}
          onThemeChange={() => setTheme((current) => current === 'system' ? 'light' : current === 'light' ? 'dark' : 'system')}
          isOpen={sidebarOpen}
          onToggleSidebar={() => setSidebarOpen((open) => !open)}
        />
        <main className="flex-1 min-w-0 h-screen overflow-hidden relative flex flex-col bg-[var(--bg-main)]" inert={isMobileNavOpen ? '' : undefined}>
          <header className="md:hidden flex items-center justify-between px-3 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--surface)] shrink-0 z-20">
            <button
              type="button"
              onClick={() => setIsMobileNavOpen(true)}
              aria-label="Open menu"
              className="h-9 w-9 rounded-lg flex items-center justify-center border border-[var(--border-subtle)] bg-[var(--bg-main)] text-[var(--text-main)]"
            >
              <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
            <span className="text-sm font-bold tracking-tight text-[var(--text-main)]">Atlas</span>
            <button
              type="button"
              onClick={handleNewQuestion}
              aria-label="New chat"
              className="h-9 px-2.5 rounded-lg flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-main)] text-xs font-medium text-[var(--text-main)]"
            >
              <span>+ New</span>
            </button>
          </header>
          <AtlasLanding
            greeting={greeting}
            onSendMessage={handleSendQuestion}
            onStop={handleStopRequest}
            conversationTurns={conversationTurns}
            isPending={isPending}
            onNewChat={handleNewQuestion}
            historyItems={historyItems}
            onSelectHistoryItem={handleSelectConversation}
            theme={theme}
            onThemeChange={() => setTheme((current) => current === 'system' ? 'light' : current === 'light' ? 'dark' : 'system')}
            backendConnected={backendConnected}
            connectionState={connectionState}
            errorFeedback={errorFeedback}
            sidebarOpen={sidebarOpen}
            onToggleSidebar={() => setSidebarOpen((open) => !open)}
            historyLoadState={historyLoadState}
            activeConversationId={conversationId}
            confidenceChecking={confidenceChecking}
            onEditMessage={handleEditMessage}
            onRetry={(q) => handleSendQuestion(q, undefined, { deepResearch: false })}
            selectedModel={selectedModel}
            onSelectModel={(m) => {
              setSelectedModel(m);
              try { localStorage.setItem('atlas-model', m); } catch {}
            }}
          />
        </main>
        <SettingsModal
          isOpen={isSettingsOpen}
          onClose={() => setIsSettingsOpen(false)}
          settings={sysSettings}
          onSaveSettings={handleSaveSettings}
          theme={theme}
          onSetTheme={setTheme}
          currentUser={currentUser}
          onRenameUser={handleRenameUser}
          onSignOut={handleSignOutAccount}
          onOpenAuth={(mode) => {
            if (onNavigateAuth) {
              onNavigateAuth(mode || 'signin');
              return;
            }
            setAuthModalMode(mode || 'signin');
            setAuthModalOpen(true);
          }}
          historyItems={historyItems}
          onExportHistory={handleExportHistory}
          onClearLocalCache={clearLocalHistory}
        />
        <AuthModal
          isOpen={authModalOpen}
          initialMode={authModalMode}
          promptReason={authPromptReason}
          onClose={() => { setAuthModalOpen(false); setAuthPromptReason(''); }}
          onSignIn={handleSignIn}
          onSignUp={handleSignUp}
        />
      </div>
    );
  }

  return (
    <div className="flex h-screen w-screen bg-[var(--bg-main)] text-[var(--text-main)] font-sans overflow-hidden select-none">
      
      {/* 1. Left Navigation Column (~210px wide) */}
      <Sidebar
        activeNav={activeNav}
        onSelectNav={handleSelectNav}
        onNewQuestion={handleNewQuestion}
        onOpenSettings={() => setIsSettingsOpen(true)}
        isMobileOpen={isMobileNavOpen}
        onMobileClose={() => setIsMobileNavOpen(false)}
        historyItems={historyItems}
        activeConversationId={conversationId}
        onSelectHistoryItem={handleSelectConversation}
        onDeleteHistoryItem={handleDeleteConversation}
        onRenameHistoryItem={handleRenameConversation}
        currentUser={currentUser}
        onOpenAuth={(mode) => {
          if (onNavigateAuth) {
            onNavigateAuth(mode || 'signin');
            return;
          }
          setAuthPromptReason('');
          setAuthModalMode(mode || 'signin');
          setAuthModalOpen(true);
        }}
        onSignOut={handleSignOutAccount}
        onRenameUser={handleRenameUser}
        backendConnected={backendConnected}
        connectionState={connectionState}
        theme={theme}
        onThemeChange={() => setTheme((current) => current === 'system' ? 'light' : current === 'light' ? 'dark' : 'system')}
        isOpen={sidebarOpen}
        onToggleSidebar={() => setSidebarOpen((open) => !open)}
      />

      {/* Main Workspace Stack (Center Column + Right Context Sidebar) */}
      <div className="flex-1 min-w-0 flex flex-col h-screen overflow-hidden">
        
        {/* 3-Column Content Body */}
        <div className="flex-1 min-w-0 flex overflow-hidden relative">
          
          {/* 2. Center Workspace Area (Flexible width) */}
          <main className="flex-1 min-w-0 flex flex-col h-full overflow-hidden relative bg-[var(--bg-main)]">
            <header className="md:hidden flex items-center justify-between px-3 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--surface)] shrink-0 z-20">
              <button
                type="button"
                onClick={() => setIsMobileNavOpen(true)}
                aria-label="Open menu"
                className="h-9 w-9 rounded-lg flex items-center justify-center border border-[var(--border-subtle)] bg-[var(--bg-main)] text-[var(--text-main)]"
              >
                <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M4 6h16M4 12h16M4 18h16" />
                </svg>
              </button>
              <span className="text-sm font-bold tracking-tight text-[var(--text-main)]">Atlas</span>
              <button
                type="button"
                onClick={handleNewQuestion}
                aria-label="New chat"
                className="h-9 px-2.5 rounded-lg flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-main)] text-xs font-medium text-[var(--text-main)]"
              >
                <span>+ New</span>
              </button>
            </header>
            {!sidebarOpen && (
              <div className="hidden md:flex items-center px-4 pt-3 shrink-0 z-20">
                <button
                  type="button"
                  onClick={() => setSidebarOpen(true)}
                  aria-label="Open sidebar"
                  title="Open sidebar"
                  className="h-8 w-8 rounded-lg flex items-center justify-center border border-[var(--border-subtle)] bg-[var(--surface)] text-[var(--text-main)] hover:bg-[var(--surface-hover)] cursor-pointer"
                >
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <rect x="1.75" y="2.25" width="12.5" height="11.5" rx="2" stroke="currentColor" strokeWidth="1.4" />
                    <path d="M5.75 2.5v11" stroke="currentColor" strokeWidth="1.4" />
                  </svg>
                </button>
              </div>
            )}
            
            {/* View Switching based on activeNav destination */}
            {activeNav === 'research' && (
              <AnimatePresence mode="wait">
                {!userQuestion && sessionState === 'IDLE' ? (
                  // Initial Atlas Landing Screen View
                  <motion.div
                    key="start-screen"
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -20, transition: { duration: 0.35, ease: [0.16, 1, 0.3, 1] } }}
                    className="flex-1 w-full h-full min-h-0"
                  >
                    <AtlasLanding 
                      greeting={greeting}
                      onSendMessage={handleSendQuestion}
                      backendConnected={backendConnected}
                      connectionState={connectionState}
                      errorFeedback={errorFeedback}
                      onToggleSidebar={() => setSidebarOpen(!sidebarOpen)}
                      onOpenSettings={() => setIsSettingsOpen(true)}
                      historyItems={historyItems}
                      onSelectHistoryItem={handleSelectConversation}
                      onRetry={(q) => handleSendQuestion(q, undefined, { deepResearch: false })}
                    />
                  </motion.div>
                ) : (
                  // Conversation Workspace View
                  <motion.div
                    key="conversation-view"
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
                    className="flex-1 flex flex-col w-full h-full min-h-0"
                  >
                    {!isDeepResearch ? (
                      // Simple Question Normal Answer View
                      <NormalAnswerView
                        userQuestion={userQuestion}
                        answer={normalAnswer}
                        sources={normalSources}
                        confidence={responseConfidence}
                        confidenceChecking={confidenceChecking}
                      onEditMessage={handleEditMessage}
                        isLoading={isPending && !normalAnswer}
                        turns={conversationTurns}
                        onRetry={(question) => handleSendQuestion(question, undefined, { deepResearch: false })}
                        onEdit={handleEditMessage}
                        onRegenerate={handleRegenerate}
                      />
                    ) : (
                      // Deep Research Workspace View
                      <ResearchWorkspaceView
                        userQuestion={userQuestion}
                        routingMode={routingMode}
                        sessionState={sessionState}
                        stageEvents={stageEvents}
                        experiments={experiments}
                        currentExperiment={currentExperiment}
                        latestFinding={latestInsight}
                        reportMd={reportMd || streamedResearchAnswer}
                        backendConnected={backendConnected}
                        connectionState={connectionState}
                        confidence={responseConfidence}
                        confidenceChecking={confidenceChecking}
                        priorTurns={conversationTurns.slice(0, -1)}
                        canRetry={sessionState === 'FAILED'}
                        onRetryStage={() => handleSendQuestion(userQuestion)}
                        onDownloadReport={handleDownloadReport}
                      />
                    )}
                  </motion.div>
                )}
              </AnimatePresence>
            )}

            {activeNav === 'experiments' && (
              <ExperimentsView
                experiments={experiments}
                currentExperiment={currentExperiment}
              />
            )}

            {activeNav === 'sources' && (
              <SourcesView sources={validatedSources} />
            )}

            {activeNav === 'hypotheses' && (
              <HypothesesView
                hypotheses={[]}
                nextHypothesis={nextHypothesis}
                nextExperiment={nextExperiment}
                hasRealRunAction={false}
              />
            )}

            {activeNav === 'reports' && (
              <ReportsView
                reportMd={reportMd}
                onDownloadReport={handleDownloadReport}
                userQuestion={userQuestion}
              />
            )}

            {activeNav === 'history' && (
              <HistoryView
                historyItems={historyItems}
                activeConversationId={conversationId}
                currentUser={currentUser}
                historyLoadState={historyLoadState}
                onRetryLoad={() => refreshConversations()}
                onSelectHistoryItem={handleSelectConversation}
                onDeleteHistoryItem={handleDeleteConversation}
                onRenameHistoryItem={handleRenameConversation}
              />
            )}

            {activeNav === 'training' && (
              <TrainingDashboardView currentUser={currentUser} />
            )}

            {/* Anchored Bottom Command Composer (shown only when in active conversation view) */}
            {activeNav === 'research' && (userQuestion || sessionState !== 'IDLE') && (
              <motion.div
                initial={{ opacity: 0, y: 15 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
                className="atlas-prompt-dock absolute bottom-0 left-0 right-0 p-3 sm:p-4 bg-gradient-to-t from-[#121212] via-[#121212]/95 to-transparent z-20"
              >
                <div className="max-w-[600px] mx-auto w-full">
                  <QuestionComposer
                    onSubmit={handleSendQuestion}
                    isPending={isPending}
                    backendConnected={backendConnected}
                    connectionState={connectionState}
                    errorFeedback={errorFeedback}
                    onStop={handleStopRequest}
                    onRetry={() => userQuestion && handleSendQuestion(userQuestion)}
                    isEmptyState={false}
                  />
                </div>
              </motion.div>
            )}
          </main>
        </div>
      </div>

      {/* Research Settings & Telemetry Modal */}
      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        settings={sysSettings}
        onSaveSettings={handleSaveSettings}
        theme={theme}
        onSetTheme={setTheme}
        currentUser={currentUser}
        onRenameUser={handleRenameUser}
        onSignOut={handleSignOutAccount}
        onOpenAuth={(mode) => {
          if (onNavigateAuth) {
            onNavigateAuth(mode || 'signin');
            return;
          }
          setAuthModalMode(mode || 'signin');
          setAuthModalOpen(true);
        }}
        historyItems={historyItems}
        onExportHistory={handleExportHistory}
        onClearLocalCache={clearLocalHistory}
      />

      <AuthModal
        isOpen={authModalOpen}
        initialMode={authModalMode}
        promptReason={authPromptReason}
        onClose={() => { setAuthModalOpen(false); setAuthPromptReason(''); }}
        onSignIn={handleSignIn}
        onSignUp={handleSignUp}
      />
    </div>
  );
}

export default function App() {
  const [currentPath, setCurrentPath] = useState(window.location.pathname);
  const [sessionUser, setSessionUser] = useState(null);

  useEffect(() => {
    const handlePopState = () => setCurrentPath(window.location.pathname);
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  useEffect(() => {
    if (window.location.pathname.startsWith('/sso-callback')) {
      window.history.replaceState({}, '', '/atlas');
      setCurrentPath('/atlas');
    } else if (window.location.pathname === '/login' || window.location.pathname === '/auth') {
      window.history.replaceState({}, '', '/signin');
      setCurrentPath('/signin');
    }
  }, [currentPath]);

  const navigateTo = (path) => {
    if (window.location.pathname !== path) {
      window.history.pushState({}, '', path);
    }
    setCurrentPath(path);
  };

  const handleSignOut = () => {
    setSessionUser(null);
    navigateTo('/atlas');
  };

  if (currentPath === '/signin' || currentPath === '/signup' || currentPath === '/login' || currentPath === '/auth') {
    const initialMode = currentPath === '/signup' ? 'signup' : 'signin';
    const urlErrorCode = new URLSearchParams(window.location.search).get('error') || '';
    const isPreviewHost = typeof window !== 'undefined' && /--|-git-|localhost|127\.0\.0\.1/.test(window.location.hostname || '');
    const errorMessages = {
      google_not_configured: isPreviewHost
        ? 'Google Sign-In is not enabled on this preview environment. Please sign in with email and password.'
        : 'Google Sign-In is temporarily unavailable. Please sign in with email and password.',
      google_cancelled: 'Google Sign-In was cancelled.',
      google_state_invalid: 'Google Sign-In session expired. Please try again.',
      google_email_unverified: 'Your Google account email must be verified to sign in.',
      google_auth_failed: 'Google Sign-In failed. Please try again.',
    };
    return (
      <AtlasLogin
        initialMode={initialMode}
        initialError={errorMessages[urlErrorCode] || ''}
        onModeChange={(nextMode) => navigateTo(nextMode === 'signup' ? '/signup' : '/signin')}
        onSignIn={async ({ email, password }) => {
          const res = await signInAccount({ email, password });
          if (res?.user) setSessionUser(res.user);
          return res;
        }}
        onSignUp={async ({ email, password, name }) => {
          const res = await signUpAccount({ email, password, name });
          if (res?.user) setSessionUser(res.user);
          return res;
        }}
        onGoogleSignIn={async () => {
          const cfg = await fetchGoogleAuthConfig();
          if (cfg?.unavailable) {
            throw new Error('Unable to reach Google Sign-In right now. Please try again or use email and password.');
          }
          if (!cfg?.enabled) {
            throw new Error(errorMessages.google_not_configured);
          }
          window.location.assign(getGoogleAuthStartUrl());
        }}
        onBack={() => {
          try { sessionStorage.setItem('atlas_restore_focus', '1'); } catch {}
          navigateTo('/atlas');
        }}
        onSuccess={() => {
          try { sessionStorage.setItem('atlas_restore_focus', '1'); } catch {}
          navigateTo('/atlas');
        }}
      />
    );
  }

  return (
    <WorkspaceApp
      initialUser={sessionUser}
      onSignOut={handleSignOut}
      onNavigateAuth={(mode) => navigateTo(mode === 'signup' ? '/signup' : '/signin')}
    />
  );
}
