"""The bot's camera: its agent's blob, animated, with what the bot is doing under it (#2093).

The sandbox's Chromium has no camera or microphone. Before the meeting's first
document the tab is given :func:`camera_js`, which answers the page's
`getUserMedia` with a canvas the script draws on and a silent microphone, so
the call shows the agent's own avatar - the console's blob, seeded the same way
from the agent's slug and colour - instead of a black tile. Nothing real is
ever captured: the page never reaches a device. The bot tells the drawing what
it is doing with :func:`status_js`, and the label under the blob follows.
"""

import json
from dataclasses import asdict, dataclass
from enum import StrEnum


class BotStatus(StrEnum):
    WAITING = "waiting"
    LISTENING = "listening"
    THINKING = "thinking"
    ANSWERING = "answering"


LABELS: dict[BotStatus, str] = {
    BotStatus.WAITING: "Waiting to be let in",
    BotStatus.LISTENING: "Listening",
    BotStatus.THINKING: "Thinking",
    BotStatus.ANSWERING: "Answering in the chat",
}

# The console's blob (`frontend/src/lib/avatar-blob.ts`), path for path, so the
# agent in the call is the creature its members know from the console.
BODY = (
    "M84.91 51.44C84.91 71.47 72.07 83.63 50.89 83.63C29.72 83.63 16.87 71.47 16.87 51.44"
    "C16.87 31.41 29.72 19.26 50.89 19.26C72.07 19.26 84.91 31.41 84.91 51.44Z"
)
LEFT_EYE = (
    "M47.24 45.43C47.13 52.95 46.91 53.47 43.77 53.42C40.64 53.37 40.43 52.85 40.54 45.34"
    "C40.65 37.82 40.87 37.3 44.01 37.35C47.14 37.4 47.35 37.92 47.24 45.43Z"
)
RIGHT_EYE = (
    "M65.15 45.55C65.37 54.87 65.14 55.52 61.7 55.6C58.26 55.68 58 55.04 57.79 45.72"
    "C57.57 36.41 57.79 35.76 61.24 35.68C64.68 35.59 64.93 36.24 65.15 45.55Z"
)
SHEEN = "M30 34c5-8 14-11 21-11-9 3-15 8-18 16z"

DUSK_PASTELS = ("#bbd1ff", "#c7b8ff", "#9db4ff", "#f3c6e3", "#ffd2b8", "#a8e6d6")
"""The colours a seed picks from when nobody chose one, as the console's `DUSK_PASTELS`."""

SLOT_COLORS = (
    "oklch(86% 0.085 265)",
    "oklch(85% 0.09 300)",
    "oklch(84% 0.095 330)",
    "oklch(83% 0.1 20)",
    "oklch(86% 0.1 55)",
    "oklch(89% 0.11 95)",
    "oklch(87% 0.1 140)",
    "oklch(86% 0.08 175)",
    "oklch(85% 0.08 205)",
    "oklch(85% 0.085 240)",
)
"""The console's `--avatar-1` to `--avatar-10`, the colours a member can choose for an agent."""

_SCALE_X = (1, 0.9, 1.08, 0.96, 1.04)
_SCALE_Y = (1, 1.08, 0.92, 1.03, 0.96)
_EYE_SHIFT = (0, -3, 3, -1.5, 1.5)


@dataclass(frozen=True)
class Avatar:
    """How the agent's blob looks: its colour, how squashed it is, where its eyes sit."""

    body: str
    scale_x: float
    scale_y: float
    eye_shift: float


def _hash(seed: str) -> int:
    """FNV-1a over UTF-16 code units, as the console's `hash`, so both pick the same blob."""
    h = 2166136261
    units = seed.encode("utf-16-le")
    for at in range(0, len(units), 2):
        h ^= units[at] | units[at + 1] << 8
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def avatar_for(slug: str, color_slot: int | None) -> Avatar:
    """The blob the console draws for an agent with this slug and chosen colour slot."""
    h = _hash(slug)
    if color_slot is not None and 1 <= color_slot <= len(SLOT_COLORS):
        body = SLOT_COLORS[color_slot - 1]
    else:
        body = DUSK_PASTELS[h % len(DUSK_PASTELS)]
    return Avatar(
        body=body,
        scale_x=_SCALE_X[h % 5],
        scale_y=_SCALE_Y[(h >> 3) % 5],
        eye_shift=_EYE_SHIFT[(h >> 5) % 5],
    )


_CAMERA_JS = r"""
((spec) => {
  if (window.__agenticosCamera) return;
  const W = 640, H = 360, FPS = 15;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const g = canvas.getContext('2d');
  const body = new Path2D(spec.paths.body), sheen = new Path2D(spec.paths.sheen);
  const leftEye = new Path2D(spec.paths.left), rightEye = new Path2D(spec.paths.right);
  const tones = { waiting: '#9aa0ab', listening: '#2fb36d', thinking: '#e0a43a', answering: '#7c6cf0' };
  let status = 'waiting';
  try { status = sessionStorage.getItem('agenticosCameraStatus') || status; } catch (error) {}
  const started = performance.now();

  const pill = (text, color, y) => {
    g.font = '600 22px system-ui, -apple-system, "Segoe UI", sans-serif';
    const width = g.measureText(text).width + 64;
    const x = (W - width) / 2, h = 44, r = 22;
    g.fillStyle = 'rgba(11, 15, 24, 0.82)';
    g.beginPath();
    g.roundRect(x, y, width, h, r);
    g.fill();
    g.fillStyle = color;
    g.beginPath();
    g.arc(x + 26, y + h / 2, 6, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = '#ffffff';
    g.textBaseline = 'middle';
    g.fillText(text, x + 42, y + h / 2 + 1);
  };

  const dots = (cx, cy, t, color) => {
    for (let i = 0; i < 3; i++) {
      const lift = Math.max(0, Math.sin(t * 6 - i * 0.7));
      g.fillStyle = color;
      g.globalAlpha = 0.45 + 0.55 * lift;
      g.beginPath();
      g.arc(cx + (i - 1) * 16, cy - lift * 6, 5.5, 0, Math.PI * 2);
      g.fill();
    }
    g.globalAlpha = 1;
  };

  const draw = () => {
    const t = (performance.now() - started) / 1000;
    const tone = tones[status] || tones.waiting;
    g.fillStyle = '#f5f5f7';
    g.fillRect(0, 0, W, H);
    g.fillStyle = spec.body;
    g.globalAlpha = 0.3;
    g.fillRect(0, 0, W, H);
    g.globalAlpha = 1;

    const size = 190;
    const speed = status === 'answering' ? 5 : status === 'thinking' ? 2.2 : 1.6;
    const bob = Math.sin(t * speed) * (status === 'answering' ? 7 : 4);
    const squash = 1 + Math.sin(t * speed * 2) * (status === 'answering' ? 0.035 : 0.015);
    const cx = W / 2, cy = 150 + bob;

    if (status === 'listening') {
      for (let i = 0; i < 2; i++) {
        const phase = (t * 0.6 + i / 2) % 1;
        g.strokeStyle = tone;
        g.globalAlpha = 0.35 * (1 - phase);
        g.lineWidth = 3;
        g.beginPath();
        g.arc(cx, 150, size * 0.42 + phase * 60, 0, Math.PI * 2);
        g.stroke();
      }
      g.globalAlpha = 1;
    }

    g.save();
    g.translate(cx, cy);
    g.scale((size / 100) * spec.scale_x * (2 - squash), (size / 100) * spec.scale_y * squash);
    g.translate(-50.9, -51.4);
    g.fillStyle = spec.body;
    g.fill(body);
    g.fillStyle = 'rgba(255, 255, 255, 0.4)';
    g.fill(sheen);
    const blink = (t % 4.2) < 0.14 ? 0.12 : 1;
    const look = status === 'thinking' ? [1.5 + Math.sin(t * 1.3), -2.5] : [0, 0];
    g.translate(spec.eye_shift + look[0], look[1]);
    g.translate(52.85, 45.5);
    g.scale(1.12, 1.12 * blink);
    g.translate(-52.85, -45.5);
    g.fillStyle = '#0b0f18';
    g.fill(leftEye);
    g.fill(rightEye);
    g.restore();

    if (status === 'thinking' || status === 'answering') dots(cx + size * 0.42, 62 + bob, t, tone);
    pill(spec.labels[status] || '', tone, H - 74);
  };
  draw();
  setInterval(draw, 1000 / FPS);

  let quiet = null;
  const silence = () => {
    if (quiet && quiet.readyState === 'live') return quiet.clone();
    const Context = window.AudioContext || window.webkitAudioContext;
    const audio = new Context();
    const gain = audio.createGain();
    gain.gain.value = 0;
    const source = audio.createConstantSource();
    const out = audio.createMediaStreamDestination();
    source.connect(gain).connect(out);
    source.start();
    quiet = out.stream.getAudioTracks()[0];
    return quiet.clone();
  };
  const devices = navigator.mediaDevices;
  if (devices) {
    devices.getUserMedia = async (constraints) => {
      const tracks = [];
      if (constraints && constraints.video) tracks.push(canvas.captureStream(FPS).getVideoTracks()[0]);
      if (constraints && constraints.audio) tracks.push(silence());
      return new MediaStream(tracks);
    };
    devices.enumerateDevices = async () => [
      { deviceId: 'agenticos-camera', groupId: 'agenticos', kind: 'videoinput', label: spec.name, toJSON() { return this; } },
      { deviceId: 'agenticos-microphone', groupId: 'agenticos', kind: 'audioinput', label: spec.name, toJSON() { return this; } },
    ];
  }
  window.__agenticosCamera = {
    set(next) {
      status = next;
      try { sessionStorage.setItem('agenticosCameraStatus', next); } catch (error) {}
      return true;
    },
  };
})
"""


def camera_js(avatar: Avatar, name: str) -> str:
    """The script that gives the tab the agent's animated blob as its camera, for every document."""
    spec = {
        **asdict(avatar),
        "name": name,
        "labels": {status.value: label for status, label in LABELS.items()},
        "paths": {"body": BODY, "sheen": SHEEN, "left": LEFT_EYE, "right": RIGHT_EYE},
    }
    return f"{_CAMERA_JS.strip()}({json.dumps(spec)})"


def status_js(status: BotStatus) -> str:
    """Tell the camera what the bot is doing; true once it is drawing it."""
    return (
        f"!!(window.__agenticosCamera && window.__agenticosCamera.set({json.dumps(status.value)}))"
    )
