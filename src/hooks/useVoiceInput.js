import { useState, useRef, useEffect, useCallback } from 'react';
import { transcribeVoiceAudio } from '../api';

/**
 * Shared voice-to-text hook:
 * 1. Primary: Records microphone audio via MediaRecorder and transcribes via
 *    POST /api/voice/transcribe (AssemblyAI).
 * 2. Fallback: If MediaRecorder is unavailable or server returns 503 (no key),
 *    falls back to browser Web Speech API (SpeechRecognition).
 */
export function useVoiceInput({ text, setText, onFocusInput }) {
  const [isListening, setIsListening] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [speechError, setSpeechError] = useState('');

  const mediaRecorderRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const audioChunksRef = useRef([]);
  const recognitionRef = useRef(null);
  const baseTextRef = useRef('');
  const textRef = useRef(text);
  textRef.current = text;

  const stopMediaStream = useCallback(() => {
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => {
        try { t.stop(); } catch {}
      });
      mediaStreamRef.current = null;
    }
  }, []);

  const stopListening = useCallback(() => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      try { mediaRecorderRef.current.stop(); } catch {}
      return;
    }
    if (recognitionRef.current) {
      try { recognitionRef.current.stop(); } catch {
        try { recognitionRef.current.abort(); } catch {}
      }
      recognitionRef.current = null;
    }
    stopMediaStream();
    setIsListening(false);
  }, [stopMediaStream]);

  useEffect(() => {
    return () => {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        try { mediaRecorderRef.current.stop(); } catch {}
      }
      if (recognitionRef.current) {
        try { recognitionRef.current.abort(); } catch {}
        recognitionRef.current = null;
      }
      stopMediaStream();
    };
  }, [stopMediaStream]);

  const startBrowserSpeech = useCallback(() => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setSpeechError('Voice recognition is not supported in this browser.');
      return;
    }
    try {
      const recog = new SpeechRecognition();
      recog.continuous = true;
      recog.interimResults = true;
      recog.lang = 'en-US';
      const cur = String(textRef.current || '');
      baseTextRef.current = cur ? (cur.endsWith(' ') ? cur : `${cur} `) : '';

      recog.onstart = () => {
        setIsListening(true);
        setSpeechError('');
      };
      recog.onresult = (event) => {
        let interim = '';
        let finalTxt = '';
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          if (event.results[i].isFinal) finalTxt += event.results[i][0].transcript;
          else interim += event.results[i][0].transcript;
        }
        if (finalTxt) baseTextRef.current += `${finalTxt} `;
        setText(baseTextRef.current + interim);
      };
      recog.onerror = (event) => {
        if (event.error === 'not-allowed') {
          setSpeechError('Microphone permission denied. Please allow microphone access.');
        } else if (event.error === 'network') {
          setSpeechError('Browser voice service is unavailable; please refresh the page to use AssemblyAI voice.');
        } else if (event.error !== 'no-speech') {
          setSpeechError(`Voice input error (${event.error}).`);
        }
        stopListening();
      };
      recog.onend = () => {
        setIsListening(false);
        recognitionRef.current = null;
      };
      recognitionRef.current = recog;
      recog.start();
      if (onFocusInput) onFocusInput();
    } catch {
      setIsListening(false);
      recognitionRef.current = null;
      setSpeechError('Could not start voice recognition. Please try again.');
    }
  }, [onFocusInput, setText, stopListening]);

  const toggleListening = useCallback(async (e) => {
    if (e && typeof e.preventDefault === 'function') e.preventDefault();
    if (isTranscribing) return;
    setSpeechError('');

    if (isListening) {
      stopListening();
      return;
    }

    if (navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined') {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        mediaStreamRef.current = stream;
        audioChunksRef.current = [];
        const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
          ? 'audio/webm;codecs=opus'
          : (MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '');
        const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);

        recorder.ondataavailable = (evt) => {
          if (evt.data && evt.data.size > 0) {
            audioChunksRef.current.push(evt.data);
          }
        };

        recorder.onstop = async () => {
          stopMediaStream();
          setIsListening(false);
          mediaRecorderRef.current = null;
          const chunks = audioChunksRef.current;
          audioChunksRef.current = [];
          if (!chunks.length) return;

          const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
          if (blob.size < 100) return;

          setIsTranscribing(true);
          try {
            const ext = (recorder.mimeType || '').includes('mp4') ? 'mp4' : 'webm';
            const res = await transcribeVoiceAudio(blob, `voice.${ext}`);
            const spoken = String(res?.text || '').trim();
            if (spoken) {
              const cur = String(textRef.current || '').trim();
              setText(cur ? `${cur} ${spoken}` : spoken);
              if (onFocusInput) onFocusInput();
            } else {
              setSpeechError('No speech detected. Please try again.');
            }
          } catch (err) {
            if (err?.status === 503) {
              setSpeechError('AssemblyAI is not configured on this server yet; falling back to browser voice.');
              startBrowserSpeech();
            } else {
              setSpeechError(err?.detail || err?.message || 'Voice transcription failed.');
            }
          } finally {
            setIsTranscribing(false);
          }
        };

        mediaRecorderRef.current = recorder;
        recorder.start(250);
        setIsListening(true);
        if (onFocusInput) onFocusInput();
        return;
      } catch (err) {
        stopMediaStream();
        if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
          setSpeechError('Microphone permission denied. Please allow microphone access.');
          return;
        }
        if (err?.name === 'NotFoundError' || err?.name === 'DevicesNotFoundError') {
          setSpeechError('No microphone detected on this device.');
          return;
        }
        if (err?.name === 'NotReadableError' || err?.name === 'TrackStartError') {
          setSpeechError('Microphone is busy in another application.');
          return;
        }
        setSpeechError('Could not access microphone for voice recording.');
        return;
      }
    }

    startBrowserSpeech();
  }, [isListening, isTranscribing, onFocusInput, setText, startBrowserSpeech, stopListening, stopMediaStream]);

  return {
    isListening,
    isTranscribing,
    speechError,
    setSpeechError,
    toggleListening,
    stopListening,
  };
}
