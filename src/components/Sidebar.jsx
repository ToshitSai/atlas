import React, { useState } from "react";
import { motion } from "framer-motion";

var TOKENS = {
  sans: '"Inter","Segoe UI",-apple-system,system-ui,sans-serif',
  mono: '"SF Mono",ui-monospace,Menlo,monospace',
  bg: "var(--bg-left-nav, #F4F4F2)",
  card: "var(--surface, #FFFFFF)",
  ink: "var(--text-main, #0D0C0A)",
  ink2: "var(--text-body, #44403B)",
  ink3: "var(--text-muted, #A8A29E)",
  line: "var(--border-subtle, #E9E7E1)",
  yellow: "var(--accent-yellow, #FFD800)",
  amber: "var(--accent-amber, #B8890A)",
  amberBright: "var(--accent-yellow, #FFB000)",
  hover: "var(--surface-hover, rgba(0,0,0,0.035))",
  chip: "var(--surface-alt, #FCF7DF)",
  backdrop: "var(--border-subtle, #E9E7E1)",
};

var LOGO_TILES = [
  TOKENS.amberBright,
  TOKENS.ink,
  TOKENS.amberBright,
  TOKENS.yellow,
  TOKENS.yellow,
  TOKENS.amberBright,
];

function IconAtom(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <circle cx="8" cy="8" r="1.5" fill={color} />
      <ellipse cx="8" cy="8" rx="6" ry="2.6" stroke={color} strokeWidth="1.3" transform="rotate(35 8 8)" />
      <ellipse cx="8" cy="8" rx="6" ry="2.6" stroke={color} strokeWidth="1.3" transform="rotate(-35 8 8)" />
    </svg>
  );
}

function IconPlus(props) {
  var size = props.size || 14;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M8 2.5v11M2.5 8h11" stroke={color} strokeWidth="1.7" strokeLinecap="square" />
    </svg>
  );
}

function IconMicroscope(props) {
  var size = props.size || 14;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M6.5 2.5h3v5h-3z" stroke={color} strokeWidth="1.4" />
      <path d="M8 7.5v2M5 13.5h6M10.5 5.5a3.5 3.5 0 0 1 0 7H8" stroke={color} strokeWidth="1.4" strokeLinecap="square" />
    </svg>
  );
}

function IconClock(props) {
  var size = props.size || 14;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <circle cx="8" cy="8" r="5.75" stroke={color} strokeWidth="1.4" />
      <path d="M8 4.75V8l2.5 1.5" stroke={color} strokeWidth="1.4" strokeLinecap="square" />
    </svg>
  );
}

function IconPulseChart(props) {
  var size = props.size || 14;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M1.5 8.5h2.7l1.6-4.5 2.6 8 1.9-5 1.2 1.5h3" stroke={color} strokeWidth="1.4" strokeLinecap="square" strokeLinejoin="miter" />
    </svg>
  );
}

function IconSettingsWrench(props) {
  var size = props.size || 14;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M10.8 2.2a3.2 3.2 0 0 0-3.9 4.4L2.5 11l2.5 2.5 4.4-4.4a3.2 3.2 0 0 0 4.4-3.9l-1.9 1.9-1.5-1.5 1.9-1.9Z" stroke={color} strokeWidth="1.4" strokeLinejoin="miter" />
    </svg>
  );
}

function IconPen(props) {
  var size = props.size || 13;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M11.5 2.2 13.8 4.5 5.3 13H3v-2.3l8.5-8.5Z" stroke={color} strokeWidth="1.4" strokeLinejoin="miter" />
    </svg>
  );
}

function IconPowerOff(props) {
  var size = props.size || 13;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M8 2v5" stroke={color} strokeWidth="1.5" strokeLinecap="square" />
      <path d="M4.6 4.2a5.25 5.25 0 1 0 6.8 0" stroke={color} strokeWidth="1.5" strokeLinecap="square" />
    </svg>
  );
}

function IconMoon(props) {
  var size = props.size || 14;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M12.8 10.2A5.5 5.5 0 0 1 5.8 3.2a5.5 5.5 0 1 0 7 7Z" stroke={color} strokeWidth="1.4" strokeLinejoin="miter" />
    </svg>
  );
}

function IconChevronDown(props) {
  var size = props.size || 15;
  var color = props.color || "currentColor";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true" style={props.style}>
      <path d="M4 6l4 4 4-4" stroke={color} strokeWidth="1.5" strokeLinecap="square" strokeLinejoin="miter" />
    </svg>
  );
}

function NavItem(props) {
  var active = props.active;
  var Icon = props.icon;
  var label = props.label;
  var onClick = props.onClick;

  return (
    <motion.button
      type="button"
      onClick={onClick}
      whileHover={{ x: 4 }}
      transition={{ type: "spring", stiffness: 400, damping: 22 }}
      style={{
        position: "relative",
        width: "100%",
        textAlign: "left",
        display: "flex",
        alignItems: "center",
        gap: 12,
        padding: "10px 14px",
        borderRadius: 12,
        border: "none",
        background: "transparent",
        cursor: "pointer",
        fontFamily: TOKENS.sans,
        zIndex: 1,
      }}
    >
      {active && (
        <motion.span
          layoutId="navpill"
          transition={{ type: "spring", stiffness: 400, damping: 32 }}
          style={{
            position: "absolute",
            inset: 0,
            backgroundColor: TOKENS.ink,
            borderRadius: 12,
            zIndex: -1,
          }}
        />
      )}
      {active && (
        <motion.span
          layoutId="navdot"
          transition={{ type: "spring", stiffness: 400, damping: 32 }}
          style={{
            position: "absolute",
            right: 12,
            width: 6,
            height: 6,
            borderRadius: "50%",
            backgroundColor: TOKENS.yellow,
          }}
        />
      )}
      <span
        style={{
          width: 26,
          height: 26,
          borderRadius: 8,
          backgroundColor: active ? TOKENS.yellow : "transparent",
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          flexShrink: 0,
        }}
      >
        <Icon size={14} color={active ? TOKENS.ink : TOKENS.ink2} />
      </span>
      <span
        style={{
          fontSize: 13.5,
          fontWeight: active ? 600 : 500,
          color: active ? "#FFFFFF" : TOKENS.ink2,
          whiteSpace: "nowrap",
          overflow: "hidden",
          textOverflow: "ellipsis",
        }}
      >
        {label}
      </span>
    </motion.button>
  );
}

export default function Sidebar(props) {
  var safeProps = props || {};
  var propActiveNav = safeProps.activeNav;
  var onSelectNav = safeProps.onSelectNav;
  var onNewQuestion = safeProps.onNewQuestion;
  var onOpenSettings = safeProps.onOpenSettings;
  var isMobileOpen = Boolean(safeProps.isMobileOpen);
  var onMobileClose = safeProps.onMobileClose;
  var historyItems = Array.isArray(safeProps.historyItems) ? safeProps.historyItems : [];
  var activeConversationId = safeProps.activeConversationId;
  var onSelectHistoryItem = safeProps.onSelectHistoryItem;
  var onDeleteHistoryItem = safeProps.onDeleteHistoryItem;
  var onRenameHistoryItem = safeProps.onRenameHistoryItem;
  var currentUser = safeProps.currentUser || null;
  var onOpenAuth = safeProps.onOpenAuth;
  var onSignOut = safeProps.onSignOut;
  var onRenameUser = safeProps.onRenameUser;
  var propTheme = safeProps.theme;
  var onThemeChange = safeProps.onThemeChange;
  var isOpen = safeProps.isOpen !== undefined ? Boolean(safeProps.isOpen) : true;
  var onToggleSidebar = safeProps.onToggleSidebar;

  var localNavState = useState(propActiveNav || "research");
  var localNav = localNavState[0];
  var setLocalNav = localNavState[1];

  var localDarkState = useState(propTheme === "dark");
  var localDark = localDarkState[0];
  var setLocalDark = localDarkState[1];

  var renamingState = useState(false);
  var isRenaming = renamingState[0];
  var setIsRenaming = renamingState[1];

  var nameDraftState = useState("");
  var nameDraft = nameDraftState[0];
  var setNameDraft = nameDraftState[1];

  var renameBusyState = useState(false);
  var renameBusy = renameBusyState[0];
  var setRenameBusy = renameBusyState[1];

  var renameErrorState = useState("");
  var renameError = renameErrorState[0];
  var setRenameError = renameErrorState[1];

  var editingChatIdState = useState(null);
  var editingChatId = editingChatIdState[0];
  var setEditingChatId = editingChatIdState[1];

  var chatTitleDraftState = useState("");
  var chatTitleDraft = chatTitleDraftState[0];
  var setChatTitleDraft = chatTitleDraftState[1];

  var activeSection = propActiveNav || localNav;
  var isDark = propTheme ? propTheme === "dark" : localDark;
  var visibleHistory = currentUser ? historyItems.slice(0, 6) : [];
  var userDisplayName = (currentUser && currentUser.displayName) || "TOSHIT SAI GALAM";
  var userEmail = (currentUser && currentUser.email) || "";
  var userInitial = String(userDisplayName || "A").trim().charAt(0).toUpperCase() || "A";
  var navItems = [
    { id: "research", label: "Research", icon: IconMicroscope },
    { id: "history", label: "History", icon: IconClock },
    { id: "training", label: "Model Training", icon: IconPulseChart },
    { id: "settings", label: "Settings", icon: IconSettingsWrench },
  ];

  if (!isOpen && !isMobileOpen) {
    return null;
  }

  function handleNavClick(id) {
    setLocalNav(id);
    if (id === "settings") {
      if (typeof onOpenSettings === "function") {
        onOpenSettings();
      }
      if (typeof onMobileClose === "function") {
        onMobileClose();
      }
      return;
    }
    if (typeof onSelectNav === "function") {
      onSelectNav(id);
    }
    if (typeof onMobileClose === "function") {
      onMobileClose();
    }
  }

  function handleNewChatClick() {
    setLocalNav("research");
    if (typeof onNewQuestion === "function") {
      onNewQuestion();
    }
    if (typeof onSelectNav === "function") {
      onSelectNav("research");
    }
    if (typeof onMobileClose === "function") {
      onMobileClose();
    }
  }

  function handleThemeToggle() {
    if (typeof onThemeChange === "function") {
      onThemeChange();
    } else {
      setLocalDark(!localDark);
    }
  }

  function startRename() {
    setNameDraft((currentUser && currentUser.displayName) || "");
    setRenameError("");
    setIsRenaming(true);
  }

  function submitRename(e) {
    if (e && typeof e.preventDefault === "function") {
      e.preventDefault();
    }
    var trimmed = String(nameDraft || "").trim();
    if (!trimmed) {
      setRenameError("Name cannot be empty.");
      return;
    }
    if (typeof onRenameUser !== "function") {
      setIsRenaming(false);
      return;
    }
    setRenameBusy(true);
    setRenameError("");
    Promise.resolve()
      .then(function () {
        return onRenameUser(trimmed);
      })
      .then(function () {
        setIsRenaming(false);
      })
      .catch(function (err) {
        setRenameError((err && err.message) || "Could not update name.");
      })
      .finally(function () {
        setRenameBusy(false);
      });
  }

  function applyIconBtnHover(e) {
    if (e && e.currentTarget) {
      e.currentTarget.style.backgroundColor = TOKENS.hover;
      e.currentTarget.style.transform = "translateY(-1px)";
    }
  }

  function clearIconBtnHover(e) {
    if (e && e.currentTarget) {
      e.currentTarget.style.backgroundColor = "transparent";
      e.currentTarget.style.transform = "translateY(0)";
    }
  }

  var panel = (
    <motion.aside
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 90, damping: 16 }}
      style={{
        width: 280,
        height: "100%",
        backgroundColor: TOKENS.bg,
        borderRight: "1px solid " + TOKENS.line,
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
        fontFamily: TOKENS.sans,
        flexShrink: 0,
        boxSizing: "border-box",
      }}
    >
      {/* HEADER */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "18px 16px 12px",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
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
              fontSize: 16,
              fontWeight: 700,
              color: TOKENS.ink,
              letterSpacing: "-0.01em",
            }}
          >
            Atlas
          </span>
        </div>

        <motion.button
          type="button"
          aria-label="Collapse sidebar"
          title="Collapse sidebar"
          whileHover={{ y: -1 }}
          onClick={function () {
            if (isMobileOpen && typeof onMobileClose === "function") {
              onMobileClose();
            } else if (typeof onToggleSidebar === "function") {
              onToggleSidebar();
            }
          }}
          style={{
            border: "none",
            background: "transparent",
            padding: 4,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            cursor: "pointer",
            color: TOKENS.ink3,
          }}
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <rect x="1.75" y="2.25" width="12.5" height="11.5" rx="2" stroke={TOKENS.ink3} strokeWidth="1.4" />
            <path d="M5.75 2.5v11" stroke={TOKENS.ink3} strokeWidth="1.4" />
          </svg>
        </motion.button>
      </div>

      {/* NEW CHAT BUTTON */}
      <div style={{ padding: "2px 12px 12px" }}>
        <motion.button
          type="button"
          onClick={handleNewChatClick}
          whileHover={{
            y: -2,
            boxShadow: "0 8px 22px rgba(20,18,10,0.12)",
          }}
          whileTap={{ scale: 0.98 }}
          transition={{ boxShadow: { duration: 0.25 } }}
          style={{
            width: "100%",
            backgroundColor: TOKENS.card,
            border: "1px solid " + TOKENS.line,
            borderRadius: 12,
            padding: "11px 0",
            fontSize: 13.5,
            fontWeight: 600,
            color: TOKENS.ink,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 8,
            boxShadow: "0 1px 3px rgba(20,18,10,0.05)",
            cursor: "pointer",
            fontFamily: TOKENS.sans,
          }}
        >
          <IconPlus size={14} color={TOKENS.ink} />
          <span>New chat</span>
        </motion.button>
      </div>

      {/* HISTORY SECTION */}
      <div style={{ padding: "0 16px 6px" }}>
        <div
          style={{
            fontFamily: TOKENS.mono,
            fontSize: 9.5,
            letterSpacing: "0.14em",
            color: TOKENS.ink3,
            marginBottom: 6,
          }}
        >
          HISTORY
        </div>

        {visibleHistory.length > 0 ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
            {visibleHistory.map(function (item, idx) {
              var cid = item.conversationId || item.id;
              var isRowActive = activeConversationId === cid || (!activeConversationId && idx === 0);
              var title =
                typeof item.title === "string"
                  ? item.title
                  : (item.title && item.title.main) || item.question || "Conversation";
              var isEditingThis = Boolean(cid && editingChatId === cid);
              if (isEditingThis) {
                return (
                  <div
                    key={cid || idx}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 4,
                      padding: "4px 2px",
                    }}
                  >
                    <input
                      type="text"
                      value={chatTitleDraft}
                      autoFocus
                      aria-label="Edit chat name"
                      onChange={function (e) { setChatTitleDraft(e.target.value); }}
                      onKeyDown={function (e) {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          var nextTitle = String(chatTitleDraft || "").trim();
                          if (nextTitle && typeof onRenameHistoryItem === "function") {
                            onRenameHistoryItem(cid, nextTitle);
                          }
                          setEditingChatId(null);
                        } else if (e.key === "Escape") {
                          setEditingChatId(null);
                        }
                      }}
                      style={{
                        flex: 1,
                        minWidth: 0,
                        fontSize: 12,
                        padding: "3px 6px",
                        borderRadius: 6,
                        border: "1px solid " + TOKENS.amber,
                        backgroundColor: TOKENS.card,
                        color: TOKENS.ink,
                        outline: "none",
                      }}
                    />
                    <button
                      type="button"
                      aria-label="Save chat name"
                      onClick={function () {
                        var nextTitle = String(chatTitleDraft || "").trim();
                        if (nextTitle && typeof onRenameHistoryItem === "function") {
                          onRenameHistoryItem(cid, nextTitle);
                        }
                        setEditingChatId(null);
                      }}
                      style={{
                        border: "none",
                        background: TOKENS.ink,
                        color: TOKENS.card,
                        borderRadius: 5,
                        fontSize: 10.5,
                        padding: "3px 6px",
                        cursor: "pointer",
                      }}
                    >
                      Save
                    </button>
                  </div>
                );
              }
              return (
                <div
                  key={cid || idx}
                  className="group"
                  style={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    gap: 4,
                  }}
                >
                  <motion.button
                    type="button"
                    whileHover={{ x: 2 }}
                    transition={{ type: "spring", stiffness: 400, damping: 22 }}
                    onClick={function () {
                      if (typeof onSelectHistoryItem === "function") {
                        onSelectHistoryItem(item);
                      }
                      if (typeof onMobileClose === "function") {
                        onMobileClose();
                      }
                    }}
                    style={{
                      flex: 1,
                      minWidth: 0,
                      border: "none",
                      background: "transparent",
                      padding: "6px 2px",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 6,
                      cursor: "pointer",
                      textAlign: "left",
                      fontFamily: TOKENS.sans,
                    }}
                  >
                    <span
                      style={{
                        fontSize: 12,
                        color: isRowActive ? TOKENS.ink2 : TOKENS.ink3,
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        flex: 1,
                      }}
                    >
                      {title}
                    </span>
                    {isRowActive && (
                      <motion.span
                        animate={{ opacity: [1, 0.25, 1] }}
                        transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}
                        style={{
                          width: 6,
                          height: 6,
                          borderRadius: "50%",
                          backgroundColor: TOKENS.amber,
                          flexShrink: 0,
                        }}
                      />
                    )}
                  </motion.button>
                  {cid && typeof onRenameHistoryItem === "function" && (
                    <button
                      type="button"
                      aria-label={"Rename " + title}
                      title="Rename chat"
                      onClick={function (e) {
                        e.stopPropagation();
                        setEditingChatId(cid);
                        setChatTitleDraft(title);
                      }}
                      className="opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity"
                      style={{
                        border: "none",
                        background: "transparent",
                        padding: 3,
                        color: TOKENS.ink3,
                        cursor: "pointer",
                        flexShrink: 0,
                      }}
                    >
                      <IconPen size={11} color="currentColor" />
                    </button>
                  )}
                  {cid && typeof onDeleteHistoryItem === "function" && (
                    <button
                      type="button"
                      aria-label={"Delete " + title}
                      title="Delete chat"
                      onClick={function (e) {
                        e.stopPropagation();
                        onDeleteHistoryItem(cid);
                      }}
                      className="opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity hover:text-red-500"
                      style={{
                        border: "none",
                        background: "transparent",
                        padding: 3,
                        color: TOKENS.ink3,
                        cursor: "pointer",
                        flexShrink: 0,
                      }}
                    >
                      <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                        <polyline points="3 6 5 6 21 6" />
                        <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                      </svg>
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        ) : (
          <div
            style={{
              fontSize: 11.5,
              color: TOKENS.ink3,
              padding: "4px 2px",
            }}
          >
            {currentUser ? "No saved chats yet." : "Sign in to view saved chats."}
          </div>
        )}
      </div>

      {/* Divider */}
      <div
        style={{
          height: 1,
          backgroundColor: TOKENS.line,
          margin: "8px 16px",
        }}
      />

      {/* WORKSPACE SECTION */}
      <div style={{ padding: "6px 12px" }}>
        <div
          style={{
            fontFamily: TOKENS.mono,
            fontSize: 9.5,
            letterSpacing: "0.14em",
            color: TOKENS.ink3,
            margin: "6px 4px 10px",
          }}
        >
          WORKSPACE
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          {navItems.map(function (nav) {
            return (
              <NavItem
                key={nav.id}
                icon={nav.icon}
                label={nav.label}
                active={activeSection === nav.id}
                onClick={function () {
                  handleNavClick(nav.id);
                }}
              />
            );
          })}
        </div>
      </div>

      {/* FLEX SPACER */}
      <div style={{ flex: 1 }} />

      {/* THEME TOGGLE ROW */}
      <div
        style={{
          padding: "10px 16px",
          borderTop: "1px solid " + TOKENS.line,
        }}
      >
        <button
          type="button"
          onClick={handleThemeToggle}
          style={{
            width: "100%",
            border: "none",
            background: "transparent",
            padding: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            cursor: "pointer",
            fontFamily: TOKENS.sans,
          }}
        >
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 8,
              fontSize: 12.5,
              color: TOKENS.ink2,
            }}
          >
            <IconMoon size={14} color={TOKENS.ink3} />
            <span>{isDark ? "Dark theme" : "Light theme"}</span>
          </span>

          <span
            style={{
              position: "relative",
              width: 34,
              height: 19,
              borderRadius: 999,
              backgroundColor: isDark ? TOKENS.ink : TOKENS.line,
              transition: "background 0.3s ease",
              display: "inline-block",
              flexShrink: 0,
            }}
          >
            <motion.span
              layout
              transition={{ type: "spring", stiffness: 500, damping: 30 }}
              style={{
                position: "absolute",
                top: 2.5,
                left: isDark ? 17 : 3,
                width: 14,
                height: 14,
                borderRadius: "50%",
                backgroundColor: isDark ? TOKENS.yellow : TOKENS.card,
                boxShadow: "0 1px 3px rgba(0,0,0,0.2)",
              }}
            />
          </span>
        </button>
      </div>

      {/* PROFILE CARD */}
      <div style={{ margin: "0 12px 12px" }}>
        {currentUser ? (
          <div
            style={{
              backgroundColor: TOKENS.card,
              border: "1px solid " + TOKENS.line,
              borderRadius: 14,
              padding: "10px 12px",
            }}
          >
            {isRenaming ? (
              <form onSubmit={submitRename} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <input
                  type="text"
                  value={nameDraft}
                  onChange={function (e) {
                    setNameDraft(e.target.value);
                  }}
                  maxLength={80}
                  aria-label="Edit display name"
                  placeholder="Your name"
                  autoFocus
                  style={{
                    width: "100%",
                    borderRadius: 8,
                    border: "1px solid " + TOKENS.line,
                    padding: "6px 8px",
                    fontSize: 12,
                    color: TOKENS.ink,
                    backgroundColor: TOKENS.bg,
                    outline: "none",
                    boxSizing: "border-box",
                  }}
                />
                {renameError && (
                  <div style={{ fontSize: 11, color: "#C13A1E" }}>{renameError}</div>
                )}
                <div style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
                  <button
                    type="button"
                    onClick={function () {
                      setIsRenaming(false);
                    }}
                    style={{
                      border: "1px solid " + TOKENS.line,
                      background: TOKENS.card,
                      borderRadius: 8,
                      padding: "4px 10px",
                      fontSize: 11,
                      color: TOKENS.ink2,
                      cursor: "pointer",
                    }}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={renameBusy}
                    style={{
                      border: "none",
                      background: TOKENS.ink,
                      color: TOKENS.yellow,
                      borderRadius: 8,
                      padding: "4px 10px",
                      fontSize: 11,
                      fontWeight: 600,
                      cursor: renameBusy ? "wait" : "pointer",
                    }}
                  >
                    {renameBusy ? "Saving\u2026" : "Save"}
                  </button>
                </div>
              </form>
            ) : (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                }}
              >
                <div
                  style={{
                    width: 32,
                    height: 32,
                    borderRadius: "50%",
                    backgroundColor: TOKENS.yellow,
                    color: TOKENS.ink,
                    fontSize: 12,
                    fontWeight: 700,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    flexShrink: 0,
                  }}
                >
                  {userInitial}
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div
                    style={{
                      fontSize: 12,
                      fontWeight: 600,
                      color: TOKENS.ink,
                      whiteSpace: "nowrap",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                    }}
                  >
                    {userDisplayName}
                  </div>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 2, flexShrink: 0 }}>
                  <button
                    type="button"
                    aria-label="Edit display name"
                    title="Change your name"
                    onClick={startRename}
                    onMouseEnter={applyIconBtnHover}
                    onMouseLeave={clearIconBtnHover}
                    style={{
                      border: "none",
                      background: "transparent",
                      padding: 5,
                      borderRadius: 8,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      cursor: "pointer",
                      transition: "background-color 150ms ease, transform 150ms ease",
                    }}
                  >
                    <IconPen size={13} color={TOKENS.ink3} />
                  </button>
                  <button
                    type="button"
                    aria-label="Sign out"
                    title="Sign out"
                    onClick={function () {
                      if (typeof onSignOut === "function") onSignOut();
                    }}
                    onMouseEnter={applyIconBtnHover}
                    onMouseLeave={clearIconBtnHover}
                    style={{
                      border: "none",
                      background: "transparent",
                      padding: 5,
                      borderRadius: 8,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      cursor: "pointer",
                      transition: "background-color 150ms ease, transform 150ms ease",
                    }}
                  >
                    <IconPowerOff size={13} color={TOKENS.ink3} />
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: 8,
            }}
          >
            <button
              type="button"
              onClick={function () {
                if (typeof onOpenAuth === "function") onOpenAuth("signin");
                if (typeof onMobileClose === "function") onMobileClose();
              }}
              style={{
                backgroundColor: TOKENS.card,
                border: "1px solid " + TOKENS.line,
                borderRadius: 12,
                padding: "9px 0",
                fontSize: 12.5,
                fontWeight: 500,
                color: TOKENS.ink,
                cursor: "pointer",
                fontFamily: TOKENS.sans,
              }}
            >
              Sign in
            </button>
            <button
              type="button"
              onClick={function () {
                if (typeof onOpenAuth === "function") onOpenAuth("signup");
                if (typeof onMobileClose === "function") onMobileClose();
              }}
              style={{
                backgroundColor: TOKENS.ink,
                border: "none",
                borderRadius: 12,
                padding: "9px 0",
                fontSize: 12.5,
                fontWeight: 600,
                color: TOKENS.yellow,
                cursor: "pointer",
                fontFamily: TOKENS.sans,
              }}
            >
              Sign up
            </button>
          </div>
        )}
      </div>
    </motion.aside>
  );

  if (isMobileOpen) {
    return (
      <div
        style={{
          position: "fixed",
          inset: 0,
          zIndex: 50,
          display: "flex",
          backgroundColor: "rgba(13,12,10,0.45)",
        }}
        onClick={function (e) {
          if (e.target === e.currentTarget && typeof onMobileClose === "function") {
            onMobileClose();
          }
        }}
      >
        {panel}
      </div>
    );
  }

  return (
    <div className="hidden md:flex h-screen shrink-0">
      {panel}
    </div>
  );
}
