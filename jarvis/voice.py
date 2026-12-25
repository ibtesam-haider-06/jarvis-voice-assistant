"""Voice I/O: wake word, hotkey, speech-to-text (Whisper) and fast streaming text-to-speech."""
import asyncio
import io
import os
import queue
import re
import tempfile
import threading
import time
import uuid

import numpy as np
import speech_recognition as sr

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402
import edge_tts  # noqa: E402


def _noop(*_a, **_k):
    pass


def clean_for_speech(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)
    text = re.sub(r"https?://\S+", "the link", text)
    text = re.sub(r"[*_#`>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text)
    out, buf = [], ""
    for p in parts:  # merge very short fragments so the voice flows naturally
        buf = f"{buf} {p}".strip()
        if len(buf) > 40:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


class Speaker:
    """Edge neural voice. Speaks sentence by sentence: sentence 2 is generated while
    sentence 1 is playing, so Jarvis starts talking almost immediately. Can be interrupted."""

    def __init__(self, voice: str, rate: str = "+8%", ui=_noop):
        self.voice, self.rate, self.ui = voice, rate, ui
        self.stop_event = threading.Event()
        self.speaking = False
        self._lock = threading.Lock()
        pygame.mixer.init()

    def _synth(self, text: str) -> str | None:
        path = os.path.join(tempfile.gettempdir(), f"jarvis_{uuid.uuid4().hex}.mp3")
        for attempt in range(3):  # network blips happen; retry quickly
            try:
                asyncio.run(edge_tts.Communicate(text, self.voice, rate=self.rate).save(path))
                return path
            except Exception as e:
                if attempt == 2:
                    print(f"[voice] TTS failed: {e}")
                time.sleep(0.4)
        return None

    def stop(self):
        self.stop_event.set()

    def say(self, text: str):
        text = clean_for_speech(text)
        if not text:
            return
        print(f"\n🤖 JARVIS: {text}\n")
        self.ui("speaking", jarvis=text)
        with self._lock:
            self.stop_event.clear()
            self.speaking = True
            files: queue.Queue = queue.Queue()

            def producer():
                for s in split_sentences(text):
                    if self.stop_event.is_set():
                        break
                    files.put(self._synth(s))
                files.put("END")
            threading.Thread(target=producer, daemon=True).start()

            try:
                while True:
                    path = files.get()
                    if path == "END":
                        break
                    if not path:
                        continue
                    if not self.stop_event.is_set():
                        pygame.mixer.music.load(path)
                        pygame.mixer.music.play()
                        while pygame.mixer.music.get_busy():
                            if self.stop_event.is_set():
                                pygame.mixer.music.stop()
                                break
                            time.sleep(0.03)
                        pygame.mixer.music.unload()
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            finally:
                self.speaking = False
                self.ui("idle")

    def beep(self):
        try:
            import winsound
            winsound.Beep(1200, 90)
        except Exception:
            pass


class Listener:
    """Records your voice and turns it into text.
    Uses Whisper on Groq (free, very accurate with accents) and falls back to Google."""

    # An example sentence teaches Whisper his names and Roman-Urdu words (big accuracy boost)
    VOCAB = ("Hey Jarvis, maine Zuhr ki namaz parh li, open VS Code. Ibtesam. Fajr, Asr, Maghrib, Isha, "
             "Jummah, gym, YouTube, Instagram, LinkedIn, Premiere Pro, After Effects, CapCut, Chrome, Spotify.")

    def __init__(self, ui=_noop):
        self.ui = ui
        self.rec = sr.Recognizer()
        # How long you can pause mid-sentence before Jarvis treats it as the end of a phrase.
        self.rec.pause_threshold = float(os.getenv("PAUSE_SECONDS", "1.6"))
        self.rec.non_speaking_duration = min(0.8, self.rec.pause_threshold)
        self.rec.dynamic_energy_threshold = True
        self._calibrated = False
        self.groq = None
        if os.getenv("GROQ_API_KEY"):
            from openai import OpenAI
            self.groq = OpenAI(base_url="https://api.groq.com/openai/v1",
                               api_key=os.getenv("GROQ_API_KEY"), max_retries=1, timeout=15)
        self.google_lang = os.getenv("STT_LANGUAGE", "en-IN")

    def listen(self, timeout: float = 6, phrase_limit: float = 60) -> str | None:
        with sr.Microphone(sample_rate=16000) as source:
            if not self._calibrated:
                self.rec.adjust_for_ambient_noise(source, duration=0.6)
                self._calibrated = True
            self.ui("listening")
            print("🎙️  listening...")
            try:
                audio = self.rec.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
            except sr.WaitTimeoutError:
                self.ui("idle")
                return None
        self.ui("thinking")
        text = self._whisper(audio) if self.groq else None
        if text is None:
            text = self._google(audio)
        if text:
            print(f"🧑 YOU: {text}")
        return text

    def _whisper(self, audio: sr.AudioData) -> str | None:
        try:
            wav = io.BytesIO(audio.get_wav_data())
            r = self.groq.audio.transcriptions.create(
                model="whisper-large-v3-turbo", file=("speech.wav", wav.getvalue()),
                language="en", prompt=self.VOCAB, temperature=0)
            text = (r.text or "").strip()
            # Whisper sometimes "hears" these in silence/noise
            if text.lower().strip(" .!") in ("", "thank you", "thanks for watching", "you", "bye"):
                return ""
            return text
        except Exception as e:
            print(f"[stt] Whisper failed ({e}); using Google")
            return None

    def _google(self, audio) -> str | None:
        try:
            return self.rec.recognize_google(audio, language=self.google_lang)
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as e:
            print(f"[stt] speech service error: {e}")
            return ""


class TriggerWatcher:
    """Waits for: "Hey Jarvis", the hotkey, or a scheduled announcement.
    The hotkey also interrupts Jarvis while he is speaking."""

    CHUNK = 1280

    def __init__(self, hotkey: str, threshold: float, announcements: "queue.Queue",
                 speaker: Speaker, use_wake_word=True):
        self.threshold, self.announcements, self.speaker = threshold, announcements, speaker
        self.trigger_event = threading.Event()
        self.model = None
        if use_wake_word:
            for attempt in range(3):  # can fail when the PC is low on memory; retry
                try:
                    import openwakeword
                    from openwakeword.model import Model
                    openwakeword.utils.download_models(["hey_jarvis"])
                    self.model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
                    break
                except Exception as e:
                    if attempt == 2:
                        print(f"[wake] \"Hey Jarvis\" unavailable ({str(e)[:80]}). Use Ctrl+Alt+J or click the reactor. "
                              "Freeing space on drive C: usually fixes this.")
                    time.sleep(1)
        try:
            import keyboard
            keyboard.add_hotkey(hotkey, self.press)
            keyboard.add_hotkey("esc", self.speaker.stop)  # Esc = stop talking
            print(f"[hotkey] {hotkey.upper()} = talk / interrupt,  ESC = stop Jarvis talking")
        except Exception as e:
            print(f"[hotkey] could not register hotkey: {e}")

    def press(self):
        """Hotkey or HUD click: interrupt if speaking, otherwise start listening."""
        if self.speaker.speaking:
            self.speaker.stop()
        self.trigger_event.set()

    def wait(self):
        if self.model is None:
            while True:
                if self.trigger_event.is_set():
                    self.trigger_event.clear()
                    return "hotkey", None
                try:
                    return "announce", self.announcements.get(timeout=0.1)
                except queue.Empty:
                    pass

        import sounddevice as sd
        self.model.reset()
        with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=self.CHUNK) as stream:
            while True:
                if self.trigger_event.is_set():
                    self.trigger_event.clear()
                    return "hotkey", None
                if not self.announcements.empty():
                    return "announce", self.announcements.get_nowait()
                data, _ = stream.read(self.CHUNK)
                scores = self.model.predict(np.squeeze(data))
                if max(scores.values()) >= self.threshold:
                    return "wake", None
