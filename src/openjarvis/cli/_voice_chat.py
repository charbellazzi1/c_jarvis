"""Voice input/output helpers for the interactive chat session."""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections import deque
from typing import Any, Optional

from rich.markup import escape

from openjarvis.core import voice_debug
from openjarvis.tools._stubs import Declined

logger = logging.getLogger(__name__)

VOICE_EXIT = object()

# Said on their own after a reply, these end the conversation. "Thank you" and
# "you" are also what Whisper tends to hear in background noise.
_GOODBYES = frozenset(
    {
        "bye",
        "goodbye",
        "never mind",
        "not now",
        "thank you not now",
        "no",
        "no thank you",
        "no thanks",
        "nothing",
        "thank you",
        "thanks",
        "thats all",
        "thats all for now",
        "thats it",
        "thats it for now",
        "you",
    }
)

# Said while a reply plays, these silence it. They never end the conversation: said
# on their own at another time, Jarvis just keeps listening.
_STOP_PHRASES = ("stop", "stop talking", "shut up", "be quiet", "thats enough")
# These end the conversation at any time: during a reply, after it, or right after
# the wake word. On their own only, except during a reply.
_END_PHRASES = (
    "end conversation",
    "end the conversation",
    "stop listening",
    "go to sleep",
    "goodbye jarvis",
    "bye jarvis",
)
# How much of the latest microphone audio is searched for a stop phrase.
_STOP_WINDOW_FRAMES = 25  # of 80 ms: 2 seconds

# Ignored before a goodbye, as in "Fine, thank you, Jarvis."
_POLITE_STARTS = frozenset(
    {"ok", "okay", "fine", "good", "great", "perfect", "no", "nah"}
)

_YES_NO_HINT = "Yes. Yeah. No."

# The only answers that approve an action. Exact, so "yes but at two" is a no.
_YES = frozenset(
    {
        "yes",
        "yes yes",
        "yes please",
        "yes thank you",
        "yes thanks",
        "yes do it",
        "yes go ahead",
        "yes add it",
        "yes save it",
        "yeah",
        "yep",
        "go ahead",
    }
)

# Replies are spoken sentence by sentence so playback can start after the
# first chunk is synthesized instead of after the whole reply. Fragments
# shorter than this are merged into the next one ("Sim, senhor." alone would
# add a pause for little gain).
_SENTENCE_BREAK = re.compile(r"(?<=[.!?…])\s+")
# Synthesis time grows with chunk length and later chunks are synthesized
# while earlier ones play, so only the first chunk delays the first sound:
# it is also cut at a clause break.
_CLAUSE_BREAK = re.compile(r"(?<=[,;:])\s+")
_MIN_SPEECH_CHUNK_CHARS = 20

# Only local backends are warmed up with a real synthesis: for API backends
# it would be a billed request the user never asked for.
_LOCAL_TTS_BACKENDS = frozenset({"kokoro", "kokoro_onnx"})

# Backend selection is shared with the API server and lives in
# openjarvis.speech._tts_discovery. Importing that at module level would pull
# the whole speech stack -- numpy included -- into every `jarvis` invocation,
# which tests/cli/test_cli.py guards against, so these aliases resolve lazily.
_LAZY_TTS_NAMES = {
    "_TTS_BACKEND_ORDER": "TTS_BACKEND_ORDER",
    "_BACKEND_DEFAULT_VOICE": "BACKEND_DEFAULT_VOICE",
}


def __getattr__(name: str) -> Any:
    target = _LAZY_TTS_NAMES.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from openjarvis.speech import _tts_discovery

    return getattr(_tts_discovery, target)


def _terminal_safe_text(value: object) -> str:
    """Remove terminal controls and escape Rich markup from dynamic text."""
    printable = "".join(
        char for char in str(value) if char in ("\n", "\t") or char.isprintable()
    )
    return escape(printable)


class VoiceSession:
    """Cache healthy speech backends for one interactive chat session."""

    def __init__(self, config: object | None = None) -> None:
        self._config = config
        self._stt_resolved = False
        self._stt_backend: Any = None
        self._tts_backend: Any = None
        self._tts_attempted: set[str] = set()
        self._voice_prefs: tuple[str, str, float] | None = None
        self._voice_warned: set[str] = set()
        self._wake_detector: Any = None
        self._voice_matcher: Any = None
        self.silenced = False  # the last reply was cut off by a stop phrase
        self.ended = False  # ... that also ends the conversation
        self.voice_score: float | None = None  # of the last request
        # Held while a backend is resolved or warmed up, so a turn that starts
        # mid warm-up waits for the loaded model instead of loading a second copy.
        self.reminders: Any = None  # a ReminderWatcher, if reminders are on
        self._stt_lock = threading.RLock()
        self._tts_lock = threading.RLock()
        self._synthesis_lock = threading.Lock()

    def _synthesize(
        self,
        backend: Any,
        text: str,
        synth_kwargs: dict[str, Any],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Any:
        """Serialize generation across replies and cancel work waiting for a slot."""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Speech synthesis cancelled")
            if self._synthesis_lock.acquire(timeout=0.05):
                break
        try:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Speech synthesis cancelled")
            started = time.perf_counter()
            result = backend.synthesize(text, **synth_kwargs)
            voice_debug.emit(
                "tts",
                "done",
                ms=voice_debug.ms_since(started),
                text=text,
                backend=getattr(backend, "backend_id", "?"),
                voice=synth_kwargs.get("voice_id", ""),
            )
            return result
        finally:
            self._synthesis_lock.release()

    def warm_up(self) -> None:
        """Load the STT and TTS models in a background thread.

        Both load lazily on first use, which on CPU adds tens of seconds to
        the first voice turn. Failures are only logged here; the real call
        reports them to the user.
        """
        threading.Thread(target=self._warm_up, name="voice-warmup", daemon=True).start()

    def _warm_up(self) -> None:
        from openjarvis.speech.voice_io import load_speech_detector

        load_speech_detector()
        started = time.perf_counter()
        with self._stt_lock:
            try:
                ensure_model = getattr(self.get_stt_backend(), "_ensure_model", None)
                if callable(ensure_model):
                    ensure_model()
                voice_debug.emit(
                    "load",
                    "done",
                    ms=voice_debug.ms_since(started),
                    text="Speech recognition ready",
                )
            except Exception as exc:
                voice_debug.emit("load", "error", error=f"Speech recognition: {exc}")
                logger.debug("STT warm-up failed", exc_info=True)
        with self._tts_lock:
            try:
                backend = self.get_tts_backend()
                if getattr(backend, "backend_id", "") in _LOCAL_TTS_BACKENDS:
                    # A short synthesis also loads the language pipeline and
                    # voice tensor, not just the shared model.
                    self._synthesize(backend, "Ok.", self.synth_kwargs_for(backend))
            except Exception as exc:
                voice_debug.emit("load", "error", error=f"Voice: {exc}")
                logger.debug("TTS warm-up failed", exc_info=True)

    def get_stt_backend(self) -> Any:
        """Resolve and health-check STT once, then reuse the loaded backend."""
        with self._stt_lock:
            if not self._stt_resolved:
                from openjarvis.core.config import load_config
                from openjarvis.speech._discovery import get_speech_backend

                config = self._config if self._config is not None else load_config()
                self._stt_backend = get_speech_backend(config)
                self._stt_resolved = True
            return self._stt_backend

    def get_stt_language(self) -> Optional[str]:
        """Return the configured ``speech.language``, or None to auto-detect."""
        from openjarvis.core.config import load_config

        config = self._config if self._config is not None else load_config()
        return (getattr(config.speech, "language", "") or "").strip() or None

    def get_tts_backend(self) -> Any:
        """Return a cached healthy TTS backend, falling through once per key."""
        with self._tts_lock:
            if self._tts_backend is not None:
                return self._tts_backend

            from openjarvis.speech._tts_discovery import get_tts_backend

            preferred, _, _ = self.get_voice_preferences()
            self._tts_backend = get_tts_backend(
                preferred, attempted=self._tts_attempted
            )
            return self._tts_backend

    def synth_kwargs_for(self, backend: Any, console: Any = None) -> dict[str, Any]:
        """Keyword arguments for ``backend.synthesize`` from the voice config."""
        voice_id, speed = self.voice_for_backend(backend, console)
        synth_kwargs: dict[str, Any] = {"output_format": "wav", "speed": speed}
        if voice_id:
            synth_kwargs["voice_id"] = voice_id
        return synth_kwargs

    def get_voice_preferences(self) -> tuple[str, str, float]:
        """Resolve configured (tts_backend, voice_id, speed), cached per session."""
        if self._voice_prefs is None:
            from openjarvis.core.config import load_config
            from openjarvis.speech._tts_discovery import voice_preferences

            config = self._config if self._config is not None else load_config()
            self._voice_prefs = voice_preferences(config)
        return self._voice_prefs

    def voice_for_backend(self, backend: Any, console: Any = None) -> tuple[str, float]:
        """Return the voice ID valid for ``backend``, plus the configured speed.

        Voice IDs are not portable across backends, so the configured
        ``speech.voice_id`` is honored only when ``backend`` is the configured
        ``speech.tts_backend``. Otherwise the fallback backend's own default is
        used and the substitution is reported once per session.
        """
        want_backend, voice_id, speed = self.get_voice_preferences()
        active = getattr(backend, "backend_id", "") or ""
        if active == want_backend:
            return voice_id, speed

        from openjarvis.speech._tts_discovery import default_voice_for

        substitute = default_voice_for(active)
        if console is not None and active not in self._voice_warned:
            self._voice_warned.add(active)
            console.print(
                f"[dim yellow]Voice: {want_backend!r} unavailable — using "
                f"{active!r} with its default voice "
                f"({substitute or 'backend default'}).[/dim yellow]"
            )
        return substitute, speed

    def discard_tts_backend(self) -> None:
        """Forget a backend that failed synthesis and allow the next fallback."""
        self._tts_backend = None

    def _speech_config(self) -> Any:
        from openjarvis.core.config import load_config

        config = self._config if self._config is not None else load_config()
        return config.speech

    def get_wake_detector(self) -> Any:
        """Load the configured openWakeWord model once per session."""
        if self._wake_detector is None:
            from openjarvis.speech.voice_io import load_wake_detector

            speech = self._speech_config()
            self._wake_detector = load_wake_detector(
                speech.wake_model, voice_model=getattr(speech, "wake_voice_model", "")
            )
        return self._wake_detector

    def get_voice_matcher(self) -> Any:
        """Load the voice profile once, or return None if none is configured."""
        if self._voice_matcher is None:
            profile = getattr(self._speech_config(), "voice_profile", "")
            if not isinstance(profile, str) or not profile:
                return None
            from openjarvis.speech.voice_match import VoiceMatcher

            self._voice_matcher = VoiceMatcher(profile)
        return self._voice_matcher

    def get_wake_threshold(self) -> float:
        return float(self._speech_config().wake_threshold)

    def follow_up_seconds(self) -> float:
        return float(getattr(self._speech_config(), "follow_up_seconds", 0.0))

    def beep(self, name: str) -> None:
        """Play a beep in wake mode, where nobody may be looking at the screen."""
        if self._wake_detector is not None and getattr(
            self._speech_config(), "beeps", True
        ):
            from openjarvis.speech.voice_io import play_beep

            play_beep(name)

    def barge_in_detector(self) -> Any:
        """The wake detector that may interrupt a reply, or None.

        Only in wake mode (the detector is loaded by the first wake wait) and
        while ``speech.barge_in`` is on.
        """
        if not getattr(self._speech_config(), "barge_in", True):
            return None
        return self._wake_detector


def hold_wake_lock() -> Any | None:
    """Return an open lock file, or None if another Jarvis is already listening.

    Two would both answer, and both ring every reminder. The lock lasts until
    the file is closed or the process ends.
    """
    from openjarvis.core.paths import get_config_dir

    path = get_config_dir() / "wake.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.open("w")
    try:
        import fcntl

        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:  # Windows: no check
        pass
    except BlockingIOError:
        lock.close()
        return None
    return lock


def read_voice_input(console: Any, session: VoiceSession) -> Optional[str] | object:
    """Accept a typed command/message, or record after an empty submission."""
    try:
        typed = input("You> [type, or press Enter to speak] ")
    except (EOFError, KeyboardInterrupt):
        return VOICE_EXIT
    typed = typed.strip()
    # Pressing Enter already shows who is asking, so any voice is accepted.
    return typed if typed else record_voice(console, session, any_voice=True)


def read_wake_input(console: Any, session: VoiceSession) -> Optional[str] | object:
    """Wait hands-free for the wake word, then record and transcribe the request."""
    from openjarvis.speech.voice_io import wait_for_wake_word

    try:
        detector = session.get_wake_detector()
        session.get_voice_matcher()  # report a missing file now, not mid-request
    except Exception as exc:
        voice_debug.emit("wake", "error", error=str(exc))
        console.print(f"[red]Wake word unavailable: {_terminal_safe_text(exc)}[/red]")
        return VOICE_EXIT

    console.print("[dim cyan]Waiting for wake word… (Ctrl-C to quit)[/dim cyan]")
    if voice_debug.enabled():
        voice_debug.emit(
            "wake",
            "waiting",
            model=session._speech_config().wake_model,
            threshold=session.get_wake_threshold(),
        )
    reminders = session.reminders
    try:
        while not wait_for_wake_word(
            detector,
            threshold=session.get_wake_threshold(),
            stop=reminders.ready if reminders else None,
        ):
            # Not woken: a reminder is due. Said here, between conversations,
            # so that it does not talk over the user or a reply.
            text = " ".join(reminders.take())
            console.print(f"[bold magenta]{_terminal_safe_text(text)}[/bold magenta]")
            if text and speak(text, console, session):
                break  # interrupted with the wake word: listen
    except KeyboardInterrupt:
        return VOICE_EXIT
    except Exception as exc:
        voice_debug.emit("wake", "error", error=f"Mic: {exc}")
        console.print(f"[red]Mic error: {_terminal_safe_text(exc)}[/red]")
        return VOICE_EXIT
    return record_voice(console, session)


def record_voice(
    console: Any,
    session: VoiceSession | None = None,
    *,
    follow_up: bool = False,
    hotwords: str | None = None,
    any_voice: bool = False,
) -> Optional[str] | object:
    """Record from mic, transcribe, and return text or a loop sentinel.

    ``follow_up`` listens right after a reply: it gives up after
    ``speech.follow_up_seconds`` of silence, and a goodbye returns None.
    ``hotwords`` replaces the configured hint words for this recording.
    Unless ``any_voice``, speech that does not match ``speech.voice_profile`` is
    dropped untranscribed; a follow-up then keeps listening for its time left.
    """
    from openjarvis.speech.voice_io import record_until_silence

    active_session = session or VoiceSession()
    backend = active_session.get_stt_backend()
    if backend is None:
        voice_debug.emit("stt", "error", error="No speech-to-text backend available")
        console.print(
            "[red]No speech-to-text backend available. "
            "Install the voice dependencies with: "
            "pip install 'OpenJarvis[speech]', or configure a healthy "
            "OpenAI/Deepgram backend.[/red]"
        )
        return VOICE_EXIT

    record_kwargs: dict[str, float] = {}
    if follow_up:
        # 0 turns follow-ups off, but confirmations still need an answer.
        wait = active_session.follow_up_seconds() or 6.0
        record_kwargs["startup_silence_seconds"] = wait
        voice_debug.emit("record", "follow-up", seconds=wait)
        console.print("[dim cyan]Anything else? (listening…)[/dim cyan]")
    else:
        console.print("[dim cyan]Listening… (speak now, stops on silence)[/dim cyan]")
    active_session.beep("follow_up" if follow_up else "wake")
    listening_since = time.monotonic()
    try:
        audio_bytes = record_until_silence(**record_kwargs)
        while (
            audio_bytes
            and not any_voice
            and not _is_my_voice(audio_bytes, console, active_session)
        ):
            audio_bytes = b""
            if follow_up:
                left = wait - (time.monotonic() - listening_since)
                if left >= 1:
                    audio_bytes = record_until_silence(startup_silence_seconds=left)
    except KeyboardInterrupt:
        return VOICE_EXIT
    except Exception as exc:
        # PortAudio failures are regular Exceptions (and can surface as
        # OSError), so report them without letting terminal control sequences
        # through. SystemExit deliberately continues to propagate, while
        # Ctrl-C maps to the chat loop's graceful-exit sentinel above.
        voice_debug.emit("record", "error", error=f"Mic: {exc}")
        console.print(f"[red]Mic error: {_terminal_safe_text(exc)}[/red]")
        return VOICE_EXIT

    if not audio_bytes:
        if not follow_up:
            console.print("[dim]Nothing heard — try again.[/dim]")
        return None

    active_session.beep("heard")
    console.print("[dim]Transcribing…[/dim]")
    started = time.perf_counter()
    try:
        stt_kwargs: dict[str, Any] = {"language": active_session.get_stt_language()}
        if hotwords is None:
            hotwords = getattr(active_session._speech_config(), "hotwords", "")
        if hotwords and getattr(backend, "supports_hotwords", False):
            stt_kwargs["hotwords"] = hotwords
        result = backend.transcribe(audio_bytes, format="wav", **stt_kwargs)
        text = result.text.strip()
        voice_debug.emit(
            "stt",
            "done",
            ms=voice_debug.ms_since(started),
            text=text,
            language=getattr(result, "language", None),
            confidence=getattr(result, "confidence", None),
            backend=getattr(backend, "backend_id", "?"),
            hotwords=stt_kwargs.get("hotwords", ""),
        )
        if text:
            console.print(f"[bold]You (voice):[/bold] {_terminal_safe_text(text)}")
            words = _plain_words(text).split()
            words = [word for word in words if word != "jarvis"]
            while len(words) > 1 and words[0] in _POLITE_STARTS:
                words = words[1:]
            said = " ".join(words)
            if said in _END_PHRASES or (follow_up and said in _GOODBYES):
                return None
            if said in _STOP_PHRASES:
                # Often meant for a reply that ended just before. To a yes/no
                # question (any_voice) it is an answer: no.
                if any_voice or not active_session.follow_up_seconds():
                    return None
                return record_voice(console, active_session, follow_up=True)
            return text
        console.print("[dim]Nothing heard — try again.[/dim]")
        return None
    except Exception as exc:
        voice_debug.emit(
            "stt", "error", ms=voice_debug.ms_since(started), error=str(exc)
        )
        console.print(f"[red]Transcription error: {_terminal_safe_text(exc)}[/red]")
        return None


def _is_my_voice(audio: bytes, console: Any, session: VoiceSession) -> bool:
    """Whether to answer ``audio``: always, unless a voice profile is configured."""
    matcher = session.get_voice_matcher()
    session.voice_score = None
    if matcher is None:
        return True
    score = session.voice_score = matcher.score(audio)
    threshold = float(session._speech_config().voice_match_threshold)
    mine = score is not None and score >= threshold
    voice_debug.emit("record", "voice", score=score, threshold=threshold, mine=mine)
    shown = "too short to tell" if score is None else f"{score:.2f}"
    console.print(f"[dim]{'Your voice' if mine else 'Ignored'} ({shown})[/dim]")
    return mine


def _plain_words(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower())


def confirm_by_voice(
    prompt: str, console: Any, session: VoiceSession
) -> bool | Declined:
    """Ask ``prompt`` aloud. Only a clear yes approves.

    Any other answer comes back as Declined with the user's words, so that
    "no, until eight" can correct the request instead of just ending it.
    """
    console.print(f"[yellow]Confirm:[/yellow] {_terminal_safe_text(prompt)}")
    speak(f"{prompt} Yes or no?", console, session)
    if session.silenced:  # "stop" is an answer: no
        voice_debug.emit("tool", "confirm", text=prompt, approved=False)
        return Declined("")
    # The usual hint words can turn a short "yeah" into something else.
    # A lone "yes" is too short to recognize a voice by.
    answer = record_voice(
        console, session, follow_up=True, hotwords=_YES_NO_HINT, any_voice=True
    )
    words = _plain_words(answer) if isinstance(answer, str) else ""
    approved = " ".join(w for w in words.split() if w != "jarvis") in _YES
    voice_debug.emit("tool", "confirm", text=prompt, approved=approved)
    if approved:
        return True
    return Declined(answer if isinstance(answer, str) else "")


def truthful_reply(content: str, answers: list[bool | Declined]) -> str:
    """Correct a reply using this turn's confirmation ``answers``.

    Models sometimes say "I've cancelled it" about an action the user refused.
    What was not confirmed did not happen, so that is said here, not by the model.
    """
    refused = any(not a and not getattr(a, "reply", "") for a in answers)
    if refused and not any(answers):
        return "Okay, I didn't do it, because you didn't say yes."
    if refused:
        return f"One of those was not confirmed, so I didn't do it. {content}"
    if answers and not answers[-1]:  # the user said something else instead
        return f"I haven't done that. {content}"
    return content


def speak(text: str, console: Any, session: VoiceSession | None = None) -> bool:
    """Synthesize and play text, reusing a healthy backend for the session.

    Returns True when the user cut the reply off by saying the wake word. After
    a stop phrase it returns False and ``session.silenced`` is set.
    """
    from openjarvis.speech.voice_io import play_wav

    active_session = session or VoiceSession()
    active_session.silenced = active_session.ended = False

    # Resolved before the loop: a bad config value must surface as a config
    # error, not be swallowed by the per-backend fallback handler below.
    try:
        active_session.get_voice_preferences()
    except Exception as exc:
        console.print(f"[red]Invalid speech config: {_terminal_safe_text(exc)}[/red]")
        return False

    chunks = _split_for_speech(_speakable(text))
    while (backend := active_session.get_tts_backend()) is not None:
        try:
            synth_kwargs = active_session.synth_kwargs_for(backend, console)
            # Only the first chunk decides whether this backend works; once it
            # is playing, falling back would restart the reply from the top.
            first = active_session._synthesize(backend, chunks[0], synth_kwargs)
        except Exception as exc:
            voice_debug.emit("tts", "error", error=str(exc))
            console.print(
                f"[dim yellow]Voice backend "
                f"{getattr(backend, 'backend_id', '?')!r} failed: "
                f"{_terminal_safe_text(exc)}[/dim yellow]"
            )
            active_session.discard_tts_backend()
            continue
        interrupted = threading.Event()
        done = threading.Event()
        watcher = None
        detector = active_session.barge_in_detector()
        if detector is not None:
            watcher = threading.Thread(
                target=_watch_for_barge_in,
                args=(active_session, detector, text, done, interrupted),
                name="voice-barge-in",
                daemon=True,
            )
            watcher.start()
        try:
            _play_pipelined(
                backend,
                first,
                chunks[1:],
                synth_kwargs,
                console,
                play_wav,
                active_session,
                cancel=interrupted,
            )
        finally:
            done.set()
            if watcher is not None:
                # Its mic stream must be closed before the next recording opens.
                watcher.join(timeout=1.0)
        if interrupted.is_set():
            voice_debug.emit("play", "interrupted")
        return interrupted.is_set() and not active_session.silenced

    voice_debug.emit("tts", "error", error="No voice backend available")
    console.print(
        "[dim yellow]No TTS backend available — install kokoro: "
        "pip install kokoro[/dim yellow]"
    )
    return False


def _watch_for_barge_in(
    session: VoiceSession,
    detector: Any,
    reply: str,
    done: threading.Event,
    hit: threading.Event,
) -> None:
    """Listen for the wake word or a stop phrase while ``reply`` plays.

    Either one stops playback and sets ``hit``.
    """
    from openjarvis.speech.voice_io import stop_playback, wait_for_wake_word

    recent: deque[bytes] = deque(maxlen=_STOP_WINDOW_FRAMES)
    threading.Thread(
        target=_watch_for_stop_phrase,
        args=(session, reply, recent, done, hit),
        name="voice-stop-phrase",
        daemon=True,
    ).start()
    try:
        if wait_for_wake_word(
            detector,
            threshold=session.get_wake_threshold(),
            stop=done,
            stage="barge",
            on_audio=recent.append,
        ):
            hit.set()
            stop_playback()
    except Exception as exc:
        voice_debug.emit("barge", "error", error=str(exc))
        # A mic failure must not break playback; the reply just can't be cut off.
        logger.debug("Barge-in listener failed", exc_info=True)


def _watch_for_stop_phrase(
    session: VoiceSession,
    reply: str,
    recent: deque[bytes],
    done: threading.Event,
    hit: threading.Event,
) -> None:
    """Keep transcribing the latest audio; on a stop phrase, silence the reply."""
    from openjarvis.speech.voice_io import _frames_to_wav, stop_playback

    # The microphone hears the reply too, so its own words cannot silence it.
    phrases = [p for p in _STOP_PHRASES + _END_PHRASES if not _has_phrase(reply, p)]
    try:
        backend = session.get_stt_backend()
        # Local only: a cloud backend would be sent, and bill, every reply.
        if getattr(backend, "backend_id", "") != "faster-whisper":
            return
        while not done.wait(0.1) and not hit.is_set():
            frames = list(recent)
            if len(frames) < _STOP_WINDOW_FRAMES // 2:
                continue
            # No hint words: they make Whisper hear them in the reply's voice.
            heard = backend.transcribe(
                _frames_to_wav(frames, 16000),
                format="wav",
                language=session.get_stt_language(),
            ).text
            if done.is_set() or hit.is_set():
                return
            said = [p for p in phrases if _has_phrase(heard, p)]
            if said:
                voice_debug.emit("barge", "stop phrase", text=heard)
                session.ended = any(p in _END_PHRASES for p in said)
                session.silenced = True
                hit.set()
                stop_playback()
    except Exception as exc:
        voice_debug.emit("barge", "error", error=str(exc))
        logger.debug("Stop-phrase listener failed", exc_info=True)


def _has_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {' '.join(_plain_words(text).split())} "


def _speakable(text: str) -> str:
    """Reduce a markdown reply to the plain words a voice should say.

    Formatting symbols, link targets and code blocks are dropped; the terminal
    still shows them.
    """
    from markdown_it import MarkdownIt

    # Indented text and raw HTML blocks are more likely loose formatting from
    # the model than code, so they are kept as ordinary text.
    parser = MarkdownIt().enable("table").disable(["code", "html_block"])
    lines = []
    for token in parser.parse(text):
        if token.type != "inline":
            continue
        line = "".join(
            " " if child.type in ("softbreak", "hardbreak") else child.content
            for child in token.children or []
            if child.type != "html_inline"
        )
        line = re.sub(r"https?://\S+", "", line)
        line = re.sub(r"(?<=\d)\s*\*\s*(?=\d)", " times ", line)
        line = re.sub(r"[*`#|~]+", " ", line)
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
    # List items and headings rarely end in punctuation; without it the voice
    # would run them together.
    spoken = [
        line if line[-1] in ".!?…:;," else f"{line}." for line in lines[:-1]
    ] + lines[-1:]
    if not spoken and text.strip():
        return "The answer is on the screen."
    return " ".join(spoken)


def _split_for_speech(text: str) -> list[str]:
    """Split a reply into sentence-sized chunks for incremental playback."""
    chunks: list[str] = []
    pending = ""
    for sentence in _SENTENCE_BREAK.split(text.strip()):
        pending = f"{pending} {sentence}".strip()
        if len(pending) >= _MIN_SPEECH_CHUNK_CHARS:
            chunks.append(pending)
            pending = ""
    if pending:
        chunks.append(pending)
    if chunks:
        clause = _CLAUSE_BREAK.search(chunks[0], _MIN_SPEECH_CHUNK_CHARS)
        if clause and chunks[0][clause.end() :].strip():
            chunks[0:1] = [chunks[0][: clause.start()], chunks[0][clause.end() :]]
    return chunks or [text]


def _play_pipelined(
    backend: Any,
    first: Any,
    rest: list[str],
    synth_kwargs: dict[str, Any],
    console: Any,
    play_wav: Any,
    session: VoiceSession,
    *,
    cancel: threading.Event | None = None,
) -> None:
    """Play ``first`` while prefetching at most one subsequent chunk.

    Setting ``cancel`` (barge-in) stops before the next chunk plays.

    Cancellation prevents further synthesis. An already-running synchronous
    backend call may finish, so joining it on interruption is time-bounded.
    """
    results: queue.Queue[Any] = queue.Queue(maxsize=1)
    stop = threading.Event()
    finished = threading.Event()
    slots = threading.Semaphore(1)

    def synthesize_rest() -> None:
        try:
            for chunk in rest:
                while not stop.is_set():
                    if slots.acquire(timeout=0.05):
                        break
                else:
                    return
                if stop.is_set():
                    return
                try:
                    result = session._synthesize(
                        backend, chunk, synth_kwargs, cancel_event=stop
                    )
                except Exception as exc:
                    if not stop.is_set():
                        results.put(exc)
                    return
                if stop.is_set():
                    return
                # A slot is released only when the player consumes a result.
                results.put(result)
        finally:
            finished.set()

    producer = None
    if rest:
        producer = threading.Thread(
            target=synthesize_rest, name="voice-tts", daemon=True
        )
        producer.start()

    try:
        result = first
        for remaining in range(len(rest), -1, -1):
            if isinstance(result, Exception):
                voice_debug.emit("tts", "error", error=str(result))
                console.print(
                    f"[dim yellow]Voice playback stopped: "
                    f"{_terminal_safe_text(result)}[/dim yellow]"
                )
                return
            if cancel is not None and cancel.is_set():
                return
            if result.audio:
                voice_debug.emit("play", "start")
                started = time.perf_counter()
                play_wav(result.audio, sample_rate=result.sample_rate)
                voice_debug.emit("play", "done", ms=voice_debug.ms_since(started))
            if remaining and not (cancel is not None and cancel.is_set()):
                while True:
                    try:
                        result = results.get(timeout=0.05)
                    except queue.Empty:
                        if finished.is_set() and results.empty():
                            raise RuntimeError(
                                "Speech synthesis ended before the next audio chunk"
                            ) from None
                    else:
                        slots.release()
                        break
    except Exception as exc:
        voice_debug.emit("play", "error", error=str(exc))
        console.print(
            "[dim yellow]Voice playback failed: "
            f"{_terminal_safe_text(exc)}[/dim yellow]"
        )
    finally:
        stop.set()
        slots.release()
        if producer is not None:
            producer.join(timeout=0.25)


__all__ = ["VOICE_EXIT", "VoiceSession", "read_voice_input", "record_voice", "speak"]
