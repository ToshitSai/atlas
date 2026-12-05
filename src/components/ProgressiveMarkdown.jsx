import React, { useEffect, useRef, useState } from 'react';
import ChatMarkdown from './ChatMarkdown';

function takeNaturalChunk(text) {
  if (!text) return '';
  // Keep markdown/code punctuation attached to the following word where
  // possible. This makes each update readable without altering the source
  // string or attempting to parse incomplete markdown.
  const match = text.match(/^\s*\S+\s*/);
  if (match) return match[0];
  return text;
}

// Queues streamed deltas and reveals them on animation frames. This keeps the
// markdown renderer stable while still making the response feel live.
export default function ProgressiveMarkdown({ content = '', streaming = false, onRevealAll, instant = false, deliveryPath = 'unknown' }) {
  const safeContent = typeof content === 'string'
    ? content
    : (content ? (typeof content === 'object' ? JSON.stringify(content, null, 2) : String(content)) : '');
  const [visible, setVisible] = useState(instant ? safeContent : '');
  const visibleRef = useRef(instant ? safeContent : '');
  const queueRef = useRef('');
  const frameRef = useRef(null);
  const lastRef = useRef(0);
  const targetRef = useRef(safeContent);
  useEffect(() => {
    targetRef.current = safeContent;
    if (instant) {
      visibleRef.current = safeContent;
      queueRef.current = '';
      setVisible(safeContent);
      return undefined;
    }
    if (!safeContent.startsWith(visibleRef.current)) {
      // Preserve as much already-revealed prefix as possible on reset/normalization
      // instead of snapping the entire message at once.
      let commonLen = 0;
      const maxLen = Math.min(safeContent.length, visibleRef.current.length);
      while (commonLen < maxLen && safeContent[commonLen] === visibleRef.current[commonLen]) {
        commonLen += 1;
      }
      visibleRef.current = safeContent.slice(0, commonLen);
      setVisible(visibleRef.current);
    }
    queueRef.current = safeContent.slice(visibleRef.current.length);
    const tick = (now) => {
      const backlog = queueRef.current.length;
      if (backlog) {
        const elapsed = lastRef.current ? now - lastRef.current : 28;
        if (elapsed >= 24) {
          // Reveal one word/lexical unit smoothly per ~28ms tick.
          let remaining = queueRef.current;
          let chunk = takeNaturalChunk(remaining);
          if (chunk && !(chunk === remaining && streaming && !/\s/.test(remaining))) {
            remaining = remaining.slice(chunk.length);
            queueRef.current = remaining;
            visibleRef.current += chunk;
            setVisible(visibleRef.current);
            lastRef.current = now;
          } else if (!streaming && remaining) {
            queueRef.current = '';
            visibleRef.current += remaining;
            setVisible(visibleRef.current);
            lastRef.current = now;
          }
        }
      } else {
        lastRef.current = now;
      }
      if (queueRef.current.length || streaming) frameRef.current = requestAnimationFrame(tick);
      else frameRef.current = null;
    };
    if (!frameRef.current) frameRef.current = requestAnimationFrame(tick);
    return () => { if (frameRef.current) cancelAnimationFrame(frameRef.current); frameRef.current = null; };
  }, [safeContent, streaming, instant, deliveryPath]);
  const reveal = () => {
    queueRef.current = '';
    visibleRef.current = safeContent;
    setVisible(safeContent);
    onRevealAll?.();
  };
  return <div className={streaming ? 'progressive-answer is-streaming' : 'progressive-answer'} onClick={reveal} onKeyDown={(event) => { if (event.key === 'Escape') reveal(); }} tabIndex={streaming ? 0 : undefined}>
    <ChatMarkdown content={visible} />
    {!instant && queueRef.current.length > 0 && <button type="button" className="progressive-skip" onClick={(event) => { event.stopPropagation(); reveal(); }}>Skip</button>}
  </div>;
}
