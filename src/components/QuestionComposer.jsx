import React, { useState, useEffect, useRef, useCallback } from 'react';
import { uploadRagDocument } from '../api';
import { MAX_UPLOAD_FILE_BYTES, formatOversizedFileError, formatUploadError } from '../utils/uploadLimits';

/**
 * Question Composer:
 * Features:
 * - Single rounded pill container (`rounded-2xl`) with dark surface `#1C1C20`
 * - File attachment button (+) triggering file picker for documents & images
 * - Drag-and-drop file ingestion support
 * - Real-time attachment status chips (UPLOADING, INDEXING, READY, FAILED)
 * - Keyboard shortcuts: Enter to send (Shift+Enter for newline), Cmd/Ctrl+K to focus
 * - Speech-to-text via Web Speech API with full lifecycle & error handling
 * - Right action button:
 *   - When empty: Microphone toggle with listening animation state
 *   - When text typed or files attached: Send button
 */
export default function QuestionComposer({
  onSubmit,
  isPending = false,
  backendConnected = false,
  connectionState = 'CONNECTING',
  errorFeedback = null,
  onStop = null,
  onRetry = null,
  placeholder = null,
  isEmptyState = false,
}) {
  const [text, setText] = useState('');
  const [isListening, setIsListening] = useState(false);
  const [speechError, setSpeechError] = useState(null);
  const [attachments, setAttachments] = useState([]);
  const [attachmentNotice, setAttachmentNotice] = useState('');
  const [isDragging, setIsDragging] = useState(false);

  const textareaRef = useRef(null);
  const fileInputRef = useRef(null);
  const recognitionRef = useRef(null);
  const baseTextRef = useRef('');
  const pendingSendRef = useRef(null);

  // Clean up SpeechRecognition on unmount
  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.abort();
        } catch (e) {
          // ignore cleanup errors
        }
        recognitionRef.current = null;
      }
    };
  }, []);

  // Cmd/Ctrl+K keyboard shortcut to focus the input
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        textareaRef.current?.focus();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  // Auto-adjust textarea height dynamically (keep compact 24px single-line height when empty)
  useEffect(() => {
    if (textareaRef.current) {
      if (!text) {
        textareaRef.current.style.height = '24px';
        textareaRef.current.style.overflowY = 'hidden';
        return;
      }
      const mobile = window.matchMedia('(max-width: 640px)').matches;
      const maxHeight = Math.min(window.innerHeight * 0.35, mobile ? 160 : 180);
      textareaRef.current.style.height = '24px';
      const nextHeight = Math.min(Math.max(textareaRef.current.scrollHeight, 24), maxHeight);
      textareaRef.current.style.height = `${nextHeight}px`;
      textareaRef.current.style.overflowY = textareaRef.current.scrollHeight > maxHeight ? 'auto' : 'hidden';
    }
  }, [text]);

  // Stop active speech recognition safely
  const stopListening = useCallback(() => {
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch (e) {
        try { recognitionRef.current.abort(); } catch (err) {}
      }
      recognitionRef.current = null;
    }
    setIsListening(false);
  }, []);

  // Toggle speech recognition session with proper event lifecycle
  const toggleListening = (e) => {
    if (e) e.preventDefault();
    setSpeechError(null);

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      setSpeechError('Voice recognition is not supported in this browser. Please type your question.');
      return;
    }

    if (isListening) {
      stopListening();
      return;
    }

    try {
      const recog = new SpeechRecognition();
      recog.continuous = true;
      recog.interimResults = true;
      recog.lang = 'en-US';

      baseTextRef.current = text ? (text.endsWith(' ') ? text : text + ' ') : '';

      recog.onstart = () => {
        setIsListening(true);
        setSpeechError(null);
      };

      recog.onresult = (event) => {
        let interim = '';
        let final = '';

        for (let i = event.resultIndex; i < event.results.length; ++i) {
          if (event.results[i].isFinal) {
            final += event.results[i][0].transcript;
          } else {
            interim += event.results[i][0].transcript;
          }
        }

        if (final) {
          baseTextRef.current += final + ' ';
        }

        setText(baseTextRef.current + interim);
      };

      recog.onerror = (event) => {
        console.warn('Speech recognition error:', event.error);
        if (event.error === 'not-allowed') {
          setSpeechError('Microphone permission denied. Please allow microphone access in browser settings.');
        } else if (event.error === 'no-speech') {
          // ignore no-speech
        } else {
          setSpeechError(`Voice input error (${event.error}). Please type your question.`);
        }
        stopListening();
      };

      recog.onend = () => {
        setIsListening(false);
        recognitionRef.current = null;
      };

      recognitionRef.current = recog;
      recog.start();
      textareaRef.current?.focus();
    } catch (err) {
      console.warn('Failed to start speech recognition:', err);
      setIsListening(false);
      recognitionRef.current = null;
      if (err.name === 'NotAllowedError') {
        setSpeechError('Microphone permission denied. Please enable microphone access in browser settings.');
      } else {
        setSpeechError('Could not start voice recognition. Please try again.');
      }
    }
  };

  // Upload and process files with granular lifecycle states
  const processFiles = async (fileList) => {
    if (!fileList || fileList.length === 0) return;

    const files = Array.from(fileList);
    for (const file of files) {
      const tempId = `temp-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
      const ext = file.name.split('.').pop().toLowerCase();
      const isImg = ['png', 'jpg', 'jpeg', 'webp', 'gif'].includes(ext);

      // Pre-validation: Check for unsupported videos or legacy binary formats
      const isVideo = ['mp4', 'mov', 'avi', 'mkv', 'webm', 'wmv', 'm4v', 'flv'].includes(ext);
      const isLegacyOffice = ['doc', 'xls', 'ppt'].includes(ext);
      setAttachmentNotice('');

      if (isVideo) {
        setAttachments((prev) => [...prev, {
          tempId,
          rawFile: file,
          id: null,
          filename: file.name,
          size: file.size,
          doc_type: ext,
          is_image: false,
          status: 'FAILED',
          stage: 'extracting',
          category: 'unsupported_video',
          error: `Video files (.${ext}) are not supported. Please attach a document or still image.`,
        }]);
        continue;
      }

      if (isLegacyOffice) {
        const modernExt = ext === 'doc' ? 'docx' : (ext === 'xls' ? 'xlsx' : 'pptx');
        setAttachments((prev) => [...prev, {
          tempId,
          rawFile: file,
          id: null,
          filename: file.name,
          size: file.size,
          doc_type: ext,
          is_image: false,
          status: 'FAILED',
          stage: 'extracting',
          category: 'legacy_format',
          error: `Legacy .${ext} is not supported. Please save as modern .${modernExt} and re-upload.`,
        }]);
        continue;
      }

      if (file.size > MAX_UPLOAD_FILE_BYTES) {
        setAttachments((prev) => [...prev, {
          tempId,
          rawFile: file,
          id: null,
          filename: file.name,
          size: file.size,
          doc_type: ext,
          is_image: isImg,
          status: 'FAILED',
          stage: 'uploading',
          category: 'oversized_file',
          error: formatOversizedFileError(file.size),
        }]);
        continue;
      }

      const newAttachment = {
        tempId,
        rawFile: file,
        id: null,
        filename: file.name,
        size: file.size,
        doc_type: ext,
        is_image: isImg,
        status: 'UPLOADING',
        stage: 'uploading',
        error: null,
      };

      setAttachments((prev) => [...prev, newAttachment]);

      // Lifecycle status progression: UPLOADING -> EXTRACTING -> INDEXING -> STORING -> READY
      const tExtract = setTimeout(() => {
        setAttachments((prev) => prev.map((a) => a.tempId === tempId && a.status === 'UPLOADING' ? { ...a, status: 'EXTRACTING', stage: 'extracting' } : a));
      }, 400);
      const tIndex = setTimeout(() => {
        setAttachments((prev) => prev.map((a) => a.tempId === tempId && a.status === 'EXTRACTING' ? { ...a, status: 'INDEXING', stage: 'indexing' } : a));
      }, 950);
      const tStore = setTimeout(() => {
        setAttachments((prev) => prev.map((a) => a.tempId === tempId && a.status === 'INDEXING' ? { ...a, status: 'STORING', stage: 'storing' } : a));
      }, 1600);

      try {
        // Upload as chat_attachment workflow
        const res = await uploadRagDocument(file, 'chat_attachment');
        clearTimeout(tExtract); clearTimeout(tIndex); clearTimeout(tStore);
        setAttachments((prev) => prev.map((a) => {
          if (a.tempId === tempId) {
            return {
              ...a,
              id: res.id,
              status: 'READY',
              stage: 'ready',
              chunks: res.chunks,
              is_image: res.is_image,
              ocr_text: res.ocr_text,
              visual_description: res.visual_description,
              image_type: res.image_type,
            };
          }
          return a;
        }));
      } catch (err) {
        clearTimeout(tExtract); clearTimeout(tIndex); clearTimeout(tStore);
        const stage = err.stage || 'uploading';
        const errorMsg = formatUploadError(err, 'Upload failed');
        setAttachments((prev) => prev.map((a) => {
          if (a.tempId === tempId) {
            return {
              ...a,
              status: 'FAILED',
              stage,
              category: err.category || 'upload_error',
              error: errorMsg,
            };
          }
          return a;
        }));
      }
    }
  };

  const retryAttachment = async (tempId) => {
    const att = attachments.find((a) => a.tempId === tempId);
    if (!att || !att.rawFile) return;

    const ext = att.filename.split('.').pop().toLowerCase();
    if (['mp4', 'mov', 'avi', 'mkv', 'webm', 'wmv'].includes(ext)) return;
    if (['doc', 'xls', 'ppt'].includes(ext)) return;

    setAttachmentNotice('');
    setAttachments((prev) => prev.map((a) => a.tempId === tempId ? { ...a, status: 'UPLOADING', stage: 'uploading', error: null } : a));

    const tExtract = setTimeout(() => {
      setAttachments((prev) => prev.map((a) => a.tempId === tempId && a.status === 'UPLOADING' ? { ...a, status: 'EXTRACTING', stage: 'extracting' } : a));
    }, 400);
    const tIndex = setTimeout(() => {
      setAttachments((prev) => prev.map((a) => a.tempId === tempId && a.status === 'EXTRACTING' ? { ...a, status: 'INDEXING', stage: 'indexing' } : a));
    }, 950);
    const tStore = setTimeout(() => {
      setAttachments((prev) => prev.map((a) => a.tempId === tempId && a.status === 'INDEXING' ? { ...a, status: 'STORING', stage: 'storing' } : a));
    }, 1600);

    try {
      const res = await uploadRagDocument(att.rawFile, 'chat_attachment');
      clearTimeout(tExtract); clearTimeout(tIndex); clearTimeout(tStore);
      setAttachments((prev) => prev.map((a) => {
        if (a.tempId === tempId) {
          return {
            ...a,
            id: res.id,
            status: 'READY',
            stage: 'ready',
            chunks: res.chunks,
            is_image: res.is_image,
            ocr_text: res.ocr_text,
            visual_description: res.visual_description,
            image_type: res.image_type,
          };
        }
        return a;
      }));
    } catch (err) {
      clearTimeout(tExtract); clearTimeout(tIndex); clearTimeout(tStore);
      const stage = err.stage || 'uploading';
      const errorMsg = formatUploadError(err, 'Retry failed');
      setAttachments((prev) => prev.map((a) => {
        if (a.tempId === tempId) {
          return {
            ...a,
            status: 'FAILED',
            stage,
            category: err.category || 'upload_error',
            error: errorMsg,
          };
        }
        return a;
      }));
    }
  };

  const handleFileSelect = (e) => {
    if (e.target.files) {
      processFiles(e.target.files);
      e.target.value = '';
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer?.files) {
      processFiles(e.dataTransfer.files);
    }
  };

  const removeAttachment = (tempId) => {
    setAttachments((prev) => prev.filter((a) => a.tempId !== tempId));
  };

  const submitWithReadyAttachments = useCallback((promptText) => {
    if (isPending) return;
    const trimmed = String(promptText ?? text).trim();
    const hasInFlight = attachments.some((a) => ['UPLOADING', 'EXTRACTING', 'INDEXING', 'STORING'].includes(a.status));
    const hasFailed = attachments.some((a) => a.status === 'FAILED');

    if (hasFailed) {
      setAttachmentNotice('Please retry or remove the failed attachment before sending.');
      return;
    }

    if (hasInFlight) {
      pendingSendRef.current = trimmed || '__ATT_ONLY__';
      setAttachmentNotice('Waiting for attachment to finish processing…');
      return;
    }

    const readyAttachments = attachments.filter((a) => a.status === 'READY' && (a.id || a.document_id));
    if (!trimmed && readyAttachments.length === 0) return;

    setAttachmentNotice('');
    if (isListening) {
      stopListening();
    }

    const finalMessage = trimmed || (readyAttachments.length > 0
      ? `Analyze attached ${readyAttachments.map((a) => a.filename).join(', ')}`
      : '');

    const cleanAttachments = readyAttachments.map((a) => ({
      document_id: a.id || a.document_id,
      id: a.id || a.document_id,
      filename: a.filename || a.name || 'document',
      doc_type: a.doc_type,
      is_image: Boolean(a.is_image),
      workflow: a.workflow || 'chat_attachment',
    }));

    onSubmit(
      finalMessage,
      () => {
        setText('');
        setAttachments([]);
        setAttachmentNotice('');
        if (textareaRef.current) {
          textareaRef.current.style.height = 'auto';
        }
      },
      { attachments: cleanAttachments }
    );
  }, [attachments, isListening, isPending, onSubmit, stopListening, text]);

  useEffect(() => {
    const hasInFlight = attachments.some((a) => ['UPLOADING', 'EXTRACTING', 'INDEXING', 'STORING'].includes(a.status));
    const hasFailed = attachments.some((a) => a.status === 'FAILED');

    if (!pendingSendRef.current) {
      if (!hasInFlight && !hasFailed) {
        setAttachmentNotice('');
      }
      return;
    }

    if (hasInFlight) return;
    if (hasFailed) {
      pendingSendRef.current = null;
      setAttachmentNotice('Please retry or remove the failed attachment before sending.');
      return;
    }
    const queued = pendingSendRef.current;
    pendingSendRef.current = null;
    setAttachmentNotice('');
    submitWithReadyAttachments(queued === '__ATT_ONLY__' ? '' : queued);
  }, [attachments, submitWithReadyAttachments]);

  const handleSubmit = (e) => {
    if (e) e.preventDefault();
    submitWithReadyAttachments(text);
  };

  const handleKeyDown = (e) => {
    if (e.nativeEvent?.isComposing || e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  const formatSize = (bytes) => {
    if (!bytes || bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
  };

  return (
    <div className="w-full font-sans select-none space-y-1.5">
      {/* Feedback alerts if disconnected, failed, or speech error */}
      {errorFeedback ? (
        <div className="text-xs font-sans text-[var(--text-failure)] px-3 pb-0.5 flex items-center justify-between gap-2">
          {typeof errorFeedback === 'string' ? errorFeedback : (errorFeedback?.detail || errorFeedback?.message || JSON.stringify(errorFeedback))}
          {onRetry && (
            <button type="button" onClick={onRetry} className="text-[var(--text-secondary)] underline underline-offset-2">
              Retry
            </button>
          )}
        </div>
      ) : connectionState === 'OFFLINE' && !backendConnected ? (
        <div className="text-xs font-sans text-[var(--text-failure)] px-3 pb-0.5 flex items-center justify-between">
          <span>Research service not configured. No investigation or experiment has started.</span>
        </div>
      ) : null}

      {speechError && (
        <div className="text-xs font-sans text-[var(--accent-orange)] px-3 pb-0.5 flex items-center justify-between transition-opacity duration-200">
          <span>{speechError}</span>
          <button
            type="button"
            onClick={() => setSpeechError(null)}
            className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-main)] underline ml-2 font-sans cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Hidden File Picker Input */}
      <input
        type="file"
        ref={fileInputRef}
        multiple
        accept=".pdf,.docx,.txt,.md,.json,.csv,.tsv,.xlsx,.pptx,.png,.jpg,.jpeg,.webp,.gif,.py,.js,.ts,.html,.xml"
        style={{ display: 'none' }}
        onChange={handleFileSelect}
      />

      {attachmentNotice && (
        <div className="text-xs font-sans text-amber-400 px-3 pb-0.5 flex items-center justify-between gap-2" role="status">
          <span>{attachmentNotice}</span>
        </div>
      )}

      {/* Attachment Chips Bar (renders when files are attached) */}
      {attachments.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-1 bg-[var(--surface-alt)]/60 rounded-xl border border-[var(--border-subtle)] backdrop-blur-sm">
          {attachments.map((att) => (
            <div
              key={att.tempId}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium bg-[var(--surface)] border border-[var(--border-subtle)] text-[var(--text-main)] shadow-sm max-w-[280px]"
            >
              <span className="text-sm">
                {att.is_image ? '🖼️' : att.doc_type?.includes('xls') || att.doc_type === 'csv' || att.doc_type === 'tsv' ? '📊' : att.doc_type?.includes('ppt') ? '📑' : '📄'}
              </span>
              <span className="truncate max-w-[110px]" title={att.filename}>{att.filename}</span>
              <span className="text-[10px] text-[var(--text-muted)]">({formatSize(att.size)})</span>

              {att.status === 'UPLOADING' && (
                <span className="text-[10px] text-amber-500 font-semibold animate-pulse">Uploading…</span>
              )}
              {att.status === 'EXTRACTING' && (
                <span className="text-[10px] text-sky-400 font-semibold animate-pulse">Extracting…</span>
              )}
              {att.status === 'INDEXING' && (
                <span className="text-[10px] text-indigo-400 font-semibold animate-pulse">Indexing…</span>
              )}
              {att.status === 'STORING' && (
                <span className="text-[10px] text-purple-400 font-semibold animate-pulse">Storing…</span>
              )}
              {att.status === 'READY' && (
                <span className="text-[10px] text-emerald-500 font-bold" title="Ready for analysis">✓ Ready</span>
              )}
              {att.status === 'FAILED' && (
                <div className="flex items-center gap-1.5 max-w-[210px]" title={att.error}>
                  <span className="text-[10px] text-red-500 font-semibold truncate">
                    Failed{att.stage ? ` (${att.stage})` : ''}: {att.error}
                  </span>
                  {att.category !== 'unsupported_video' && att.category !== 'legacy_format' && att.category !== 'oversized_file' && (
                    <button
                      type="button"
                      onClick={() => retryAttachment(att.tempId)}
                      className="text-[10px] text-amber-400 hover:text-amber-300 underline font-semibold shrink-0 cursor-pointer"
                    >
                      Retry
                    </button>
                  )}
                </div>
              )}

              <button
                type="button"
                onClick={() => removeAttachment(att.tempId)}
                className="ml-1 text-[var(--text-muted)] hover:text-red-500 text-sm font-bold leading-none cursor-pointer"
                title="Remove attachment"
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Main Single Pill Bar Container with Drag-and-Drop */}
      <form
        onSubmit={handleSubmit}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        onClick={(e) => {
          if (e.target !== textareaRef.current && !e.target.closest('button')) {
            textareaRef.current?.focus();
          }
        }}
        className={`w-full bg-[var(--surface)] hover:bg-[var(--surface-hover)] border ${
          isDragging
            ? 'border-indigo-500 bg-indigo-50/10 ring-2 ring-indigo-500/30'
            : isListening
            ? 'border-[var(--accent-yellow)]'
            : 'border-[var(--border-subtle)] focus-within:border-[var(--focus-ring)]'
        } rounded-full px-3.5 py-2 flex items-center gap-2.5 shadow-[0_4px_20px_rgba(20,18,10,.06)] transition-all duration-300 ease-in-out min-h-[48px]`}
      >
        {/* Left "+" Icon / Attachment Trigger */}
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          className="text-[var(--text-main)] hover:text-indigo-400 text-xl font-light leading-none shrink-0 transition-colors cursor-pointer px-1"
          title="Attach files or images (PDF, DOCX, XLSX, PPTX, Images, etc.)"
          aria-label="Attach files"
        >
          +
        </button>

        {/* Input Textarea */}
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={
            placeholder ||
            (isDragging
              ? 'Drop files to attach…'
              : isListening
              ? 'Listening… Speak your question'
              : attachments.length > 0
              ? 'Ask anything about the attached files…'
              : 'Ask Atlas')
          }
          rows={1}
          disabled={isPending}
          aria-label="Research question input"
          className="flex-1 bg-transparent text-[14.5px] text-[var(--text-main)] placeholder-[var(--text-secondary)] focus:outline-none resize-none font-sans leading-[24px] min-h-[24px] py-0"
        />

        {/* Right Action Button: Stop (pending) -> Stop Listening (listening) -> Send (text/files) -> Voice (empty) */}
        <div className="flex items-center shrink-0">
          {(() => {
            const hasContent = Boolean(text.trim() || attachments.length > 0);
            if (isPending) {
              return (
                <button
                  type="button"
                  onClick={onStop}
                  aria-label="Stop response"
                  title="Stop response"
                  className="w-8 h-8 rounded-full bg-[var(--text-main)] hover:scale-105 text-[var(--accent-yellow,#FFD426)] flex items-center justify-center transition-all duration-200 shrink-0 cursor-pointer"
                >
                  <span className="w-3 h-3 rounded-sm bg-current" />
                </button>
              );
            }
            if (isListening) {
              return (
                <button
                  type="button"
                  onClick={toggleListening}
                  aria-label="Stop listening"
                  title="Stop listening"
                  className="w-8 h-8 rounded-full bg-[#F15A3A] text-white shadow-md ring-2 ring-[#F15A3A]/40 animate-pulse flex items-center justify-center transition-all duration-200 shrink-0 cursor-pointer"
                >
                  <span className="w-2.5 h-2.5 bg-white rounded-sm" />
                </button>
              );
            }
            if (hasContent) {
              return (
                <button
                  type="submit"
                  aria-label="Send question"
                  title="Send question (Enter)"
                  className="w-8 h-8 rounded-full bg-[var(--text-main)] hover:scale-105 text-[var(--accent-yellow,#FFD426)] flex items-center justify-center transition-all duration-200 shrink-0 cursor-pointer"
                >
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2.2" viewBox="0 0 16 16" aria-hidden="true">
                    <path d="M8 12.5V3.5M4 7.5L8 3.5L12 7.5" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </button>
              );
            }
            return (
              <button
                type="button"
                onClick={toggleListening}
                aria-label="Voice input"
                title="Click to speak"
                className="w-8 h-8 rounded-full bg-[var(--text-main)] hover:scale-105 text-[var(--accent-yellow,#FFD426)] flex items-center justify-center transition-all duration-200 shrink-0 cursor-pointer"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24" aria-hidden="true">
                  <line x1="5" y1="10" x2="5" y2="14" strokeLinecap="round" />
                  <line x1="9" y1="7" x2="9" y2="17" strokeLinecap="round" />
                  <line x1="13" y1="4" x2="13" y2="20" strokeLinecap="round" />
                  <line x1="17" y1="7" x2="17" y2="17" strokeLinecap="round" />
                  <line x1="21" y1="10" x2="21" y2="14" strokeLinecap="round" />
                </svg>
              </button>
            );
          })()}
        </div>
      </form>
    </div>
  );
}
