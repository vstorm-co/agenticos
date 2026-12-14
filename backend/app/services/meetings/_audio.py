"""Recording the call's audio inside the bot's own tab, a minute at a time.

The sandbox's Chromium has no sound card and nothing to capture the screen
with, but the page itself receives every other participant's voice as WebRTC
tracks. :data:`CAPTURE_JS` runs before the meeting's own scripts in every
document of the tab and remembers each remote audio track the page's peer
connections receive. Once the bot has been let in and its notice is in the
chat, :data:`START_JS` mixes those tracks into one stream and records it with
`MediaRecorder`; each recorder covers about a minute and is stopped only when
:func:`drain_js` asks, so every segment is a whole WebM file with its own
header that a speech-to-text provider can read on its own. The bot's clock, not
a timer in the page, decides when a minute is up: a tab's timers may be
throttled, the bot's loop is not.

Nothing is played and nothing is sent: the bot's microphone stays off, and the
recording only ever leaves the page through :func:`drain_js` and :data:`STOP_JS`
as base64 the job reads.
"""

import base64
import binascii
from dataclasses import dataclass
from datetime import UTC, datetime

SEGMENT_SECONDS = 60
"""How much audio one stored segment holds."""

MAX_SEGMENT_BYTES = 8 * 1024 * 1024
"""A minute of Opus at the recorder's 32 kbit/s is about 240 KB; anything near this is no such minute."""

CAPTURE_JS = r"""
(() => {
  if (window.__agenticosAudio) return;
  const tracks = [];
  const state = { ctx: null, dest: null, joined: new Set(), recorder: null, ready: [], type: '' };
  const connect = (track) => {
    if (!state.dest || state.joined.has(track) || track.readyState !== 'live') return;
    try {
      state.ctx.createMediaStreamSource(new MediaStream([track])).connect(state.dest);
      state.joined.add(track);
    } catch (error) {}
  };
  // A track that arrives while recording is mixed in at once, so its first words are
  // kept; the sweep on each drain only catches one this missed.
  const remember = (track) => {
    if (!track || track.kind !== 'audio') return;
    if (!tracks.includes(track)) tracks.push(track);
    connect(track);
  };
  for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection']) {
    const Native = window[name];
    if (!Native || Native.__agenticosWrapped) continue;
    const Wrapped = function (...args) {
      const pc = new Native(...args);
      pc.addEventListener('track', (event) => remember(event.track));
      return pc;
    };
    Wrapped.prototype = Native.prototype;
    Object.setPrototypeOf(Wrapped, Native);
    Wrapped.__agenticosWrapped = true;
    window[name] = Wrapped;
  }
  const fromElements = () => {
    for (const el of document.querySelectorAll('audio, video')) {
      const stream = el.srcObject;
      if (stream && typeof stream.getAudioTracks === 'function') stream.getAudioTracks().forEach(remember);
    }
  };
  const join = () => {
    fromElements();
    tracks.forEach(connect);
  };
  const encode = (blob) => new Promise((resolve) => {
    const reader = new FileReader();
    reader.onloadend = () => resolve(String(reader.result || '').split(',', 2)[1] || '');
    reader.onerror = () => resolve('');
    reader.readAsDataURL(blob);
  });
  const record = () => {
    const recorder = new MediaRecorder(state.dest.stream, { mimeType: state.type, audioBitsPerSecond: 32000 });
    const chunks = [];
    const started = Date.now();
    recorder.ondataavailable = (event) => { if (event.data && event.data.size) chunks.push(event.data); };
    recorder.done = new Promise((resolve) => {
      recorder.onstop = async () => {
        const blob = new Blob(chunks, { type: state.type });
        if (blob.size) {
          const data = await encode(blob);
          if (data) state.ready.push({ data, mime: state.type, started, duration: Date.now() - started });
        }
        resolve();
      };
    });
    recorder.started = started;
    recorder.start();
    state.recorder = recorder;
  };
  const take = () => state.ready.splice(0, state.ready.length);
  window.__agenticosAudio = {
    start() {
      if (state.recorder) return true;
      const Context = window.AudioContext || window.webkitAudioContext;
      if (!Context || !window.MediaRecorder) return false;
      state.type = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus']
        .find((type) => MediaRecorder.isTypeSupported(type)) || '';
      if (!state.type) return false;
      state.ctx = new Context();
      state.dest = state.ctx.createMediaStreamDestination();
      state.ctx.resume().catch(() => {});
      join();
      record();
      return true;
    },
    drain(segmentMs) {
      if (!state.recorder) return [];
      join();
      if (state.ctx.state === 'suspended') state.ctx.resume().catch(() => {});
      if (Date.now() - state.recorder.started >= segmentMs) {
        const finished = state.recorder;
        record();
        finished.stop();
      }
      return take();
    },
    async stop() {
      const last = state.recorder;
      if (!last) return take();
      state.recorder = null;
      last.stop();
      await Promise.race([last.done, new Promise((resolve) => setTimeout(resolve, 3000))]);
      return take();
    },
  };
})()
"""
"""Installed in every new document of the bot's tab, before the meeting's own scripts."""

START_JS = "window.__agenticosAudio ? window.__agenticosAudio.start() : false"
STOP_JS = "window.__agenticosAudio ? window.__agenticosAudio.stop() : []"


def drain_js(segment_seconds: int = SEGMENT_SECONDS) -> str:
    """Take the finished segments, first cutting the current one once it is `segment_seconds` long."""
    return (
        f"window.__agenticosAudio ? window.__agenticosAudio.drain({segment_seconds * 1000}) : null"
    )


@dataclass(frozen=True)
class AudioClip:
    """One recorded segment, as the page handed it over."""

    content: bytes
    mime_type: str
    started_at: datetime
    duration_ms: int


def clips(value: object) -> list[AudioClip]:
    """The segments in what :func:`drain_js` or :data:`STOP_JS` returned; anything malformed is skipped."""
    found: list[AudioClip] = []
    for entry in value if isinstance(value, list) else ():
        if not isinstance(entry, dict):
            continue
        data, mime, started, duration = (
            entry.get("data"),
            entry.get("mime"),
            entry.get("started"),
            entry.get("duration"),
        )
        if not (
            isinstance(data, str)
            and isinstance(mime, str)
            and mime.startswith("audio/")
            and isinstance(started, int | float)
            and not isinstance(started, bool)
            and isinstance(duration, int | float)
            and not isinstance(duration, bool)
            and duration >= 0
            and len(data) <= MAX_SEGMENT_BYTES * 4 // 3 + 4
        ):
            continue
        try:
            content = base64.b64decode(data, validate=True)
            started_at = datetime.fromtimestamp(started / 1000, tz=UTC)
        except binascii.Error, ValueError, OverflowError, OSError:
            continue
        if content:
            found.append(
                AudioClip(
                    content=content,
                    mime_type=mime,
                    started_at=started_at,
                    duration_ms=int(duration),
                )
            )
    return found
