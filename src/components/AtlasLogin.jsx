import React, { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";

var TOKENS = {
  sans: '"Inter","Segoe UI",-apple-system,system-ui,sans-serif',
  mono: '"SF Mono",ui-monospace,Menlo,monospace',
  bg: "#FAFAF9",
  side: "#F4F4F2",
  ink: "#0D0C0A",
  ink2: "#44403B",
  ink3: "#A8A29E",
  line: "#E9E7E1",
  yellow: "#FFD800",
  amber: "#B8890A",
  amberBright: "#FFB000",
  card: "#FFFFFF",
  error: "#C13A1E",
};

var LOGO_TILES = [
  TOKENS.amberBright,
  TOKENS.ink,
  TOKENS.amberBright,
  TOKENS.yellow,
  TOKENS.yellow,
  TOKENS.amberBright,
];

var CLUSTER_TR = [
  TOKENS.amberBright,
  TOKENS.yellow,
  TOKENS.yellow,
  TOKENS.amberBright,
];

var CLUSTER_BL = [
  TOKENS.amberBright,
  TOKENS.ink,
  TOKENS.yellow,
  TOKENS.yellow,
  TOKENS.amberBright,
  TOKENS.ink,
];

var BURST_COLORS = [
  TOKENS.amberBright,
  TOKENS.yellow,
  TOKENS.ink,
];

var QUOTE_WORDS = [
  "Research",
  "shouldn\u2019t",
  "wait",
  "on",
  "researchers.",
];

function IconLock(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <rect x="2.5" y="7" width="11" height="7" stroke={color} strokeWidth="1.5" />
      <path d="M5 7V5a3 3 0 0 1 6 0v2" stroke={color} strokeWidth="1.5" strokeLinecap="square" />
    </svg>
  );
}

function IconEye(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M1.5 8s2.5-4.2 6.5-4.2S14.5 8 14.5 8s-2.5 4.2-6.5 4.2S1.5 8 1.5 8Z" stroke={color} strokeWidth="1.5" strokeLinejoin="miter" />
      <rect x="6.5" y="6.5" width="3" height="3" fill={color} />
    </svg>
  );
}

function IconEyeClosed(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M2 6.5C3.5 8.8 5.6 10 8 10s4.5-1.2 6-3.5" stroke={color} strokeWidth="1.5" strokeLinecap="square" />
      <path d="M4.5 9.2 3.5 11M8 10v2M11.5 9.2l1 1.8" stroke={color} strokeWidth="1.5" strokeLinecap="square" />
    </svg>
  );
}

function IconEnvelope(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <rect x="1.75" y="3.25" width="12.5" height="9.5" stroke={color} strokeWidth="1.5" />
      <path d="M2 4l6 4.5L14 4" stroke={color} strokeWidth="1.5" strokeLinejoin="miter" />
    </svg>
  );
}

function IconAtSign(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <circle cx="8" cy="8" r="2.75" stroke={color} strokeWidth="1.5" />
      <path d="M10.75 5.25V9a1.75 1.75 0 0 0 3.5 0V8a6.25 6.25 0 1 0-2.6 5.08" stroke={color} strokeWidth="1.5" strokeLinecap="square" />
    </svg>
  );
}

function IconArrowRight(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M2.5 8h10.5M9 4l4 4-4 4" stroke={color} strokeWidth="1.6" strokeLinecap="square" strokeLinejoin="miter" />
    </svg>
  );
}

function IconCheck(props) {
  var size = props.size || 24;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" style={props.style}>
      <path d="M4.5 12.5 9.5 17.5 19.5 6.5" stroke={color} strokeWidth="2.4" strokeLinecap="square" strokeLinejoin="miter" />
    </svg>
  );
}

function IconAlertWarning(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M8 2 14.5 13.5h-13L8 2Z" stroke={color} strokeWidth="1.5" strokeLinejoin="miter" />
      <path d="M8 6.2v3.6" stroke={color} strokeWidth="1.5" strokeLinecap="square" />
      <rect x="7.25" y="11" width="1.5" height="1.5" fill={color} />
    </svg>
  );
}

function IconGoogleMark(props) {
  var size = props.size || 16;
  return (
    <svg width={size} height={size} viewBox="0 0 18 18" aria-hidden="true" style={props.style}>
      <path fill="#4285F4" d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62Z" />
      <path fill="#34A853" d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.84.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.95v2.33A9 9 0 0 0 9 18Z" />
      <path fill="#FBBC05" d="M3.97 10.72A5.41 5.41 0 0 1 3.68 9c0-.6.1-1.18.29-1.72V4.95H.95A9 9 0 0 0 0 9c0 1.45.35 2.82.95 4.05l3.02-2.33Z" />
      <path fill="#EA4335" d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.58C13.46.89 11.43 0 9 0A9 9 0 0 0 .95 4.95l3.02 2.33C4.68 5.16 6.66 3.58 9 3.58Z" />
    </svg>
  );
}

export default function AtlasLogin(props) {
  var safeProps = props || {};
  var initialMode = safeProps.initialMode === "signup" ? "signup" : "signin";
  var initialError = safeProps.initialError || "";
  var onModeChange = safeProps.onModeChange;
  var onSignIn = safeProps.onSignIn;
  var onSignUp = safeProps.onSignUp;
  var onGoogleSignIn = safeProps.onGoogleSignIn;
  var onSuccess = safeProps.onSuccess;
  var onBack = safeProps.onBack;

  var modeState = useState(initialMode);
  var mode = modeState[0];
  var setMode = modeState[1];

  var nameState = useState("");
  var displayName = nameState[0];
  var setDisplayName = nameState[1];

  var emailState = useState("");
  var email = emailState[0];
  var setEmail = emailState[1];

  var passwordState = useState("");
  var password = passwordState[0];
  var setPassword = passwordState[1];

  var showPasswordState = useState(false);
  var showPassword = showPasswordState[0];
  var setShowPassword = showPasswordState[1];

  var keepSignedInState = useState(true);
  var keepSignedIn = keepSignedInState[0];
  var setKeepSignedIn = keepSignedInState[1];

  var statusState = useState(initialError ? "error" : "idle");
  var status = statusState[0];
  var setStatus = statusState[1];

  var errorMessageState = useState(initialError);
  var errorMessage = errorMessageState[0];
  var setErrorMessage = errorMessageState[1];

  var doneNameState = useState("Toshit");
  var doneName = doneNameState[0];
  var setDoneName = doneNameState[1];

  var primaryHoverState = useState(false);
  var primaryHover = primaryHoverState[0];
  var setPrimaryHover = primaryHoverState[1];

  function switchMode(nextMode) {
    setMode(nextMode);
    setStatus("idle");
    setErrorMessage("");
    if (typeof onModeChange === "function") {
      onModeChange(nextMode);
    }
  }

  function completeSuccess(resolvedName) {
    if (resolvedName) {
      setDoneName(resolvedName);
    }
    setStatus("done");
    if (typeof onSuccess === "function") {
      setTimeout(function () {
        onSuccess();
      }, 1700);
    }
  }

  function submit(e) {
    if (e && typeof e.preventDefault === "function") {
      e.preventDefault();
    }
    if (status === "busy") return;

    var trimmedEmail = String(email || "").trim();
    var rawPassword = String(password || "");
    var trimmedName = String(displayName || "").trim();
    var minPassLen = mode === "signup" ? 6 : 4;

    if (trimmedEmail.indexOf("@") === -1 || rawPassword.length < minPassLen) {
      setErrorMessage(
        mode === "signup"
          ? "Enter a valid email and a password of at least 6 characters."
          : "Check your email and password, then try again."
      );
      setStatus("error");
      return;
    }

    setErrorMessage("");
    setStatus("busy");

    var handler = mode === "signup" ? onSignUp : onSignIn;
    if (typeof handler === "function") {
      Promise.resolve()
        .then(function () {
          return handler({
            email: trimmedEmail,
            password: rawPassword,
            name: trimmedName || trimmedEmail.split("@")[0],
            keepSignedIn: keepSignedIn,
          });
        })
        .then(function (result) {
          var resolvedUser = (result && result.user) || result || {};
          var greetingName =
            resolvedUser.displayName ||
            trimmedName ||
            trimmedEmail.split("@")[0] ||
            "Researcher";
          completeSuccess(greetingName);
        })
        .catch(function (err) {
          setErrorMessage(
            (err && err.message) || "Check your email and password, then try again."
          );
          setStatus("error");
        });
      return;
    }

    setTimeout(function () {
      completeSuccess(trimmedName || trimmedEmail.split("@")[0] || "Toshit");
    }, 1400);
  }

  function handleGoogleClick() {
    if (status === "busy") return;
    setErrorMessage("");
    if (typeof onGoogleSignIn === "function") {
      setStatus("busy");
      Promise.resolve()
        .then(function () {
          return onGoogleSignIn();
        })
        .catch(function (err) {
          setErrorMessage(
            (err && err.message) || "Google Sign-In could not be started."
          );
          setStatus("error");
        });
      return;
    }
    setErrorMessage("Google Sign-In handler is not connected.");
    setStatus("error");
  }

  function handleFieldFocus(e) {
    if (e && e.currentTarget && e.currentTarget.parentNode) {
      e.currentTarget.parentNode.style.borderColor = TOKENS.ink;
    }
  }

  function handleFieldBlur(e) {
    if (e && e.currentTarget && e.currentTarget.parentNode) {
      e.currentTarget.parentNode.style.borderColor = TOKENS.line;
    }
  }

  var isBusy = status === "busy";
  var isError = status === "error";
  var isDone = status === "done";

  return (
    <div
      className="atlas-login-root"
      style={{
        height: "100vh",
        width: "100vw",
        display: "flex",
        flexDirection: "row",
        overflow: "hidden",
        backgroundColor: TOKENS.bg,
        color: TOKENS.ink,
        fontFamily: TOKENS.sans,
        boxSizing: "border-box",
      }}
    >
      <style>{`
        @media (max-width: 820px) {
          .atlas-login-aside {
            display: none !important;
          }
          .atlas-login-main {
            padding: 20px !important;
          }
        }
      `}</style>

      {/* LEFT BRAND PANEL */}
      <aside
        className="atlas-login-aside"
        style={{
          width: "42%",
          minWidth: 320,
          backgroundColor: TOKENS.side,
          borderRight: "1px solid " + TOKENS.line,
          padding: "44px 46px",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          boxSizing: "border-box",
          flexShrink: 0,
        }}
      >
        {/* 1) Logo (top) */}
        <motion.div
          animate={{ y: [0, -3, 0] }}
          transition={{ duration: 3.5, repeat: Infinity, ease: "easeInOut" }}
          whileHover={{ scale: 1.06 }}
          onClick={function () {
            if (typeof onBack === "function") onBack();
          }}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 12,
            width: "fit-content",
            cursor: typeof onBack === "function" ? "pointer" : "default",
          }}
        >
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(3, 12px)",
              gap: 4,
            }}
          >
            {LOGO_TILES.map(function (tileColor, i) {
              return (
                <motion.div
                  key={i}
                  initial={{ scale: 0, opacity: 0 }}
                  animate={{ scale: 1, opacity: 1 }}
                  transition={{
                    type: "spring",
                    stiffness: 300,
                    damping: 18,
                    delay: 0.1 + i * 0.07,
                  }}
                  style={{ width: 12, height: 12 }}
                >
                  <motion.div
                    animate={{
                      scale: [1, 0.72, 1],
                      opacity: [1, 0.55, 1],
                    }}
                    transition={{
                      duration: 2.6,
                      repeat: Infinity,
                      ease: "easeInOut",
                      delay: i * 0.35,
                    }}
                    style={{
                      width: 12,
                      height: 12,
                      backgroundColor: tileColor,
                      borderRadius: 1,
                    }}
                  />
                </motion.div>
              );
            })}
          </div>
          <span
            style={{
              fontSize: 17,
              fontWeight: 700,
              letterSpacing: "-0.01em",
              color: TOKENS.ink,
            }}
          >
            Atlas
          </span>
        </motion.div>

        {/* 2) Quote (middle) */}
        <div style={{ maxWidth: 400 }}>
          <p
            style={{
              margin: 0,
              fontSize: 26,
              fontWeight: 500,
              letterSpacing: "-0.02em",
              lineHeight: 1.35,
              color: TOKENS.ink,
              display: "flex",
              flexWrap: "wrap",
              columnGap: 7,
              rowGap: 2,
            }}
          >
            {QUOTE_WORDS.map(function (word, i) {
              return (
                <motion.span
                  key={word + "-" + i}
                  initial={{ opacity: 0, y: 14, filter: "blur(4px)" }}
                  animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                  transition={{
                    type: "spring",
                    stiffness: 160,
                    damping: 18,
                    delay: 0.45 + i * 0.12,
                  }}
                  style={{ display: "inline-block" }}
                >
                  {word}
                </motion.span>
              );
            })}
          </p>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.6, delay: 0.9 }}
            style={{
              marginTop: 18,
              fontFamily: TOKENS.mono,
              fontSize: 11,
              color: TOKENS.ink3,
              letterSpacing: "0.02em",
            }}
          >
            {"\u2014 ATLAS, DESK NOTES \u00b7 VOL. 142"}
          </motion.div>
        </div>

        {/* 3) Footer row */}
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.6, delay: 1.1 }}
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 24,
            fontFamily: TOKENS.mono,
            fontSize: 10.5,
            color: TOKENS.ink3,
            letterSpacing: "0.02em",
          }}
        >
          <span>42 SOURCES READ / DAY</span>
          <span>4 LEAKAGE CHECKS / RUN</span>
          <span>1 ACCENT · #FFD800</span>
        </motion.div>
      </aside>

      {/* RIGHT FORM PANEL */}
      <main
        className="atlas-login-main"
        style={{
          flex: 1,
          position: "relative",
          overflow: "hidden",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: 24,
          backgroundColor: TOKENS.bg,
          boxSizing: "border-box",
        }}
      >
        {/* Top-right drifting pixel cluster */}
        <motion.div
          aria-hidden="true"
          animate={{ y: [0, -22, 0], rotate: [0, 12, 0] }}
          transition={{ duration: 14, repeat: Infinity, ease: "easeInOut" }}
          style={{
            position: "absolute",
            top: 48,
            right: 54,
            opacity: 0.16,
            pointerEvents: "none",
            display: "grid",
            gridTemplateColumns: "repeat(2, 8px)",
            gap: 4,
          }}
        >
          {CLUSTER_TR.map(function (c, i) {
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

        {/* Bottom-left bobbing + continuously rotating pixel cluster */}
        <motion.div
          aria-hidden="true"
          animate={{ y: [0, 18, 0], rotate: [0, 360] }}
          transition={{
            y: { duration: 18, repeat: Infinity, ease: "easeInOut" },
            rotate: { duration: 60, repeat: Infinity, ease: "linear" },
          }}
          style={{
            position: "absolute",
            bottom: 56,
            left: 54,
            opacity: 0.1,
            pointerEvents: "none",
            display: "grid",
            gridTemplateColumns: "repeat(3, 6px)",
            gap: 3,
          }}
        >
          {CLUSTER_BL.map(function (c, i) {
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

        {/* Orbiting sentinels */}
        <motion.div
          aria-hidden="true"
          animate={{ rotate: 360 }}
          transition={{ duration: 22, repeat: Infinity, ease: "linear" }}
          style={{
            position: "absolute",
            width: 480,
            height: 480,
            borderRadius: "50%",
            pointerEvents: "none",
          }}
        >
          <div
            style={{
              position: "absolute",
              top: 0,
              left: "50%",
              transform: "translate(-50%, -50%)",
              width: 8,
              height: 8,
              backgroundColor: TOKENS.yellow,
              borderRadius: 1,
            }}
          />
          <div
            style={{
              position: "absolute",
              bottom: "14%",
              right: "14%",
              width: 6,
              height: 6,
              backgroundColor: TOKENS.amber,
              borderRadius: 1,
            }}
          />
        </motion.div>

        {/* Form / Success Container */}
        <div
          style={{
            width: 380,
            maxWidth: "100%",
            position: "relative",
            zIndex: 1,
          }}
        >
          <AnimatePresence mode="wait">
            {isDone ? (
              <motion.div
                key="done"
                initial={{ opacity: 0, scale: 0.94 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.96 }}
                transition={{ type: "spring", stiffness: 120, damping: 15 }}
                style={{
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  textAlign: "center",
                }}
              >
                {/* Check badge + radial pixel burst */}
                <div
                  style={{
                    position: "relative",
                    width: 56,
                    height: 56,
                    marginBottom: 22,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                  }}
                >
                  {Array.from({ length: 8 }).map(function (_, i) {
                    var theta = (i / 8) * Math.PI * 2;
                    var tx = Math.cos(theta) * 52;
                    var ty = Math.sin(theta) * 52;
                    return (
                      <motion.div
                        key={i}
                        initial={{ x: 0, y: 0, opacity: 1, scale: 1, rotate: 0 }}
                        animate={{
                          x: tx,
                          y: ty,
                          opacity: 0,
                          scale: 0.4,
                          rotate: 90,
                        }}
                        transition={{
                          duration: 0.9,
                          delay: 0.35 + (i % 3) * 0.08,
                          ease: "easeOut",
                        }}
                        style={{
                          position: "absolute",
                          width: 7,
                          height: 7,
                          backgroundColor: BURST_COLORS[i % BURST_COLORS.length],
                          borderRadius: 1,
                          pointerEvents: "none",
                        }}
                      />
                    );
                  })}
                  <motion.div
                    initial={{ scale: 0 }}
                    animate={{ scale: 1 }}
                    transition={{
                      type: "spring",
                      stiffness: 260,
                      damping: 16,
                      delay: 0.15,
                    }}
                    style={{
                      width: 56,
                      height: 56,
                      borderRadius: "50%",
                      backgroundColor: TOKENS.yellow,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                    }}
                  >
                    <IconCheck size={24} color={TOKENS.ink} />
                  </motion.div>
                </div>

                <h1
                  style={{
                    margin: 0,
                    fontSize: 24,
                    fontWeight: 700,
                    letterSpacing: "-0.02em",
                    color: TOKENS.ink,
                  }}
                >
                  {(mode === "signup" ? "Welcome, " : "Welcome back, ") + doneName + "."}
                </h1>
                <p
                  style={{
                    margin: "8px 0 24px",
                    fontSize: 14,
                    color: TOKENS.ink3,
                  }}
                >
                  {"Opening your research desk\u2026"}
                </p>

                <div
                  style={{
                    width: 220,
                    height: 4,
                    backgroundColor: TOKENS.line,
                    borderRadius: 2,
                    overflow: "hidden",
                    marginBottom: 14,
                  }}
                >
                  <motion.div
                    initial={{ width: "0%" }}
                    animate={{ width: "100%" }}
                    transition={{
                      duration: 1.6,
                      ease: [0.22, 1, 0.36, 1],
                    }}
                    style={{
                      height: "100%",
                      backgroundColor: TOKENS.yellow,
                      borderRadius: 2,
                    }}
                  />
                </div>

                <div
                  style={{
                    fontFamily: TOKENS.mono,
                    fontSize: 10.5,
                    color: TOKENS.ink3,
                    letterSpacing: "0.03em",
                  }}
                >
                  LOADING DESK · VOL. 142
                </div>
              </motion.div>
            ) : (
              <motion.form
                key="form"
                onSubmit={submit}
                noValidate
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -14, scale: 0.98 }}
                transition={{ type: "spring", stiffness: 90, damping: 16 }}
                style={{ width: "100%" }}
              >
                {/* 1) Heading */}
                <motion.div
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.2, duration: 0.35 }}
                >
                  <h1
                    style={{
                      margin: 0,
                      fontSize: 26,
                      fontWeight: 700,
                      letterSpacing: "-0.02em",
                      color: TOKENS.ink,
                    }}
                  >
                    {mode === "signup" ? "Create your desk." : "Welcome back."}
                  </h1>
                  <p
                    style={{
                      margin: "6px 0 0",
                      fontSize: 14,
                      color: TOKENS.ink3,
                    }}
                  >
                    {mode === "signup"
                      ? "One account. Every investigation you run."
                      : "Sign in to continue your research."}
                  </p>
                </motion.div>

                {/* 2) Segmented tabs */}
                <div
                  role="tablist"
                  aria-label="Authentication mode"
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 1fr",
                    backgroundColor: TOKENS.side,
                    borderRadius: 12,
                    padding: 4,
                    margin: "26px 0 22px",
                  }}
                >
                  {[
                    { id: "signin", label: "Sign in" },
                    { id: "signup", label: "Sign up" },
                  ].map(function (tab) {
                    var active = mode === tab.id;
                    return (
                      <button
                        key={tab.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        onClick={function () {
                          switchMode(tab.id);
                        }}
                        style={{
                          position: "relative",
                          border: "none",
                          background: "transparent",
                          padding: "8px 12px",
                          fontSize: 12.5,
                          fontWeight: active ? 600 : 500,
                          color: active ? TOKENS.ink : TOKENS.ink2,
                          cursor: "pointer",
                          fontFamily: TOKENS.sans,
                          borderRadius: 9,
                          zIndex: 1,
                        }}
                      >
                        {active && (
                          <motion.div
                            layoutId="authpill"
                            transition={{
                              type: "spring",
                              stiffness: 400,
                              damping: 32,
                            }}
                            style={{
                              position: "absolute",
                              inset: 0,
                              backgroundColor: TOKENS.card,
                              borderRadius: 9,
                              boxShadow: "0 1px 4px rgba(20,18,10,0.08)",
                              zIndex: -1,
                            }}
                          />
                        )}
                        {tab.label}
                      </button>
                    );
                  })}
                </div>

                {/* Optional Name field on Sign up */}
                {mode === "signup" && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.25 }}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 10,
                      backgroundColor: TOKENS.card,
                      border: "1px solid " + TOKENS.line,
                      borderRadius: 12,
                      padding: "12px 14px",
                      marginBottom: 12,
                      transition: "border-color 150ms ease",
                    }}
                  >
                    <IconAtSign size={15} color={TOKENS.ink3} style={{ flexShrink: 0 }} />
                    <input
                      type="text"
                      aria-label="Your name"
                      value={displayName}
                      onChange={function (e) {
                        setDisplayName(e.target.value);
                      }}
                      onFocus={handleFieldFocus}
                      onBlur={handleFieldBlur}
                      placeholder="Your name (editable later)"
                      maxLength={80}
                      autoComplete="name"
                      style={{
                        flex: 1,
                        border: "none",
                        outline: "none",
                        background: "transparent",
                        fontSize: 14,
                        color: TOKENS.ink,
                        fontFamily: TOKENS.sans,
                      }}
                    />
                  </motion.div>
                )}

                {/* 3) Email field */}
                <motion.div
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.38, duration: 0.3 }}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    backgroundColor: TOKENS.card,
                    border: "1px solid " + TOKENS.line,
                    borderRadius: 12,
                    padding: "12px 14px",
                    marginBottom: 12,
                    transition: "border-color 150ms ease",
                  }}
                >
                  <IconEnvelope size={15} color={TOKENS.ink3} style={{ flexShrink: 0 }} />
                  <input
                    type="email"
                    autoFocus
                    aria-label="Email address"
                    value={email}
                    onChange={function (e) {
                      setEmail(e.target.value);
                    }}
                    onFocus={handleFieldFocus}
                    onBlur={handleFieldBlur}
                    placeholder="you@atlas.ai"
                    autoComplete="email"
                    style={{
                      flex: 1,
                      border: "none",
                      outline: "none",
                      background: "transparent",
                      fontSize: 14,
                      color: TOKENS.ink,
                      fontFamily: TOKENS.sans,
                    }}
                  />
                </motion.div>

                {/* 4) Password field */}
                <motion.div
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.46, duration: 0.3 }}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    backgroundColor: TOKENS.card,
                    border: "1px solid " + TOKENS.line,
                    borderRadius: 12,
                    padding: "12px 14px",
                    marginBottom: 14,
                    transition: "border-color 150ms ease",
                  }}
                >
                  <IconLock size={15} color={TOKENS.ink3} style={{ flexShrink: 0 }} />
                  <input
                    type={showPassword ? "text" : "password"}
                    aria-label="Password"
                    value={password}
                    onChange={function (e) {
                      setPassword(e.target.value);
                    }}
                    onFocus={handleFieldFocus}
                    onBlur={handleFieldBlur}
                    placeholder="At least 6 characters"
                    autoComplete={mode === "signup" ? "new-password" : "current-password"}
                    style={{
                      flex: 1,
                      border: "none",
                      outline: "none",
                      background: "transparent",
                      fontSize: 14,
                      color: TOKENS.ink,
                      fontFamily: TOKENS.sans,
                    }}
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    onClick={function () {
                      setShowPassword(!showPassword);
                    }}
                    style={{
                      border: "none",
                      background: "transparent",
                      padding: 2,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      cursor: "pointer",
                      color: TOKENS.ink3,
                    }}
                  >
                    {showPassword ? (
                      <IconEyeClosed size={15} color={TOKENS.ink3} />
                    ) : (
                      <IconEye size={15} color={TOKENS.ink3} />
                    )}
                  </button>
                </motion.div>

                {/* 5) Options row */}
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: 0.52, duration: 0.3 }}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    marginBottom: 16,
                  }}
                >
                  <label
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 8,
                      fontSize: 12.5,
                      color: TOKENS.ink2,
                      cursor: "pointer",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={keepSignedIn}
                      onChange={function (e) {
                        setKeepSignedIn(e.target.checked);
                      }}
                      style={{
                        accentColor: TOKENS.ink,
                        cursor: "pointer",
                      }}
                    />
                    <span>Keep me signed in</span>
                  </label>
                  <button
                    type="button"
                    onClick={function () {
                      setErrorMessage("Use Sign in with Google or contact your desk administrator to reset a password.");
                      setStatus("error");
                    }}
                    style={{
                      border: "none",
                      background: "transparent",
                      padding: 0,
                      fontSize: 12.5,
                      color: TOKENS.amber,
                      cursor: "pointer",
                      fontFamily: TOKENS.sans,
                    }}
                  >
                    Forgot password?
                  </button>
                </motion.div>

                {/* 6) Error banner */}
                <AnimatePresence initial={false}>
                  {isError && (
                    <motion.div
                      key="error-banner"
                      role="alert"
                      initial={{ opacity: 0, height: 0, marginBottom: 0 }}
                      animate={{ opacity: 1, height: "auto", marginBottom: 14 }}
                      exit={{ opacity: 0, height: 0, marginBottom: 0 }}
                      transition={{ duration: 0.22 }}
                      style={{ overflow: "hidden" }}
                    >
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 8,
                          backgroundColor: "rgba(193,58,30,0.06)",
                          border: "1px solid rgba(193,58,30,0.25)",
                          borderRadius: 10,
                          padding: "10px 12px",
                          color: TOKENS.error,
                          fontSize: 12.5,
                        }}
                      >
                        <IconAlertWarning size={15} color={TOKENS.error} style={{ flexShrink: 0 }} />
                        <span>{errorMessage || "Check your email and password, then try again."}</span>
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* 7) Primary button */}
                <motion.button
                  type="submit"
                  disabled={isBusy}
                  onHoverStart={function () {
                    setPrimaryHover(true);
                  }}
                  onHoverEnd={function () {
                    setPrimaryHover(false);
                  }}
                  whileHover={isBusy ? undefined : { y: -1 }}
                  whileTap={isBusy ? undefined : { scale: 0.98 }}
                  style={{
                    width: "100%",
                    backgroundColor: TOKENS.ink,
                    color: TOKENS.yellow,
                    fontSize: 14,
                    fontWeight: 600,
                    fontFamily: TOKENS.sans,
                    border: "none",
                    borderRadius: 12,
                    padding: "13px 16px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 8,
                    cursor: isBusy ? "wait" : "pointer",
                    opacity: isBusy ? 0.92 : 1,
                  }}
                >
                  {isBusy ? (
                    <motion.span
                      aria-label="Signing in"
                      animate={{ rotate: 360 }}
                      transition={{
                        duration: 0.8,
                        repeat: Infinity,
                        ease: "linear",
                      }}
                      style={{
                        width: 15,
                        height: 15,
                        borderRadius: "50%",
                        border: "2px solid " + TOKENS.ink3,
                        borderTopColor: "transparent",
                        display: "inline-block",
                        boxSizing: "border-box",
                      }}
                    />
                  ) : (
                    <>
                      <span>
                        {mode === "signup" ? "Create account" : "Sign in to Atlas"}
                      </span>
                      <motion.span
                        animate={{ x: primaryHover ? 3 : 0 }}
                        transition={{ type: "spring", stiffness: 400, damping: 25 }}
                        style={{ display: "inline-flex", alignItems: "center" }}
                      >
                        <IconArrowRight size={15} color={TOKENS.yellow} />
                      </motion.span>
                    </>
                  )}
                </motion.button>

                {/* 8) Divider */}
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: 0.6, duration: 0.3 }}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 12,
                    margin: "18px 0",
                  }}
                >
                  <div style={{ flex: 1, height: 1, backgroundColor: TOKENS.line }} />
                  <span
                    style={{
                      fontFamily: TOKENS.mono,
                      fontSize: 11,
                      color: TOKENS.ink3,
                    }}
                  >
                    OR
                  </span>
                  <div style={{ flex: 1, height: 1, backgroundColor: TOKENS.line }} />
                </motion.div>

                {/* 9) Sign in with Google button */}
                <motion.button
                  type="button"
                  disabled={isBusy}
                  onClick={handleGoogleClick}
                  whileHover={
                    isBusy
                      ? undefined
                      : { y: -1, backgroundColor: TOKENS.side }
                  }
                  whileTap={isBusy ? undefined : { scale: 0.98 }}
                  style={{
                    width: "100%",
                    backgroundColor: TOKENS.card,
                    border: "1px solid " + TOKENS.line,
                    borderRadius: 12,
                    padding: "12px 16px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 10,
                    fontSize: 13.5,
                    fontWeight: 500,
                    color: TOKENS.ink,
                    fontFamily: TOKENS.sans,
                    cursor: isBusy ? "wait" : "pointer",
                  }}
                >
                  <IconGoogleMark size={16} />
                  <span>Sign in with Google</span>
                </motion.button>

                {/* 10) Legal caption */}
                <motion.p
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: 0.7, duration: 0.3 }}
                  style={{
                    margin: "18px 0 0",
                    fontSize: 11.5,
                    color: TOKENS.ink3,
                    textAlign: "center",
                  }}
                >
                  By continuing you agree to the research-use terms.
                </motion.p>
              </motion.form>
            )}
          </AnimatePresence>
        </div>
      </main>
    </div>
  );
}
