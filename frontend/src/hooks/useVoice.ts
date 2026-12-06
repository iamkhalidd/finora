"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/* The browser's own speech: SpeechRecognition to hear, speechSynthesis to talk.
   Chrome, Edge and Safari have both; Firefox has no SpeechRecognition. */

interface RecognitionResult {
  isFinal: boolean;
  0: { transcript: string };
}
interface RecognitionEvent {
  resultIndex: number;
  results: ArrayLike<RecognitionResult>;
}
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export type VoiceState = "idle" | "listening" | "speaking";

export type ListenResult =
  | { ok: true; text: string }
  | { ok: false; reason: "silence" | "denied" | "stopped" | "error" };

const LANG = "en-NG";

/** Text as it should sound: no markdown, no bare links. */
export function speakable(text: string) {
  return text
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/https?:\/\/\S+/g, "a link")
    .replace(/[*_#`>]/g, "")
    .trim();
}

function pickVoice(): SpeechSynthesisVoice | undefined {
  const voices = window.speechSynthesis.getVoices();
  const prefer = ["en-NG", "en-GB", "en-US"];
  for (const lang of prefer) {
    const found = voices.filter((v) => v.lang.replace("_", "-") === lang);
    if (found.length) return found.find((v) => /natural|online|google/i.test(v.name)) ?? found[0];
  }
  return voices.find((v) => v.lang.startsWith("en"));
}

export function useVoice() {
  const [supported, setSupported] = useState({ listen: false, speak: false });
  const [state, setState] = useState<VoiceState>("idle");
  const [interim, setInterim] = useState("");
  const recognition = useRef<Recognition | null>(null);
  const settle = useRef<((r: ListenResult) => void) | null>(null);

  useEffect(() => {
    const speak = "speechSynthesis" in window;
    setSupported({ listen: !!recognitionCtor(), speak });
    // Chrome loads its voice list late; asking once makes it start
    if (speak) window.speechSynthesis.getVoices();
  }, []);

  const stop = useCallback(() => {
    settle.current?.({ ok: false, reason: "stopped" });
    settle.current = null;
    recognition.current?.abort();
    recognition.current = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    setInterim("");
    setState("idle");
  }, []);

  useEffect(() => stop, [stop]);

  /** Listen for one thing said. Resolves when the speaker stops. */
  const listen = useCallback((): Promise<ListenResult> => {
    const Ctor = recognitionCtor();
    if (!Ctor) return Promise.resolve({ ok: false, reason: "error" });
    stop();
    return new Promise((resolve) => {
      const rec = new Ctor();
      rec.lang = LANG;
      rec.continuous = false;
      rec.interimResults = true;
      let finalText = "";
      let failure: ListenResult | null = null;
      settle.current = resolve;
      rec.onresult = (e) => {
        let live = "";
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const r = e.results[i];
          if (r.isFinal) finalText += r[0].transcript;
          else live += r[0].transcript;
        }
        setInterim((finalText + live).trim());
      };
      rec.onerror = (e) => {
        failure = {
          ok: false,
          reason: e.error === "not-allowed" || e.error === "service-not-allowed" ? "denied" : e.error === "no-speech" ? "silence" : e.error === "aborted" ? "stopped" : "error",
        };
      };
      rec.onend = () => {
        recognition.current = null;
        setState("idle");
        setInterim("");
        const text = finalText.trim();
        const done = settle.current;
        settle.current = null;
        done?.(text ? { ok: true, text } : failure ?? { ok: false, reason: "silence" });
      };
      recognition.current = rec;
      setInterim("");
      setState("listening");
      try {
        rec.start();
      } catch {
        rec.onend?.();
      }
    });
  }, [stop]);

  /** Read text aloud. Resolves when it has finished (or was stopped). */
  const speak = useCallback(
    (text: string): Promise<boolean> => {
      if (!("speechSynthesis" in window) || !text.trim()) return Promise.resolve(false);
      stop();
      return new Promise((resolve) => {
        const say = new SpeechSynthesisUtterance(speakable(text));
        const voice = pickVoice();
        if (voice) say.voice = voice;
        say.lang = voice?.lang ?? LANG;
        say.rate = 1.05;
        let finished = false;
        const end = (ok: boolean) => {
          if (finished) return;
          finished = true;
          window.clearInterval(keepAlive);
          setState("idle");
          resolve(ok);
        };
        say.onend = () => end(true);
        say.onerror = () => end(false);
        // Chrome stops long speech after ~15s unless nudged
        const keepAlive = window.setInterval(() => {
          if (!window.speechSynthesis.speaking) return;
          window.speechSynthesis.pause();
          window.speechSynthesis.resume();
        }, 10000);
        setState("speaking");
        window.speechSynthesis.speak(say);
      });
    },
    [stop],
  );

  return { supported, state, interim, listen, speak, stop };
}
