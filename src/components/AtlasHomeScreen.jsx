import React, { useState, useEffect } from "react";
import { motion } from "framer-motion";

var TOKENS = {
  sans: '"Inter","Segoe UI",-apple-system,system-ui,sans-serif',
  mono: '"SF Mono",ui-monospace,Menlo,monospace',
  bg: "#FAFAF9",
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

function getGreetingWords() {
  var h = new Date().getHours();
  if (h < 12) return ["Good", "morning."];
  if (h < 17) return ["Good", "afternoon."];
  return ["Good", "evening."];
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
  var onLogIn = safeProps.onLogIn;
  var onSignUp = safeProps.onSignUp;
  var onSubmitQuery = safeProps.onSubmitQuery;

  var queryState = useState("");
  var query = queryState[0];
  var setQuery = queryState[1];

  var deepState = useState(false);
  var deepResearch = deepState[0];
  var setDeepResearch = deepState[1];

  var phraseIdxState = useState(0);
  var phraseIdx = phraseIdxState[0];
  var setPhraseIdx = phraseIdxState[1];

  var charIdxState = useState(0);
  var charIdx = charIdxState[0];
  var setCharIdx = charIdxState[1];

  var deletingState = useState(false);
  var isDeleting = deletingState[0];
  var setIsDeleting = deletingState[1];

  var infoBannerState = useState("");
  var infoBanner = infoBannerState[0];
  var setInfoBanner = infoBannerState[1];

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

  function handleSend(e) {
    if (e && typeof e.preventDefault === "function") {
      e.preventDefault();
    }
    var trimmed = String(query || "").trim();
    if (!trimmed) {
      if (typeof onLogIn === "function") {
        onLogIn();
      }
      return;
    }
    if (typeof onSubmitQuery === "function") {
      onSubmitQuery(trimmed, { deepResearch: deepResearch });
    } else if (typeof onLogIn === "function") {
      onLogIn();
    }
  }

  var greetingWords = getGreetingWords();
  var typedPlaceholder = (PHRASES[phraseIdx] || "").slice(0, charIdx);

  return (
    <div
      style={{
        height: "100vh",
        width: "100vw",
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
          zIndex: 1,
        }}
      >
        <motion.button
          type="button"
          whileHover={{ y: -1, backgroundColor: "rgba(0,0,0,0.035)" }}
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
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(3, 9px)",
              gap: 3,
            }}
          >
            {LOGO_TILES.map(function (tileColor, i) {
              return (
                <div key={i} style={{ width: 9, height: 9 }}>
                  <motion.div
                    animate={{
                      scale: [1, 0.72, 1],
                      opacity: [1, 0.5, 1],
                    }}
                    transition={{
                      duration: 2.6,
                      repeat: Infinity,
                      ease: "easeInOut",
                      delay: i * 0.35,
                    }}
                    style={{
                      width: 9,
                      height: 9,
                      backgroundColor: tileColor,
                      borderRadius: 1,
                    }}
                  />
                </div>
              );
            })}
          </div>
          <span
            style={{
              fontSize: 15.5,
              fontWeight: 700,
              color: TOKENS.ink,
              letterSpacing: "-0.01em",
            }}
          >
            Atlas Research
          </span>
          <span
            style={{
              fontFamily: TOKENS.mono,
              fontSize: 10,
              color: TOKENS.ink3,
            }}
          >
            Gen-4
          </span>
          <IconChevronDown size={12} color={TOKENS.ink3} />
        </motion.button>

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

        {/* 2) Search Bar Container */}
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
            maxWidth: 560,
          }}
        >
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
              alignItems: "center",
              backgroundColor: TOKENS.card,
              border: "1px solid " + TOKENS.line,
              borderRadius: 999,
              padding: "8px 8px 8px 14px",
              boxShadow: "0 10px 34px rgba(20,18,10,0.07)",
              transition: "border-color 180ms ease",
              boxSizing: "border-box",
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
                if (typeof onLogIn === "function") onLogIn();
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
              }}
            >
              <IconPlus size={15} color={TOKENS.ink2} />
            </motion.button>

            {/* b) Input area with live typewriter placeholder */}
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
                    display: "flex",
                    alignItems: "center",
                    fontSize: 14.5,
                    color: TOKENS.ink3,
                    pointerEvents: "none",
                    whiteSpace: "nowrap",
                    overflow: "hidden",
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
              <input
                type="text"
                aria-label="Ask Atlas"
                value={query}
                onChange={function (e) {
                  setQuery(e.target.value);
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
                  height: 24,
                }}
              />
            </div>

            {/* c) Deep Research pill */}
            <button
              type="button"
              onClick={function () {
                setDeepResearch(!deepResearch);
              }}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "6px 11px",
                borderRadius: 999,
                backgroundColor: deepResearch ? TOKENS.chip : "transparent",
                border: "1px solid " + (deepResearch ? TOKENS.activeBorder : "transparent"),
                color: deepResearch ? TOKENS.ink : TOKENS.mutedPill,
                fontSize: 12.5,
                fontWeight: 500,
                cursor: "pointer",
                transition: "all 0.25s ease",
                flexShrink: 0,
                fontFamily: TOKENS.sans,
              }}
            >
              <IconMicroscope
                size={13}
                color={deepResearch ? TOKENS.amber : TOKENS.mutedPill}
              />
              <span>Deep Research</span>
              <IconChevronDown
                size={11}
                color={deepResearch ? TOKENS.ink2 : TOKENS.mutedPill}
              />
            </button>

            {/* d) Send button */}
            <motion.button
              type="submit"
              aria-label="Send"
              whileHover={{ scale: 1.08 }}
              whileTap={{ scale: 0.92 }}
              style={{
                width: 36,
                height: 36,
                borderRadius: "50%",
                backgroundColor: TOKENS.ink,
                border: "none",
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                cursor: "pointer",
                marginLeft: 6,
                flexShrink: 0,
              }}
            >
              <IconArrowUp size={15} color={TOKENS.yellow} />
            </motion.button>
          </form>

          {/* 3) Footer */}
          <p
            style={{
              margin: "16px 0 0",
              textAlign: "center",
              fontSize: 11.5,
              color: TOKENS.ink3,
            }}
          >
            {"By using Atlas, you agree to our "}
            <span
              role="button"
              tabIndex={0}
              onClick={function () {
                setInfoBanner("Atlas is an AI research assistant. Verify critical outputs and citations.");
              }}
              onKeyDown={function (e) {
                if (e.key === "Enter" || e.key === " ") {
                  setInfoBanner("Atlas is an AI research assistant. Verify critical outputs and citations.");
                }
              }}
              style={{ textDecoration: "underline", cursor: "pointer" }}
            >
              Terms of Service
            </span>
            {" and "}
            <span
              role="button"
              tabIndex={0}
              onClick={function () {
                setInfoBanner("Your conversations are private and isolated to your signed-in account.");
              }}
              onKeyDown={function (e) {
                if (e.key === "Enter" || e.key === " ") {
                  setInfoBanner("Your conversations are private and isolated to your signed-in account.");
                }
              }}
              style={{ textDecoration: "underline", cursor: "pointer" }}
            >
              Privacy Policy
            </span>
            {"."}
          </p>
          {infoBanner && (
            <div
              style={{
                marginTop: 10,
                textAlign: "center",
                fontSize: 11.5,
                color: TOKENS.ink2,
              }}
            >
              {infoBanner}
            </div>
          )}
        </motion.div>
      </main>
    </div>
  );
}
