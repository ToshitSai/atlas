import React, { useState, useEffect, useRef } from "react";
import { motion } from "framer-motion";
import { uploadRagDocument } from "../api";
import { MAX_UPLOAD_FILE_BYTES, formatOversizedFileError, formatUploadError } from "../utils/uploadLimits";
import AttachmentArea from "./AttachmentArea";
import ImageLightbox from "./ImageLightbox";

var TOKENS = {
  sans: '"Inter","Segoe UI",-apple-system,system-ui,sans-serif',
  mono: '"SF Mono",ui-monospace,Menlo,monospace',
  bg: "#FAFAF9",
  side: "#F4F4F2",
  card: "#FFFFFF",
  ink: "#0D0C0A",
  ink2: "#44403B",
  ink3: "#A8A29E",
  line: "#E9E7E1",
  hoverLine: "#C4BCA9",
  yellow: "#FFD800",
  amber: "#B8890A",
  amberBright: "#FFB000",
  chip: "#FCF7DF",
  activeBorder: "#F0E2A8",
  mutedPill: "#A8A293",
};

var LOGO_TILES = [
  TOKENS.amberBright,
  TOKENS.ink,
  TOKENS.amberBright,
  TOKENS.yellow,
  TOKENS.yellow,
  TOKENS.amberBright,
];

var CLUSTER_TL = [
  TOKENS.amberBright,
  TOKENS.yellow,
  TOKENS.yellow,
  TOKENS.amberBright,
];

var CLUSTER_BR = [
  TOKENS.yellow,
  TOKENS.amberBright,
  TOKENS.yellow,
  TOKENS.ink,
  TOKENS.yellow,
  TOKENS.amberBright,
];

var PHRASES = [
  "Ask Atlas\u2026",
  "Which LoRA ranks generalize best?",
  "Find datasets for OOD evaluation\u2026",
  "Design an experiment for me\u2026",
];

var MODE_OPTIONS = [
  { id: "auto", label: "Auto" },
  { id: "thinking", label: "Thinking" },
  { id: "fast", label: "Fast" },
];

var MODEL_OPTIONS = [
  { id: "Atlas Research (Gen-4 Local)", label: "Atlas Research", tag: "Gen-4" },
  { id: "Atlas Large", label: "Atlas Large", tag: "Frontier" },
  { id: "Atlas Balanced", label: "Atlas Balanced", tag: "Frontier" },
  { id: "Atlas Fast", label: "Atlas Fast", tag: "Frontier" },
];

var GREETING_SETS = {
  morning: [
    "Good morning. What should we investigate?",
    "Morning. What should we explore today?",
    "Good morning. What's on your research agenda?",
  ],
  afternoon: [
    "Good afternoon. What should we investigate?",
    "Good afternoon. What problem shall we solve?",
    "Afternoon. Ready to launch an investigation?",
  ],
  evening: [
    "Good evening. What should we investigate?",
    "Good evening. What topic shall we explore?",
    "Evening. Ready for tonight's research?",
  ],
  night: [
    "Working late? What should we investigate?",
    "Good night. What shall we analyze?",
    "Late night session. What are we exploring?",
  ],
};

function getGreetingBand(h) {
  if (h >= 5 && h < 12) return "morning";
  if (h >= 12 && h < 17) return "afternoon";
  if (h >= 17 && h < 22) return "evening";
  return "night";
}

function pickTimeGreeting(band) {
  var list = GREETING_SETS[band] || GREETING_SETS.afternoon;
  return list[Math.floor(Math.random() * list.length)].split(" ");
}

function IconArrowUp(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M8 13.5V3M4 7l4-4 4 4" stroke={color} strokeWidth="1.7" strokeLinecap="square" strokeLinejoin="miter" />
    </svg>
  );
}

function IconChevronDown(props) {
  var size = props.size || 12;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M4 6l4 4 4-4" stroke={color} strokeWidth="1.5" strokeLinecap="square" strokeLinejoin="miter" />
    </svg>
  );
}

function IconPlus(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M8 2.5v11M2.5 8h11" stroke={color} strokeWidth="1.6" strokeLinecap="square" />
    </svg>
  );
}

function IconVoiceWave(props) {
  var size = props.size || 16;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" style={props.style}>
      <line x1="5" y1="10" x2="5" y2="14" stroke={color} strokeWidth="2.2" strokeLinecap="round" />
      <line x1="9" y1="7" x2="9" y2="17" stroke={color} strokeWidth="2.2" strokeLinecap="round" />
      <line x1="13" y1="4" x2="13" y2="20" stroke={color} strokeWidth="2.2" strokeLinecap="round" />
      <line x1="17" y1="7" x2="17" y2="17" stroke={color} strokeWidth="2.2" strokeLinecap="round" />
      <line x1="21" y1="10" x2="21" y2="14" stroke={color} strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

function IconMicroscope(props) {
  var size = props.size || 13;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M6.5 2.5h3v5h-3z" stroke={color} strokeWidth="1.4" />
      <path d="M8 7.5v2M5 13.5h6M10.5 5.5a3.5 3.5 0 0 1 0 7H8" stroke={color} strokeWidth="1.4" strokeLinecap="square" />
    </svg>
  );
}

export default function AtlasHomeScreen(props) {
  var safeProps = props || {};
  var currentUser = safeProps.currentUser || null;
  var propSelectedModel = safeProps.selectedModel;
  var onSelectModel = safeProps.onSelectModel;
  var onLogIn = safeProps.onLogIn;
  var onSignUp = safeProps.onSignUp;
  var onSubmitQuery = safeProps.onSubmitQuery;
  var onOpenMobileMenu = safeProps.onOpenMobileMenu;

  var queryState = useState(function () {
    try {
      var rawDraft = sessionStorage.getItem("atlas_draft_prompt");
      if (rawDraft) {
        var parsed = JSON.parse(rawDraft);
        if (parsed && typeof parsed.text === "string") return parsed.text;
      }
    } catch (e) {}
    return "";
  });
  var query = queryState[0];
  var setQuery = queryState[1];
  var textareaRef = useRef(null);
  var fileInputRef = useRef(null);
  var attachmentsState = useState([]);
  var attachments = attachmentsState[0];
  var setAttachments = attachmentsState[1];
  var previewImageState = useState(null);
  var previewImage = previewImageState[0];
  var setPreviewImage = previewImageState[1];
  var attachmentNoticeState = useState("");
  var attachmentNotice = attachmentNoticeState[0];
  var setAttachmentNotice = attachmentNoticeState[1];
  var pendingSendRef = useRef(null);
  var listeningState = useState(false);
  var isListening = listeningState[0];
  var setIsListening = listeningState[1];
  var speechErrorState = useState("");
  var speechError = speechErrorState[0];
  var setSpeechError = speechErrorState[1];
  var recognitionRef = useRef(null);
  var baseVoiceTextRef = useRef("");

  useEffect(function () {
    return function () {
      if (recognitionRef.current) {
        try { recognitionRef.current.abort(); } catch (e) {}
        recognitionRef.current = null;
      }
    };
  }, []);

  function stopListening() {
    if (recognitionRef.current) {
      try { recognitionRef.current.stop(); } catch (e) {
        try { recognitionRef.current.abort(); } catch (err) {}
      }
      recognitionRef.current = null;
    }
    setIsListening(false);
  }

  function toggleListening(e) {
    if (e && typeof e.preventDefault === "function") e.preventDefault();
    setSpeechError("");
    var SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setSpeechError("Voice input is not supported in this browser.");
      return;
    }
    if (isListening) {
      stopListening();
      return;
    }
    try {
      var recog = new SpeechRecognition();
      recog.continuous = true;
      recog.interimResults = true;
      recog.lang = "en-US";
      baseVoiceTextRef.current = query ? (query.endsWith(" ") ? query : query + " ") : "";

      recog.onstart = function () {
        setIsListening(true);
        setSpeechError("");
      };
      recog.onresult = function (event) {
        var interim = "";
        var finalTxt = "";
        for (var i = event.resultIndex; i < event.results.length; i++) {
          if (event.results[i].isFinal) {
            finalTxt += event.results[i][0].transcript;
          } else {
            interim += event.results[i][0].transcript;
          }
        }
        if (finalTxt) {
          baseVoiceTextRef.current += finalTxt + " ";
        }
        setQuery(baseVoiceTextRef.current + interim);
      };
      recog.onerror = function (event) {
        if (event.error === "not-allowed") {
          setSpeechError("Microphone permission denied. Please allow microphone access.");
        } else if (event.error !== "no-speech") {
          setSpeechError("Voice input error (" + event.error + ").");
        }
        stopListening();
      };
      recog.onend = function () {
        setIsListening(false);
        recognitionRef.current = null;
      };
      recognitionRef.current = recog;
      recog.start();
      if (textareaRef.current) textareaRef.current.focus();
    } catch (err) {
      setIsListening(false);
      recognitionRef.current = null;
      setSpeechError("Could not start voice input. Please try again.");
    }
  }

  useEffect(function () {
    if (!pendingSendRef.current) return;
    var hasInFlight = attachments.some(function (a) {
      return a.status === "UPLOADING" || a.status === "EXTRACTING" || a.status === "INDEXING" || a.status === "STORING";
    });
    if (hasInFlight) return;
    var hasFailed = attachments.some(function (a) { return a.status === "FAILED"; });
    if (hasFailed) {
      pendingSendRef.current = null;
      setAttachmentNotice("Please retry or remove the failed attachment before sending.");
      return;
    }
    var queued = pendingSendRef.current;
    pendingSendRef.current = null;
    setAttachmentNotice("");
    handleSend(null, queued);
  }, [attachments]);

  async function processFiles(files) {
    setAttachmentNotice("");
    var fileList = Array.from(files || []);
    for (var i = 0; i < fileList.length; i++) {
      (async function (file) {
        var tempId = "att-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
        var isImg = file.type && file.type.startsWith("image/");
        var ext = (file.name.split(".").pop() || "").toLowerCase();
        var supportedExts = ["pdf","docx","txt","md","markdown","csv","tsv","xlsx","json","html","htm","xml","pptx","py","js","ts","jsx","tsx","java","c","cpp","rs","go","sql","sh","yaml","yml","png","jpg","jpeg","webp","gif"];
        if (supportedExts.indexOf(ext) === -1) {
          setAttachments(function (prev) {
            return prev.concat([{
              tempId: tempId,
              rawFile: file,
              filename: file.name,
              size: file.size,
              doc_type: ext || "file",
              is_image: Boolean(isImg),
              previewUrl: null,
              status: "FAILED",
              stage: "uploading",
              category: "unsupported_format",
              error: "Unsupported format (." + (ext || "unknown") + ").",
            }]);
          });
          return;
        }
        if (file.size > MAX_UPLOAD_FILE_BYTES) {
          setAttachments(function (prev) {
            return prev.concat([{
              tempId: tempId,
              rawFile: file,
              filename: file.name,
              size: file.size,
              doc_type: ext || "file",
              is_image: Boolean(isImg),
              previewUrl: null,
              status: "FAILED",
              stage: "uploading",
              category: "oversized_file",
              error: formatOversizedFileError(file.size),
            }]);
          });
          return;
        }
        var previewUrl = isImg ? URL.createObjectURL(file) : null;
        setAttachments(function (prev) {
          return prev.concat([{
            tempId: tempId,
            rawFile: file,
            filename: file.name,
            size: file.size,
            doc_type: isImg ? "image" : (file.name.split(".").pop() || "").toLowerCase(),
            is_image: Boolean(isImg),
            previewUrl: previewUrl,
            status: "UPLOADING",
            stage: "uploading",
            error: null,
          }]);
        });
        try {
          var res = await uploadRagDocument(file, "chat_attachment");
          setAttachments(function (prev) {
            return prev.map(function (a) {
              if (a.tempId !== tempId) return a;
              return Object.assign({}, a, {
                id: res.id,
                status: "READY",
                stage: "ready",
                chunks: res.chunks,
                is_image: res.is_image,
                ocr_text: res.ocr_text,
                visual_description: res.visual_description,
                image_type: res.image_type,
              });
            });
          });
        } catch (err) {
          setAttachments(function (prev) {
            return prev.map(function (a) {
              if (a.tempId !== tempId) return a;
              return Object.assign({}, a, {
                status: "FAILED",
                stage: (err && err.stage) || "uploading",
                category: (err && err.category) || "upload_error",
                error: formatUploadError(err, "Upload failed"),
              });
            });
          });
        }
      })(fileList[i]);
    }
  }

  function removeAttachment(tempId) {
    setAttachments(function (prev) { return prev.filter(function (a) { return a.tempId !== tempId; }); });
  }

  function retryAttachment(tempId) {
    var att = attachments.find(function (a) { return a.tempId === tempId; });
    if (!att || !att.rawFile) return;
    removeAttachment(tempId);
    processFiles([att.rawFile]);
  }

  useEffect(function () {
    try {
      if (String(query || "").trim()) {
        sessionStorage.setItem("atlas_draft_prompt", JSON.stringify({
          text: query,
          mode: selectedMode,
          model: selectedModel,
        }));
      } else {
        sessionStorage.removeItem("atlas_draft_prompt");
      }
    } catch (e) {}
  }, [query, selectedMode, selectedModel]);

  useEffect(function () {
    try {
      if (sessionStorage.getItem("atlas_restore_focus") === "1") {
        sessionStorage.removeItem("atlas_restore_focus");
        if (textareaRef.current) textareaRef.current.focus();
      }
    } catch (e) {}
  }, []);

  var inputHeightState = useState(24);
  var inputHeight = inputHeightState[0];
  var setInputHeight = inputHeightState[1];

  var modeState = useState(function () {
    try {
      var saved = localStorage.getItem("atlas-mode");
      if (saved === "auto" || saved === "thinking" || saved === "fast") return saved;
    } catch (e) {}
    return "auto";
  });
  var selectedMode = modeState[0];
  var setSelectedMode = function (nextMode) {
    modeState[1](nextMode);
    try { localStorage.setItem("atlas-mode", nextMode); } catch (e) {}
  };

  useEffect(function () {
    function handleOutsideClick(e) {
      if (e.target && typeof e.target.closest === "function" && e.target.closest("[data-atlas-dropdown]")) {
        return;
      }
      setModeMenuOpen(false);
      setModelMenuOpen(false);
    }
    function handleEscape(e) {
      if (e.key === "Escape") {
        setModeMenuOpen(false);
        setModelMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleEscape);
    return function () {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  var modeMenuState = useState(false);
  var modeMenuOpen = modeMenuState[0];
  var setModeMenuOpen = modeMenuState[1];

  var modelState = useState(propSelectedModel || "Atlas Research (Gen-4 Local)");
  var localSelectedModel = modelState[0];
  var setLocalSelectedModel = modelState[1];
  var selectedModel = propSelectedModel || localSelectedModel;
  function setSelectedModel(nextModel) {
    setLocalSelectedModel(nextModel);
    if (typeof onSelectModel === "function") {
      onSelectModel(nextModel);
    }
  }

  var modelMenuState = useState(false);
  var modelMenuOpen = modelMenuState[0];
  var setModelMenuOpen = modelMenuState[1];

  var greetingBandState = useState(function () {
    return getGreetingBand(new Date().getHours());
  });
  var greetingBand = greetingBandState[0];
  var setGreetingBand = greetingBandState[1];

  var greetingWordsState = useState(function () {
    return pickTimeGreeting(getGreetingBand(new Date().getHours()));
  });
  var greetingWords = greetingWordsState[0];
  var setGreetingWords = greetingWordsState[1];

  useEffect(function () {
    var intervalId = setInterval(function () {
      var nextBand = getGreetingBand(new Date().getHours());
      if (nextBand !== greetingBand) {
        setGreetingBand(nextBand);
        setGreetingWords(pickTimeGreeting(nextBand));
      }
    }, 60000);
    return function () {
      clearInterval(intervalId);
    };
  }, [greetingBand]);
  var phraseIdxState = useState(0);
  var phraseIdx = phraseIdxState[0];
  var setPhraseIdx = phraseIdxState[1];

  var charIdxState = useState(0);
  var charIdx = charIdxState[0];
  var setCharIdx = charIdxState[1];

  var deletingState = useState(false);
  var isDeleting = deletingState[0];
  var setIsDeleting = deletingState[1];

  useEffect(function () {
    if (query) return undefined;
    var currentPhrase = PHRASES[phraseIdx] || PHRASES[0];
    var timerId;

    if (!isDeleting && charIdx < currentPhrase.length) {
      timerId = setTimeout(function () {
        setCharIdx(charIdx + 1);
      }, 65);
    } else if (!isDeleting && charIdx === currentPhrase.length) {
      timerId = setTimeout(function () {
        setIsDeleting(true);
      }, 1600);
    } else if (isDeleting && charIdx > 0) {
      timerId = setTimeout(function () {
        setCharIdx(charIdx - 1);
      }, 28);
    } else {
      timerId = setTimeout(function () {
        setIsDeleting(false);
        setPhraseIdx((phraseIdx + 1) % PHRASES.length);
      }, 350);
    }

    return function () {
      if (timerId) clearTimeout(timerId);
    };
  }, [query, phraseIdx, charIdx, isDeleting]);

  function handleTextareaChange(e) {
    var el = e.currentTarget;
    setQuery(el.value);
    el.style.height = "24px";
    var nextHeight = Math.min(Math.max(el.scrollHeight, 24), 180);
    el.style.height = nextHeight + "px";
    setInputHeight(nextHeight);
  }

  function handleSend(e, overridePrompt) {
    if (e && typeof e.preventDefault === "function") {
      e.preventDefault();
    }
    var trimmed = String(overridePrompt != null ? overridePrompt : (query || "")).trim();
    var hasInFlight = attachments.some(function (a) {
      return a.status === "UPLOADING" || a.status === "EXTRACTING" || a.status === "INDEXING" || a.status === "STORING";
    });
    var hasFailed = attachments.some(function (a) { return a.status === "FAILED"; });
    if (hasFailed) {
      setAttachmentNotice("Please retry or remove the failed attachment before sending.");
      return;
    }
    if (hasInFlight) {
      pendingSendRef.current = trimmed || "__ATT_ONLY__";
      setAttachmentNotice("Waiting for attachment to finish processing…");
      return;
    }
    var readyAttachments = attachments.filter(function (a) { return a.status === "READY"; });
    if (!trimmed && readyAttachments.length === 0) {
      if (!currentUser && typeof onLogIn === "function") {
        onLogIn();
      } else if (textareaRef.current) {
        textareaRef.current.focus();
      }
      return;
    }
    var effectivePrompt = trimmed === "__ATT_ONLY__" ? "" : trimmed;
    var finalPrompt = effectivePrompt || ("Analyze attached " + readyAttachments.map(function (a) { return a.filename; }).join(", "));
    var cleanAttachments = readyAttachments.map(function (a) {
      return {
        document_id: a.id || a.document_id,
        id: a.id || a.document_id,
        filename: a.filename || a.name || "document",
        doc_type: a.doc_type,
        is_image: Boolean(a.is_image),
        workflow: a.workflow || "chat_attachment",
      };
    });
    if (isListening) {
      stopListening();
    }
    if (typeof onSubmitQuery === "function") {
      onSubmitQuery(
        finalPrompt,
        function () {
          if (currentUser) {
            try { sessionStorage.removeItem("atlas_draft_prompt"); } catch (err) {}
            setAttachments([]);
            setAttachmentNotice("");
          }
        },
        {
          deepResearch: selectedMode === "thinking",
          mode: selectedMode,
          model: selectedModel,
          attachments: cleanAttachments,
        }
      );
    } else if (typeof onLogIn === "function") {
      onLogIn();
    }
  }

  var typedPlaceholder = (PHRASES[phraseIdx] || "").slice(0, charIdx);
  var currentModeObj = MODE_OPTIONS.find(function (m) { return m.id === selectedMode; }) || MODE_OPTIONS[1];
  var currentModelObj = MODEL_OPTIONS.find(function (m) { return m.id === selectedModel; }) || MODEL_OPTIONS[0];
  var isMultiline = inputHeight > 32;

  return (
    <div
      style={{
        height: "100%",
        minHeight: "100vh",
        width: "100%",
        display: "flex",
        flexDirection: "column",
        position: "relative",
        overflow: "hidden",
        backgroundColor: TOKENS.bg,
        color: TOKENS.ink,
        fontFamily: TOKENS.sans,
        boxSizing: "border-box",
      }}
    >
      {/* AMBIENT LAYER */}
      <div
        aria-hidden="true"
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
        }}
      >
        <motion.div
          animate={{ y: [0, -24, 0], rotate: [0, 14, 0] }}
          transition={{ duration: 16, repeat: Infinity, ease: "easeInOut" }}
          style={{
            position: "absolute",
            top: 88,
            left: 58,
            opacity: 0.15,
            display: "grid",
            gridTemplateColumns: "repeat(2, 8px)",
            gap: 4,
          }}
        >
          {CLUSTER_TL.map(function (c, i) {
            return (
              <div
                key={i}
                style={{
                  width: 8,
                  height: 8,
                  backgroundColor: c,
                  borderRadius: 1,
                }}
              />
            );
          })}
        </motion.div>

        <motion.div
          animate={{ y: [0, 20, 0], rotate: [0, 360] }}
          transition={{
            y: { duration: 20, repeat: Infinity, ease: "easeInOut" },
            rotate: { duration: 70, repeat: Infinity, ease: "linear" },
          }}
          style={{
            position: "absolute",
            bottom: 72,
            right: 64,
            opacity: 0.1,
            display: "grid",
            gridTemplateColumns: "repeat(3, 6px)",
            gap: 3,
          }}
        >
          {CLUSTER_BR.map(function (c, i) {
            return (
              <div
                key={i}
                style={{
                  width: 6,
                  height: 6,
                  backgroundColor: c,
                  borderRadius: 1,
                }}
              />
            );
          })}
        </motion.div>
      </div>

      {/* HEADER */}
      <header
        style={{
          padding: "18px 26px",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          position: "relative",
          zIndex: 2,
        }}
      >
        <div style={{ position: "relative", display: "flex", alignItems: "center", gap: 8 }}>
          <div data-atlas-dropdown="true" style={{ position: "relative" }}>
            <motion.button
              type="button"
              whileHover={{ y: -1, backgroundColor: "rgba(0,0,0,0.035)" }}
              onClick={function () {
                setModelMenuOpen(!modelMenuOpen);
                setModeMenuOpen(false);
              }}
            style={{
              border: "none",
              background: "transparent",
              borderRadius: 12,
              padding: "8px 12px",
              display: "inline-flex",
              alignItems: "center",
              gap: 10,
              cursor: "pointer",
              fontFamily: TOKENS.sans,
            }}
          >
            <span
              style={{
                fontSize: 15.5,
                fontWeight: 700,
                color: TOKENS.ink,
                letterSpacing: "-0.01em",
              }}
            >
              {currentModelObj.label}
            </span>
            <span
              style={{
                fontFamily: TOKENS.mono,
                fontSize: 10,
                color: TOKENS.ink3,
              }}
            >
              {currentModelObj.tag}
            </span>
            <IconChevronDown size={12} color={TOKENS.ink3} />
          </motion.button>

          {modelMenuOpen && (
            <div
              role="listbox"
              aria-label="Select AI Model"
              style={{
                position: "absolute",
                top: "100%",
                left: 0,
                marginTop: 6,
                width: 240,
                backgroundColor: TOKENS.card,
                border: "1px solid " + TOKENS.line,
                borderRadius: 16,
                padding: 6,
                boxShadow: "0 12px 30px rgba(20,18,10,0.1)",
                zIndex: 20,
              }}
            >
              {MODEL_OPTIONS.map(function (opt) {
                var active = opt.id === selectedModel;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    role="option"
                    aria-selected={active}
                    onClick={function () {
                      setSelectedModel(opt.id);
                      setModelMenuOpen(false);
                    }}
                    style={{
                      width: "100%",
                      border: "none",
                      borderRadius: 10,
                      padding: "9px 12px",
                      backgroundColor: active ? TOKENS.side : "transparent",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      cursor: "pointer",
                      fontFamily: TOKENS.sans,
                      fontSize: 13,
                      fontWeight: active ? 600 : 500,
                      color: TOKENS.ink,
                      textAlign: "left",
                    }}
                  >
                    <span>{opt.label}</span>
                    <span
                      style={{
                        fontFamily: TOKENS.mono,
                        fontSize: 10,
                        color: TOKENS.ink3,
                      }}
                    >
                      {opt.tag}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
          </div>
        </div>

        {!currentUser && (
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <motion.button
              type="button"
              whileHover={{ y: -1 }}
              whileTap={{ scale: 0.97 }}
              onClick={function () {
                if (typeof onLogIn === "function") onLogIn();
              }}
              style={{
                backgroundColor: TOKENS.ink,
                color: TOKENS.yellow,
                fontSize: 13,
                fontWeight: 600,
                borderRadius: 999,
                padding: "9px 20px",
                border: "none",
                cursor: "pointer",
                fontFamily: TOKENS.sans,
              }}
            >
              Log in
            </motion.button>
            <motion.button
              type="button"
              whileHover={{ y: -1, backgroundColor: TOKENS.card }}
              whileTap={{ scale: 0.97 }}
              onClick={function () {
                if (typeof onSignUp === "function") onSignUp();
              }}
              style={{
                backgroundColor: "transparent",
                border: "1px solid " + TOKENS.line,
                color: TOKENS.ink,
                fontSize: 13,
                fontWeight: 500,
                borderRadius: 999,
                padding: "9px 20px",
                cursor: "pointer",
                fontFamily: TOKENS.sans,
              }}
            >
              Sign up
            </motion.button>
          </div>
        )}
      </header>

      {/* CENTER */}
      <main
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          padding: "0 20px 48px",
          position: "relative",
          zIndex: 1,
        }}
      >
        {/* 1) Greeting */}
        <h1
          style={{
            margin: 0,
            fontSize: 34,
            fontWeight: 700,
            letterSpacing: "-0.02em",
            textAlign: "center",
            color: TOKENS.ink,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            flexWrap: "wrap",
          }}
        >
          {greetingWords.map(function (word, i) {
            return (
              <motion.span
                key={word + "-" + i}
                initial={{ opacity: 0, y: 16, filter: "blur(5px)" }}
                animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                transition={{
                  type: "spring",
                  stiffness: 140,
                  damping: 18,
                  delay: 0.15 + i * 0.14,
                }}
                style={{
                  display: "inline-block",
                  marginRight: 12,
                }}
              >
                {word}
              </motion.span>
            );
          })}
          <motion.span
            aria-hidden="true"
            animate={{ scale: [1, 1.35, 1], opacity: [1, 0.6, 1] }}
            transition={{ duration: 2.2, repeat: Infinity, ease: "easeInOut" }}
            style={{
              width: 9,
              height: 9,
              borderRadius: 2,
              backgroundColor: TOKENS.yellow,
              display: "inline-block",
            }}
          />
        </h1>

        {/* 2) Auto-growing Search Bar Container */}
        <motion.div
          initial={{ opacity: 0, y: 22 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{
            type: "spring",
            stiffness: 90,
            damping: 16,
            delay: 0.45,
          }}
          style={{
            marginTop: 38,
            width: "100%",
            maxWidth: 600,
            position: "relative",
          }}
        >
          <input
            type="file"
            ref={fileInputRef}
            multiple
            accept=".pdf,.docx,.txt,.md,.json,.csv,.tsv,.xlsx,.pptx,.png,.jpg,.jpeg,.webp,.gif,.py,.js,.ts,.html,.xml"
            style={{ display: "none" }}
            onChange={function (e) {
              if (e.target.files && e.target.files.length > 0) {
                processFiles(e.target.files);
              }
              e.target.value = "";
            }}
          />
          <form
            onSubmit={handleSend}
            onMouseEnter={function (e) {
              e.currentTarget.style.borderColor = TOKENS.hoverLine;
            }}
            onMouseLeave={function (e) {
              e.currentTarget.style.borderColor = TOKENS.line;
            }}
            style={{
              display: "flex",
              flexDirection: "column",
              gap: attachments.length > 0 ? 6 : 0,
              backgroundColor: TOKENS.card,
              border: "1px solid " + TOKENS.line,
              borderRadius: (isMultiline || attachments.length > 0) ? 24 : 999,
              padding: (isMultiline || attachments.length > 0) ? "12px 10px 10px 14px" : "8px 8px 8px 14px",
              boxShadow: "0 10px 34px rgba(20,18,10,0.07)",
              transition: "border-color 180ms ease, border-radius 180ms ease",
              boxSizing: "border-box",
            }}
          >
            {attachments.length > 0 && (
              <div style={{ width: "100%", paddingRight: 4 }}>
                <AttachmentArea
                  compact
                  attachments={attachments}
                  onRemove={removeAttachment}
                  onRetry={retryAttachment}
                  onImageClick={setPreviewImage}
                />
                {attachmentNotice && (
                  <div style={{ fontSize: 12, color: TOKENS.amber, paddingTop: 2 }}>
                    {attachmentNotice}
                  </div>
                )}
              </div>
            )}
            <div
              style={{
                display: "flex",
                alignItems: isMultiline ? "flex-end" : "center",
                width: "100%",
              }}
            >
            {/* a) "+" button */}
            <motion.button
              type="button"
              aria-label="Add context"
              whileHover={{ rotate: 90, scale: 1.08 }}
              whileTap={{ scale: 0.92 }}
              transition={{ type: "spring", stiffness: 360, damping: 20 }}
              onClick={function () {
                if (fileInputRef.current) {
                  fileInputRef.current.click();
                } else if (!currentUser && typeof onLogIn === "function") {
                  onLogIn();
                }
              }}
              style={{
                width: 28,
                height: 28,
                border: "none",
                background: "transparent",
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                cursor: "pointer",
                color: TOKENS.ink2,
                flexShrink: 0,
                marginBottom: isMultiline ? 4 : 0,
              }}
            >
              <IconPlus size={15} color={TOKENS.ink2} />
            </motion.button>

            {/* b) Auto-growing textarea with live typewriter placeholder */}
            <div
              style={{
                flex: 1,
                position: "relative",
                padding: "0 12px",
                minHeight: 24,
                display: "flex",
                alignItems: "center",
                minWidth: 0,
              }}
            >
              {!query && (
                <div
                  aria-hidden="true"
                  style={{
                    position: "absolute",
                    left: 12,
                    right: 12,
                    top: 0,
                    display: "flex",
                    alignItems: "center",
                    fontSize: 14.5,
                    color: TOKENS.ink3,
                    pointerEvents: "none",
                    whiteSpace: "nowrap",
                    overflow: "hidden",
                    height: 24,
                  }}
                >
                  <span>{typedPlaceholder}</span>
                  <motion.span
                    animate={{ opacity: [1, 0.15, 1] }}
                    transition={{ duration: 1, repeat: Infinity, ease: "easeInOut" }}
                    style={{
                      color: TOKENS.amber,
                      marginLeft: 1,
                      fontSize: 14,
                      lineHeight: 1,
                    }}
                  >
                    {"\u258d"}
                  </motion.span>
                </div>
              )}
              <textarea
                ref={textareaRef}
                rows={1}
                aria-label="Ask Atlas"
                value={query}
                onChange={handleTextareaChange}
                onKeyDown={function (e) {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSend(e);
                  }
                }}
                style={{
                  width: "100%",
                  border: "none",
                  outline: "none",
                  background: "transparent",
                  fontSize: 14.5,
                  color: TOKENS.ink,
                  fontFamily: TOKENS.sans,
                  lineHeight: "24px",
                  height: inputHeight,
                  maxHeight: 180,
                  resize: "none",
                  overflowY: inputHeight >= 180 ? "auto" : "hidden",
                  padding: 0,
                  margin: 0,
                }}
              />
            </div>

            {/* c) Mode Selector pill (Auto / Thinking / Fast) */}
            <div data-atlas-dropdown="true" style={{ position: "relative", flexShrink: 0, marginBottom: isMultiline ? 2 : 0 }}>
              <button
                type="button"
                aria-haspopup="listbox"
                aria-expanded={modeMenuOpen}
                onClick={function () {
                  setModeMenuOpen(!modeMenuOpen);
                  setModelMenuOpen(false);
                }}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  padding: "6px 10px",
                  borderRadius: 999,
                  backgroundColor: "transparent",
                  border: "1px solid transparent",
                  color: selectedMode === "thinking" ? TOKENS.ink : TOKENS.ink2,
                  fontSize: 12.5,
                  fontWeight: 500,
                  cursor: "pointer",
                  transition: "all 0.25s ease",
                  fontFamily: TOKENS.sans,
                }}
              >
                <IconMicroscope
                  size={13}
                  color={selectedMode === "thinking" ? TOKENS.amber : TOKENS.ink2}
                />
                <span>{currentModeObj.label}</span>
                <IconChevronDown size={11} color={TOKENS.ink2} />
              </button>

              {modeMenuOpen && (
                <div
                  role="listbox"
                  aria-label="Response mode"
                  style={{
                    position: "absolute",
                    bottom: "100%",
                    right: 0,
                    marginBottom: 8,
                    width: 170,
                    backgroundColor: TOKENS.card,
                    border: "1px solid " + TOKENS.line,
                    borderRadius: 16,
                    padding: 6,
                    boxShadow: "0 12px 30px rgba(20,18,10,0.1)",
                    zIndex: 30,
                  }}
                >
                  {MODE_OPTIONS.map(function (opt) {
                    var active = opt.id === selectedMode;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        role="option"
                        aria-selected={active}
                        onClick={function () {
                          setSelectedMode(opt.id);
                          setModeMenuOpen(false);
                        }}
                        style={{
                          width: "100%",
                          border: "none",
                          borderRadius: 10,
                          padding: "9px 12px",
                          backgroundColor: active ? TOKENS.side : "transparent",
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          cursor: "pointer",
                          fontFamily: TOKENS.sans,
                          fontSize: 13.5,
                          fontWeight: active ? 600 : 400,
                          color: TOKENS.ink,
                          textAlign: "left",
                        }}
                      >
                        <span>{opt.label}</span>
                        {active && (
                          <span style={{ fontSize: 12, color: TOKENS.ink }}>{"\u2713"}</span>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {/* d) Qwen-style Voice (when empty) -> Send (when typing/attached) button */}
            {(function () {
              var hasDraftOrAttachment = Boolean((query && query.trim()) || attachments.length > 0);
              var showSend = hasDraftOrAttachment && !isListening;
              return (
                <motion.button
                  type={showSend ? "submit" : "button"}
                  onClick={showSend ? undefined : toggleListening}
                  aria-label={isListening ? "Stop voice input" : (showSend ? "Send" : "Voice input")}
                  title={isListening ? "Stop listening" : (showSend ? "Send (Enter)" : "Click to speak")}
                  whileHover={{ scale: 1.08 }}
                  whileTap={{ scale: 0.92 }}
                  style={{
                    width: 36,
                    height: 36,
                    borderRadius: "50%",
                    backgroundColor: isListening ? "#F15A3A" : TOKENS.ink,
                    border: "none",
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    cursor: "pointer",
                    marginLeft: 6,
                    flexShrink: 0,
                    boxShadow: isListening ? "0 0 0 4px rgba(241,90,58,0.22)" : "none",
                  }}
                >
                  {isListening ? (
                    <span style={{ width: 11, height: 11, borderRadius: 2, backgroundColor: "#FFFFFF", display: "block" }} />
                  ) : showSend ? (
                    <IconArrowUp size={15} color={TOKENS.yellow} />
                  ) : (
                    <IconVoiceWave size={16} color={TOKENS.yellow} />
                  )}
                </motion.button>
              );
            })()}
            </div>
          </form>
          {speechError && (
            <div style={{ marginTop: 8, padding: "0 12px", fontSize: 12, color: TOKENS.amber, display: "flex", alignItems: "center", justifyContent: "space-between", fontFamily: TOKENS.sans }}>
              <span>{speechError}</span>
              <button
                type="button"
                onClick={function () { setSpeechError(""); }}
                style={{ background: "none", border: "none", color: TOKENS.ink2, textDecoration: "underline", cursor: "pointer", fontSize: 12 }}
              >
                Dismiss
              </button>
            </div>
          )}
        </motion.div>
      </main>
      <ImageLightbox image={previewImage} onClose={function () { setPreviewImage(null); }} />
    </div>
  );
}
