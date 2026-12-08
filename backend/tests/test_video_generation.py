"""Making a video through each provider, and what a failed or slow job may say.

Every provider is answered by a `MockTransport` routing on method and path, so
these pin the request each one is sent - the key in a header, never to a storage
host - the job each is polled for, and what is made of the answer: the clip's
bytes fetched before the address expires, and a refusal that never carries the
provider's own words.
"""

import asyncio
import base64
import json
import logging
import re
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Never
from unittest.mock import patch

import anyio
import httpx
import httpx2
import pytest

from app.core.pinned_http import PinnedAsyncClient
from app.services import video_models
from app.services.video_generation import (
    FirstFrame,
    VideoFailure,
    VideoProviderError,
    generate_video,
)
from app.services.video_generation import clients as clients_module
from app.services.video_generation import generation as generation_module

pytestmark = pytest.mark.anyio

KEY = "sk-video-secret"
MP4 = b"\x00\x00\x00\x20ftypisom-video"
PNG = FirstFrame(data=b"\x89PNG-frame", mime_type="image/png")

Route = Callable[[httpx.Request], httpx.Response]

REAL_PAUSE = clients_module._pause
"""Kept before the fixture below makes every pause instant."""


@pytest.fixture(autouse=True)
def _instant_polls(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(clients_module, "_pause", no_wait)


@contextmanager
def _answering(
    routes: dict[tuple[str, str], Route | list[Route]],
    *,
    dns: dict[str, str] | None = None,
    pinned_requests: list[httpx2.Request] | None = None,
) -> Generator[list[httpx.Request]]:
    """Answer each (method, path) from `routes`; a list answers in turn."""
    seen: list[httpx.Request] = []
    real = httpx.AsyncClient

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        route = routes[(request.method, request.url.path)]
        if isinstance(route, list):
            return route.pop(0)(request)
        return route(request)

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handle)
        return real(*args, **kwargs)

    def resolve(host: str, port: int, **_kwargs: object) -> list[tuple[object, ...]]:
        ip = (dns or {}).get(host, "93.184.216.34")
        return [(2, 1, 6, "", (ip, port))]

    def pinned_response(request: httpx2.Request) -> httpx2.Response:
        if pinned_requests is not None:
            pinned_requests.append(request)
        original = request.url.copy_with(host=request.headers["host"])
        answered = handle(
            httpx.Request(request.method, str(original), headers=dict(request.headers))
        )
        return httpx2.Response(
            answered.status_code, headers=dict(answered.headers), content=answered.content
        )

    def storage(*, timeout: httpx2.Timeout) -> PinnedAsyncClient:
        return PinnedAsyncClient(timeout=timeout, transport=httpx2.MockTransport(pinned_response))

    with (
        patch.object(generation_module.httpx, "AsyncClient", client),
        patch.object(clients_module, "PinnedAsyncClient", storage),
        patch("app.core.sanitize.socket.getaddrinfo", resolve),
    ):
        yield seen


def _json(payload: object, status: int = 200) -> Route:
    return lambda _request: httpx.Response(status, json=payload)


def _redirect(location: str) -> Route:
    return lambda _request: httpx.Response(302, headers={"location": location})


UNBUILDABLE = pytest.mark.parametrize(
    "location",
    ["https://xn--/elsewhere", "/" + "a" * 65530],
    ids=["undecodable host", "too long once resolved"],
)
"""Redirect addresses httpx fails to build - it builds one even when it does not
follow it. The long one parses, and passes the length limit only once resolved
against the request's address."""

DEEP = "[" * 100_000 + "]" * 100_000
"""JSON nested past the parser's recursion limit."""


def _bytes(body: bytes = MP4, status: int = 200) -> Route:
    return lambda _request: httpx.Response(status, content=body)


def _provider(provider_id: str) -> video_models.VideoProvider:
    entry = video_models.by_provider(provider_id)
    assert entry is not None
    return entry


async def _make(provider_id: str, model: str, **overrides: Any):
    request: dict[str, Any] = {
        "prompt": "A red bicycle in the rain.",
        "resolution": "720p",
        "aspect_ratio": "16:9",
        "api_key": KEY,
        "timeout_seconds": 600.0,
    }
    return await generate_video(_provider(provider_id), model=model, **{**request, **overrides})


def _body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content)


class TestGemini:
    BASE = "/v1beta"

    def _answer(self, content: dict[str, object]) -> Route:
        return _json(
            {"steps": [{"type": "thought"}, {"type": "model_output", "content": [content]}]}
        )

    async def test_a_clip_made_after_the_deadline_is_still_fetched(self):
        """The interaction has made and billed the clip; with nothing to withdraw,
        its file is read rather than given up on."""
        made = self._answer(
            {
                "type": "video",
                "uri": "https://generativelanguage.googleapis.com/v1beta/files/abc123:download?alt=media",
            }
        )

        def late(request: httpx.Request) -> httpx.Response:
            time.sleep(0.1)
            return made(request)

        routes = {
            ("POST", f"{self.BASE}/interactions"): late,
            ("GET", f"{self.BASE}/files/abc123"): _json({"state": "ACTIVE"}),
            ("GET", f"{self.BASE}/files/abc123:download"): _bytes(),
        }
        stages: list[str] = []
        with _answering(routes):
            clip = await _make(
                "google", "gemini-omni-1.1-flash", timeout_seconds=0.05, reached=stages.append
            )

        assert clip.data == MP4
        assert stages == ["submitted", "made"]

    async def test_asks_for_a_file_then_downloads_it_with_the_key(self):
        routes = {
            ("POST", f"{self.BASE}/interactions"): self._answer(
                {
                    "type": "video",
                    "uri": "https://generativelanguage.googleapis.com/v1beta/files/abc123:download?alt=media",
                }
            ),
            ("GET", f"{self.BASE}/files/abc123"): [
                _json({"state": "PROCESSING"}),
                _json({"state": "ACTIVE"}),
            ],
            ("GET", f"{self.BASE}/files/abc123:download"): _bytes(),
        }
        with _answering(routes) as seen:
            clip = await _make("google", "gemini-omni-1.1-flash", duration=5, audio=False)

        submit = seen[0]
        assert submit.headers["x-goog-api-key"] == KEY
        assert _body(submit) == {
            "model": "gemini-omni-1.1-flash",
            "input": "A red bicycle in the rain.",
            "response_format": {
                "type": "video",
                "aspect_ratio": "16:9",
                "resolution": "720p",
                "delivery": "uri",
            },
            "background": False,
            "store": True,
            "stream": False,
        }
        assert seen[-1].headers["x-goog-api-key"] == KEY
        assert (clip.data, clip.seconds) == (MP4, None)

    async def test_an_image_goes_first_as_base64_without_a_data_prefix(self):
        routes = {
            ("POST", f"{self.BASE}/interactions"): self._answer(
                {"type": "video", "data": base64.b64encode(MP4).decode()}
            )
        }
        with _answering(routes) as seen:
            clip = await _make("google", "gemini-omni-1.1-flash", first_frame=PNG)

        assert _body(seen[0])["input"] == [
            {
                "type": "image",
                "data": base64.b64encode(PNG.data).decode(),
                "mime_type": "image/png",
            },
            {"type": "text", "text": "<FIRST_FRAME> A red bicycle in the rain."},
        ]
        assert clip.data == MP4

    @pytest.mark.parametrize(
        "content",
        [
            {"type": "text", "text": "no"},
            {"type": "video", "data": "*"},
            {"type": "video", "uri": "https://x/nope"},
        ],
        ids=["no video", "not base64", "no file id"],
    )
    async def test_an_answer_with_no_usable_video_is_unavailable(self, content):
        with (
            _answering({("POST", f"{self.BASE}/interactions"): self._answer(content)}),
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("google", "gemini-omni-1.1-flash")

        assert caught.value.failure is VideoFailure.UNAVAILABLE

    async def test_a_failed_file_is_unavailable(self):
        routes = {
            ("POST", f"{self.BASE}/interactions"): self._answer(
                {"type": "video", "uri": "/v1beta/files/f1"}
            ),
            ("GET", f"{self.BASE}/files/f1"): _json({"state": "FAILED"}),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("google", "gemini-omni-1.1-flash")

        assert caught.value.failure is VideoFailure.UNAVAILABLE


class TestBytePlus:
    TASKS = "/api/v3/contents/generations/tasks"

    async def test_parameters_go_as_fields_and_the_clip_comes_from_the_unsigned_address(self):
        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-1"}),
            ("GET", f"{self.TASKS}/cgt-1"): [
                _json({"status": "queued"}),
                _json({"status": "running"}),
                _json(
                    {
                        "status": "succeeded",
                        "content": {"video_url": "https://tos.example/v.mp4"},
                        "duration": 5,
                    }
                ),
            ],
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            clip = await _make("byteplus", "dreamina-seedance-2-0-260128", duration=5, audio=False)

        assert seen[0].headers["authorization"] == f"Bearer {KEY}"
        assert _body(seen[0]) == {
            "model": "dreamina-seedance-2-0-260128",
            "content": [{"type": "text", "text": "A red bicycle in the rain."}],
            "resolution": "720p",
            "ratio": "16:9",
            "watermark": False,
            "duration": 5,
            "generate_audio": False,
        }
        download = seen[-1]
        assert download.url.host == "tos.example"
        assert "authorization" not in download.headers
        assert (clip.data, clip.seconds) == (MP4, 5.0)

    async def test_seedance_2_5_starts_from_an_image_at_the_images_own_shape(self):
        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-2"}),
            ("GET", f"{self.TASKS}/cgt-2"): _json(
                {"status": "succeeded", "content": {"video_url": "https://tos.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            clip = await _make("byteplus", "dreamina-seedance-2-5-260628", first_frame=PNG)

        body = _body(seen[0])
        assert body["ratio"] == "adaptive"
        assert body["content"][1] == {
            "type": "image_url",
            "image_url": {"url": PNG.data_uri()},
            "role": "first_frame",
        }
        assert "duration" not in body and "generate_audio" not in body
        assert clip.seconds is None

    async def test_an_older_seedance_keeps_the_chosen_ratio_with_an_image(self):
        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-3"}),
            ("GET", f"{self.TASKS}/cgt-3"): _json(
                {"status": "succeeded", "content": {"video_url": "https://tos.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            await _make(
                "byteplus", "dreamina-seedance-2-0-260128", first_frame=PNG, aspect_ratio="9:16"
            )

        assert _body(seen[0])["ratio"] == "9:16"

    @pytest.mark.parametrize(
        ("task", "failure"),
        [
            (
                {"status": "failed", "error": {"code": "OutputVideoSensitiveContentDetected"}},
                VideoFailure.POLICY,
            ),
            ({"status": "failed", "error": {"code": "InvalidParameter"}}, VideoFailure.REJECTED),
            ({"status": "expired", "error": None}, VideoFailure.UNAVAILABLE),
            ({"status": "succeeded", "content": {}}, VideoFailure.UNAVAILABLE),
        ],
        ids=["policy", "parameter", "expired", "no address"],
    )
    async def test_a_settled_task_that_is_not_a_clip(self, task, failure):
        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-4"}),
            ("GET", f"{self.TASKS}/cgt-4"): _json(task),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("byteplus", "dreamina-seedance-2-0-260128")

        assert caught.value.failure is failure

    async def test_a_task_past_the_deadline_is_cancelled_and_times_out(self):
        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-5"}),
            ("GET", f"{self.TASKS}/cgt-5"): _json({"status": "queued"}),
            ("DELETE", f"{self.TASKS}/cgt-5"): lambda _r: httpx.Response(204),
        }
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("byteplus", "dreamina-seedance-2-0-260128", timeout_seconds=1.0)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert seen[-1].method == "DELETE"
        assert seen[-1].headers["authorization"] == f"Bearer {KEY}"

    async def test_a_call_cancelled_mid_job_cancels_the_task_too(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """A run that went away leaves no queued task billing for nobody."""
        # An instant pause never yields, so the cancel would never be delivered.
        monkeypatch.setattr(clients_module, "_pause", lambda _seconds: anyio.sleep(0.01))
        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-9"}),
            ("GET", f"{self.TASKS}/cgt-9"): _json({"status": "queued"}),
            ("DELETE", f"{self.TASKS}/cgt-9"): lambda _r: httpx.Response(204),
        }
        with _answering(routes) as seen, anyio.move_on_after(0.2):
            await _make("byteplus", "dreamina-seedance-2-0-260128")

        assert seen[-1].method == "DELETE"

    @pytest.mark.parametrize(
        "redirect",
        [None, "https://xn--/elsewhere", "/" + "a" * 65530],
        ids=["unreachable", "undecodable host", "too long once resolved"],
    )
    async def test_a_cancel_that_fails_still_times_out(self, redirect):
        def unreachable(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down", request=request)

        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-6"}),
            ("GET", f"{self.TASKS}/cgt-6"): _json({"status": "running"}),
            ("DELETE", f"{self.TASKS}/cgt-6"): (_redirect(redirect) if redirect else unreachable),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("byteplus", "dreamina-seedance-2-0-260128", timeout_seconds=1.0)

        assert caught.value.failure is VideoFailure.TIMED_OUT

    async def test_a_create_answer_without_an_id_is_unavailable(self):
        with (
            _answering({("POST", self.TASKS): _json({})}),
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("byteplus", "dreamina-seedance-2-0-260128")

        assert caught.value.failure is VideoFailure.UNAVAILABLE

    async def test_a_length_past_a_floats_range_is_no_length(self):
        """JSON holds integers of any size; the clip, made and paid for, still arrives."""
        routes = {
            ("POST", self.TASKS): _json({"id": "cgt-1"}),
            ("GET", f"{self.TASKS}/cgt-1"): _json(
                {
                    "status": "succeeded",
                    "content": {"video_url": "https://tos.example/v.mp4"},
                    "duration": 10**400,
                }
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes):
            clip = await _make("byteplus", "dreamina-seedance-2-0-260128", duration=5)

        assert clip.seconds is None

    async def test_a_cookie_no_header_can_carry_is_not_sent_back(self):
        """A cookie from the submission's answer would fail every poll as it is built."""

        def accepted(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"id": "cgt-1"},
                headers=[(b"set-cookie", "s=kłucz; Path=/".encode())],
            )

        routes = {
            ("POST", self.TASKS): accepted,
            ("GET", f"{self.TASKS}/cgt-1"): _json(
                {"status": "succeeded", "content": {"video_url": "https://tos.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            clip = await _make("byteplus", "dreamina-seedance-2-0-260128", duration=5)

        assert clip.data and all("cookie" not in request.headers for request in seen)


class TestXai:
    async def test_a_text_clip_takes_the_ratio_and_an_image_clip_does_not(self):
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r1"}),
            ("GET", "/v1/videos/r1"): [
                _json({"status": "pending"}),
                _json(
                    {
                        "status": "done",
                        "video": {"url": "https://vidgen.example/v.mp4", "duration": 8},
                    }
                ),
            ],
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            clip = await _make("xai", "grok-imagine-video-1.5", duration=8)

        assert _body(seen[0]) == {
            "model": "grok-imagine-video-1.5",
            "prompt": "A red bicycle in the rain.",
            "resolution": "720p",
            "duration": 8,
            "aspect_ratio": "16:9",
        }
        assert "authorization" not in seen[-1].headers
        assert (clip.data, clip.seconds) == (MP4, 8.0)

        routes[("GET", "/v1/videos/r1")] = _json(
            {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
        )
        with _answering(routes) as seen:
            clip = await _make("xai", "grok-imagine-video-1.5-lite", first_frame=PNG)

        body = _body(seen[0])
        assert body["image"] == {"url": PNG.data_uri()}
        assert "aspect_ratio" not in body and "duration" not in body
        assert clip.seconds is None

    @pytest.mark.parametrize(
        "job",
        [
            {"status": "done", "video": []},
            {"status": "done", "video": "v.mp4"},
            {"status": "done", "video": 1},
            {"status": "done", "video": None},
            {"status": "done"},
        ],
        ids=["list", "string", "number", "null", "missing"],
    )
    async def test_a_done_job_whose_video_cannot_be_read_leaves_the_job_unknown(self, job):
        """Done, the job may be billed: it is booked as lost, not as one that made
        nothing, nor as one made and then not fetched."""
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r4"}),
            ("GET", "/v1/videos/r4"): _json(job),
        }
        stages: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5", reached=stages.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert stages == ["submitted", "sent"]

    async def test_sound_is_sent_when_the_call_chose_it(self):
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r3"}),
            ("GET", "/v1/videos/r3"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            await _make("xai", "grok-imagine-video-1.5", audio=False)

        assert _body(seen[0])["generate_audio"] is False

    @pytest.mark.parametrize(
        ("job", "failure"),
        [
            (
                {"status": "done", "video": {"url": "", "respect_moderation": False}},
                VideoFailure.POLICY,
            ),
            (
                # Withheld with the address still there: xAI says to check the flag
                # before using it, so it is not downloaded.
                {
                    "status": "done",
                    "video": {"url": "https://vidgen.example/v.mp4", "respect_moderation": False},
                },
                VideoFailure.POLICY,
            ),
            (
                {"status": "failed", "error": {"code": "permission_denied"}},
                VideoFailure.CREDENTIALS,
            ),
            ({"status": "failed", "error": {"code": "invalid_argument"}}, VideoFailure.REJECTED),
            (
                {"status": "failed", "error": {"code": "service_unavailable"}},
                VideoFailure.UNAVAILABLE,
            ),
            ({"status": "failed"}, VideoFailure.UNAVAILABLE),
        ],
        ids=[
            "withheld by moderation",
            "flagged with an address",
            "key",
            "argument",
            "down",
            "no error",
        ],
    )
    async def test_a_settled_job_that_is_not_a_clip(self, job, failure):
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r2"}),
            ("GET", "/v1/videos/r2"): _json(job),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is failure

    async def test_a_job_past_the_deadline_times_out_with_nothing_to_cancel(self):
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r3"}),
            ("GET", "/v1/videos/r3"): _json({"status": "pending"}),
        }
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5", timeout_seconds=1.0)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert all(request.method != "DELETE" for request in seen)

    async def test_a_create_answer_without_an_id_is_unavailable(self):
        with (
            _answering({("POST", "/v1/videos/generations"): _json({"id": "wrong-field"})}),
            pytest.raises(VideoProviderError),
        ):
            await _make("xai", "grok-imagine-video-1.5")


class TestAlibaba:
    SUBMIT = "/api/v1/services/aigc/video-generation/video-synthesis"

    async def test_a_workspace_binding_is_called_at_its_own_host(self):
        routes = {
            ("POST", self.SUBMIT): _json({"output": {"task_id": "t1"}}),
            ("GET", "/api/v1/tasks/t1"): _json(
                {"output": {"task_status": "SUCCEEDED", "video_url": "https://oss.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            await _make(
                "alibaba",
                "wan3.0-video",
                base_url="https://ws-1a2b.us-east-1.maas.aliyuncs.com/api/v1",
            )

        assert [request.url.host for request in seen[:2]] == [
            "ws-1a2b.us-east-1.maas.aliyuncs.com"
        ] * 2

    async def test_asks_asynchronously_with_an_upper_case_resolution(self):
        routes = {
            ("POST", self.SUBMIT): _json({"output": {"task_id": "t1", "task_status": "PENDING"}}),
            ("GET", "/api/v1/tasks/t1"): [
                _json({"output": {"task_status": "RUNNING"}}),
                _json(
                    {
                        "output": {
                            "task_status": "SUCCEEDED",
                            "video_url": "https://oss.example/v.mp4",
                        },
                        "usage": {"output_video_duration": 5.0},
                    }
                ),
            ],
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            clip = await _make("alibaba", "wan3.0-video", duration=5, audio=True, first_frame=PNG)

        submit = seen[0]
        assert submit.headers["x-dashscope-async"] == "enable"
        assert submit.headers["authorization"] == f"Bearer {KEY}"
        assert _body(submit) == {
            "model": "wan3.0-video",
            "input": {
                "prompt": "A red bicycle in the rain.",
                "media": [{"type": "first_frame", "url": PNG.data_uri()}],
            },
            "parameters": {
                "resolution": "720P",
                "ratio": "16:9",
                "watermark": False,
                "duration": 5,
                "audio": True,
            },
        }
        assert (clip.data, clip.seconds) == (MP4, 5.0)

    async def test_a_text_clip_sends_no_media_and_leaves_length_and_sound_to_the_model(self):
        routes = {
            ("POST", self.SUBMIT): _json({"output": {"task_id": "t2"}}),
            ("GET", "/api/v1/tasks/t2"): _json(
                {"output": {"task_status": "SUCCEEDED", "video_url": "https://oss.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            clip = await _make("alibaba", "wan3.0-video-prime")

        body = _body(seen[0])
        assert body["input"] == {"prompt": "A red bicycle in the rain."}
        assert body["parameters"] == {"resolution": "720P", "ratio": "16:9", "watermark": False}
        assert clip.seconds is None

    @pytest.mark.parametrize(
        ("output", "failure"),
        [
            ({"task_status": "FAILED", "code": "DataInspectionFailed"}, VideoFailure.POLICY),
            ({"task_status": "FAILED", "code": "InvalidApiKey"}, VideoFailure.CREDENTIALS),
            ({"task_status": "FAILED", "code": "InvalidParameter"}, VideoFailure.REJECTED),
            ({"task_status": "UNKNOWN"}, VideoFailure.UNAVAILABLE),
            ({"task_status": "SUCCEEDED"}, VideoFailure.UNAVAILABLE),
        ],
        ids=["policy", "key", "parameter", "unknown", "no address"],
    )
    async def test_a_settled_task_that_is_not_a_clip(self, output, failure):
        routes = {
            ("POST", self.SUBMIT): _json({"output": {"task_id": "t3"}}),
            ("GET", "/api/v1/tasks/t3"): _json({"output": output}),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("alibaba", "wan3.0-video")

        assert caught.value.failure is failure

    async def test_a_create_answer_without_a_task_is_unavailable(self):
        with (
            _answering({("POST", self.SUBMIT): _json({"output": {}})}),
            pytest.raises(VideoProviderError),
        ):
            await _make("alibaba", "wan3.0-video")


class TestGiky:
    TASKS = "/v1/tasks"
    ID = "6f1c2a1e-8d3b-4c55-9a77-0b4e2d9c1f00"
    MODEL = "wan-3-0"

    def _task(self, status: str, **fields: object) -> dict[str, object]:
        return {
            "id": self.ID,
            "status": status,
            "outputs": [],
            "error_code": None,
            "billed_usd": None,
            **fields,
        }

    def _routes(self, *answers: dict[str, object]) -> dict[tuple[str, str], Route | list[Route]]:
        return {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): [_json(answer) for answer in answers],
            ("GET", "/out/v.mp4"): _bytes(),
        }

    def _done(self, **fields: object) -> dict[str, object]:
        return self._task("succeeded", outputs=["https://cdn.giky.example/out/v.mp4"], **fields)

    @pytest.mark.parametrize("redirect", [False, True])
    async def test_output_addresses_are_checked_before_each_connection(
        self, redirect: bool
    ) -> None:
        routes = self._routes(self._done())
        if redirect:
            routes[("GET", "/out/v.mp4")] = _redirect("https://private.example/refused.mp4")
        blocked_host = "private.example" if redirect else "cdn.giky.example"
        wire: list[httpx2.Request] = []

        with (
            _answering(routes, dns={blocked_host: "127.0.0.1"}, pinned_requests=wire),
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("giky", self.MODEL, duration=5)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert [request.url.host for request in wire] == (["93.184.216.34"] if redirect else [])
        if redirect:
            assert wire[0].headers["host"] == "cdn.giky.example"
            assert wire[0].extensions["sni_hostname"] == "cdn.giky.example"
            assert "authorization" not in wire[0].headers

    async def test_one_keyed_task_is_polled_through_review_and_its_output_fetched_bare(self):
        routes = self._routes(
            self._task("submitting"),
            self._task("running"),
            self._task("needs_review"),
            self._done(billed_usd="0.714290", duration_ms=93000),
        )
        stages: list[str] = []
        bills: list[Decimal] = []
        with _answering(routes) as seen:
            clip = await _make(
                "giky",
                self.MODEL,
                duration=5,
                audio=True,
                reached=stages.append,
                billed=bills.append,
            )

        submit = seen[0]
        assert submit.url == httpx.URL(f"https://gikyapi.com{self.TASKS}")
        assert submit.headers["authorization"] == f"Bearer {KEY}"
        assert re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", submit.headers["idempotency-key"])
        assert _body(submit) == {
            "model": self.MODEL,
            "operation": "text-to-video",
            "input": {
                "prompt": "A red bicycle in the rain.",
                "resolution": "720p",
                "aspect_ratio": "16:9",
                "duration_seconds": 5,
                "generate_audio": True,
            },
        }
        assert sum(1 for request in seen if request.method == "POST") == 1
        download = seen[-1]
        assert download.url.host == "cdn.giky.example"
        assert "authorization" not in download.headers
        assert stages == ["submitted", "made"]
        # `duration_ms` is how long the task took, not how long the clip runs.
        assert (clip.data, clip.seconds) == (MP4, None)
        assert bills == [Decimal("0.714290")]

    async def test_a_settled_bill_is_told_before_the_clip_is_fetched(self):
        """Fetching can fail after the task settled; the settlement still stands."""
        routes = {
            **self._routes(self._done(billed_usd="0.690000")),
            ("GET", "/out/v.mp4"): lambda _r: httpx.Response(403),
        }
        stages: list[str] = []
        bills: list[Decimal] = []
        with _answering(routes), pytest.raises(VideoProviderError):
            await _make("giky", self.MODEL, duration=5, reached=stages.append, billed=bills.append)

        assert stages == ["submitted", "made"]
        assert bills == [Decimal("0.690000")]

    async def test_a_length_or_sound_left_unset_is_left_out_of_the_input(self):
        """Giky refuses an `input` field its schema does not list, null included."""
        with _answering(self._routes(self._done())) as seen:
            await _make("giky", self.MODEL)

        assert set(_body(seen[0])["input"]) == {"prompt", "resolution", "aspect_ratio"}

    async def test_every_call_is_its_own_operation(self):
        keys = []
        for _ in range(2):
            with _answering(self._routes(self._done())) as seen:
                await _make("giky", self.MODEL, duration=5)
            keys.append(seen[0].headers["idempotency-key"])

        assert keys[0] != keys[1]

    @pytest.mark.parametrize("billed", [None, "0.71", "-0.714290", "0.714290 ", 0.71429, "1e-6"])
    async def test_a_bill_not_in_the_settled_format_leaves_it_unknown(self, billed):
        bills: list[Decimal] = []
        with _answering(self._routes(self._done(billed_usd=billed))):
            await _make("giky", self.MODEL, duration=5, billed=bills.append)

        assert bills == []

    @pytest.mark.parametrize(
        ("task", "failure"),
        [
            ({"status": "failed", "error_code": "content_rejected"}, VideoFailure.POLICY),
            ({"status": "failed", "error_code": "insufficient_balance"}, VideoFailure.RATE_LIMITED),
            ({"status": "failed", "error_code": "invalid_input"}, VideoFailure.REJECTED),
            ({"status": "failed", "error_code": None}, VideoFailure.UNAVAILABLE),
            ({"status": "succeeded", "outputs": []}, VideoFailure.UNAVAILABLE),
            (
                {"status": "succeeded", "outputs": "https://cdn.example/v.mp4"},
                VideoFailure.UNAVAILABLE,
            ),
            (
                {"status": "succeeded", "outputs": ["http://cdn.example/v.mp4"]},
                VideoFailure.UNAVAILABLE,
            ),
        ],
        ids=["policy", "balance", "input", "no code", "no outputs", "not a list", "not https"],
    )
    async def test_a_settled_task_that_is_not_a_clip(self, task, failure):
        with (
            _answering(self._routes({**self._task("queued"), **task})),
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("giky", self.MODEL, duration=5)

        assert caught.value.failure is failure

    @pytest.mark.parametrize(
        "address",
        ['"https://cdn.example/\\udc00.mp4"', '"https://xn--/v.mp4"'],
        ids=["lone surrogate", "bad idna host"],
    )
    async def test_an_output_address_that_cannot_be_encoded_is_unusable(self, address):
        """JSON can escape a lone surrogate that no URL can carry, and an IDNA
        host parses but cannot be decoded."""
        answer = f'{{"id": "{self.ID}", "status": "succeeded", "outputs": [{address}]}}'.encode()
        routes = {
            **self._routes(),
            ("GET", f"{self.TASKS}/{self.ID}"): lambda _r: httpx.Response(200, content=answer),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5)

        assert caught.value.failure is VideoFailure.UNAVAILABLE

    @pytest.mark.parametrize("status", ["needs_review", "cancelled", None, ["failed"]])
    async def test_an_unresolved_task_is_held_and_never_resubmitted(self, status):
        """Review, or a status this client does not know, settles nothing: the
        task is held until the deadline, then cancelled if still unclaimed."""
        routes = {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): _json({**self._task("queued"), "status": status}),
            ("POST", f"{self.TASKS}/{self.ID}/cancel"): lambda _r: httpx.Response(
                409, json={"error": {"code": "conflict"}}
            ),
        }
        stages: list[str] = []
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, timeout_seconds=1.0, reached=stages.append)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert stages == ["submitted"]
        posts = [request for request in seen if request.method == "POST"]
        assert [request.url.path for request in posts] == [
            self.TASKS,
            f"{self.TASKS}/{self.ID}/cancel",
        ]
        assert _body(posts[1]) == {}
        assert posts[1].headers["authorization"] == f"Bearer {KEY}"

    async def test_a_cancel_giky_confirms_withdraws_the_task(self):
        """A 200 to the cancel is Giky saying the task was never charged."""
        routes = {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): _json(self._task("queued")),
            ("POST", f"{self.TASKS}/{self.ID}/cancel"): _json(
                {"id": self.ID, "status": "failed", "error_code": "cancelled_before_submit"}
            ),
        }
        stages: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, timeout_seconds=1.0, reached=stages.append)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert stages == ["submitted", "withdrawn"]

    @pytest.mark.parametrize(
        "receipt",
        [
            b"{}",
            b'{"id": "another", "status": "failed", "error_code": "cancelled_before_submit"}',
            b'{"id": "%s", "status": "queued", "error_code": "cancelled_before_submit"}',
            b'{"id": "%s", "status": "failed", "error_code": "provider_error"}',
            b'[{"id": "%s"}]',
            b"<html>ok</html>",
            DEEP.encode(),
        ],
        ids=["empty", "another task", "not failed", "other code", "list", "not json", "too deep"],
    )
    async def test_a_200_that_is_not_the_tasks_cancel_receipt_withdraws_nothing(self, receipt):
        """An intermediary's 200, or a receipt that is not this task's, leaves
        the task possibly running - and so booked at its estimate."""
        body = receipt.replace(b"%s", self.ID.encode())
        routes = {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): _json(self._task("queued")),
            ("POST", f"{self.TASKS}/{self.ID}/cancel"): lambda _r: httpx.Response(
                200, content=body, headers={"content-type": "application/json"}
            ),
        }
        stages: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, timeout_seconds=1.0, reached=stages.append)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert stages == ["submitted"]

    async def test_a_task_accepted_after_the_deadline_is_withdrawn_before_any_read(self):
        """A status read first would give Giky time to claim a task the cancel
        could still withdraw for free."""

        def late(_request: httpx.Request) -> httpx.Response:
            time.sleep(0.1)
            return httpx.Response(202, json=self._task("queued"))

        routes = {
            ("POST", self.TASKS): late,
            ("POST", f"{self.TASKS}/{self.ID}/cancel"): _json(
                {"id": self.ID, "status": "failed", "error_code": "cancelled_before_submit"}
            ),
        }
        stages: list[str] = []
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, timeout_seconds=0.05, reached=stages.append)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert stages == ["submitted", "withdrawn"]
        assert [request.method for request in seen] == ["POST", "POST"]

    @UNBUILDABLE
    async def test_a_redirect_that_cannot_be_built_is_unusable(self, location):
        """httpx builds the address while it answers; the settled bill is told first."""
        bills: list[Decimal] = []
        stages: list[str] = []
        routes = {
            **self._routes(self._done(billed_usd="0.690000")),
            ("GET", "/out/v.mp4"): _redirect(location),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, billed=bills.append, reached=stages.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert stages == ["submitted", "made"]
        assert bills == [Decimal("0.690000")]

    @pytest.mark.parametrize(
        "answer",
        [
            _json({"error": {"code": "not_found"}}, status=404),
            _json({"error": {"code": "unauthorized"}}, status=401),
            _json({"error": {"code": "forbidden"}}, status=403),
            _json(["running"]),
        ],
        ids=["404", "401", "403", "not an object"],
    )
    async def test_a_status_read_refused_after_acceptance_leaves_the_task_unknown(self, answer):
        """Giky answers 404 for a task the key may not see; the task still runs."""
        routes = {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): [_json(self._task("needs_review")), answer],
        }
        stages: list[str] = []
        with _answering(routes) as seen, pytest.raises(VideoProviderError):
            await _make("giky", self.MODEL, duration=5, reached=stages.append)

        assert stages == ["submitted", "sent"]
        assert sum(1 for request in seen if request.method == "POST") == 1

    async def test_a_call_cancelled_mid_job_cancels_the_task_too(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(clients_module, "_pause", lambda _seconds: anyio.sleep(0.01))
        routes = {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): _json(self._task("queued")),
            ("POST", f"{self.TASKS}/{self.ID}/cancel"): _json(
                {"id": self.ID, "status": "failed", "error_code": "cancelled_before_submit"}
            ),
        }
        stages: list[str] = []
        with _answering(routes) as seen, anyio.move_on_after(0.2):
            await _make("giky", self.MODEL, duration=5, reached=stages.append)

        assert seen[-1].url.path == f"{self.TASKS}/{self.ID}/cancel"
        assert stages == ["submitted", "withdrawn"]

    async def test_a_clip_finished_during_the_last_pause_is_collected(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """The read at the deadline catches a task that finished while the call
        slept; cancelling first would abandon a clip already charged for."""
        monkeypatch.setattr(clients_module, "_pause", REAL_PAUSE)
        routes = self._routes(self._task("running"), self._done(billed_usd="0.714290"))
        stages: list[str] = []
        bills: list[Decimal] = []
        with _answering(routes) as seen:
            clip = await _make(
                "giky",
                self.MODEL,
                duration=5,
                timeout_seconds=0.2,
                reached=stages.append,
                billed=bills.append,
            )

        assert clip.data == MP4
        assert stages == ["submitted", "made"]
        assert bills == [Decimal("0.714290")]
        assert not any(request.url.path.endswith("/cancel") for request in seen)

    @pytest.mark.parametrize(
        ("redirected", "stages"),
        [
            (("POST", "/v1/tasks"), ["sent"]),
            (("GET", "/v1/tasks/6f1c2a1e-8d3b-4c55-9a77-0b4e2d9c1f00"), ["submitted", "sent"]),
        ],
        ids=["submission", "status read"],
    )
    @UNBUILDABLE
    async def test_a_redirect_that_cannot_be_built_loses_the_task(
        self, redirected, stages, location
    ):
        routes = {**self._routes(self._done()), redirected: _redirect(location)}
        seen: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, reached=seen.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert seen == stages

    @UNBUILDABLE
    async def test_a_cancel_redirected_where_no_address_can_be_built_still_times_out(
        self, location
    ):
        routes = {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): _json(self._task("queued")),
            ("POST", f"{self.TASKS}/{self.ID}/cancel"): _redirect(location),
        }
        stages: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, timeout_seconds=1.0, reached=stages.append)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert stages == ["submitted"]

    @pytest.mark.parametrize("charset", ["utf-16", "rot_13", "no-such-codec"])
    async def test_a_refusal_in_a_charset_that_cannot_decode_it_is_still_read(self, charset):
        """A refused status read after acceptance still leaves the task unknown."""

        def refused(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                404,
                content=b'{"error": {"code": "not_found"}}',
                headers={"content-type": f"application/json; charset={charset}"},
            )

        routes = {**self._routes(), ("GET", f"{self.TASKS}/{self.ID}"): refused}
        stages: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError):
            await _make("giky", self.MODEL, duration=5, reached=stages.append)

        assert stages == ["submitted", "sent"]

    async def test_an_acceptance_nested_too_deep_to_read_leaves_the_task_unknown(self):
        routes = {("POST", self.TASKS): lambda _r: httpx.Response(202, content=DEEP.encode())}
        stages: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, reached=stages.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert stages == ["sent"]

    async def test_a_refusal_nested_too_deep_to_read_is_still_a_refusal(self):
        routes = {("POST", self.TASKS): lambda _r: httpx.Response(400, content=DEEP.encode())}
        stages: list[str] = []
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, reached=stages.append)

        assert caught.value.failure is VideoFailure.REJECTED
        assert stages == []

    async def test_a_status_nested_too_deep_to_read_is_read_again(self):
        # Python builds differ in whether they can decode deeply nested arrays.
        class UnreadableResponse(httpx.Response):
            def json(self, **kwargs: object) -> Never:
                raise RecursionError("nested beyond the decoder limit")

        routes = self._routes(self._done())
        routes[("GET", f"{self.TASKS}/{self.ID}")] = [
            lambda _r: UnreadableResponse(200),
            _json(self._done()),
        ]
        with _answering(routes):
            clip = await _make("giky", self.MODEL, duration=5)

        assert clip.data == MP4

    @pytest.mark.parametrize(
        "key",
        ["sk-kłucz", "sk-key\n", "sk-key ", " sk-key", "sk key"],
        ids=["not ascii", "control", "trailing space", "leading space", "inner space"],
    )
    async def test_a_key_no_header_can_carry_is_refused_before_anything_is_sent(self, key):
        """Failing as the request is built would read as a request that left."""
        stages: list[str] = []
        with (
            _answering(self._routes(self._done())) as seen,
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("giky", self.MODEL, duration=5, api_key=key, reached=stages.append)

        assert caught.value.failure is VideoFailure.CREDENTIALS
        assert (seen, stages) == ([], [])

    async def test_a_cancel_that_fails_still_times_out(self):
        def unreachable(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down", request=request)

        routes = {
            ("POST", self.TASKS): _json(self._task("queued"), status=202),
            ("GET", f"{self.TASKS}/{self.ID}"): _json(self._task("running")),
            ("POST", f"{self.TASKS}/{self.ID}/cancel"): unreachable,
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, timeout_seconds=1.0)

        assert caught.value.failure is VideoFailure.TIMED_OUT

    @pytest.mark.parametrize(
        ("status", "failure", "stages"),
        [
            (503, VideoFailure.UNAVAILABLE, ["sent"]),
            (502, VideoFailure.UNAVAILABLE, ["sent"]),
            (520, VideoFailure.UNAVAILABLE, ["sent"]),
            (429, VideoFailure.RATE_LIMITED, []),
            (402, VideoFailure.RATE_LIMITED, []),
            (400, VideoFailure.REJECTED, []),
            (409, VideoFailure.REJECTED, []),
        ],
    )
    async def test_only_a_submission_left_uncertain_may_have_made_a_task(
        self, status, failure, stages
    ):
        """A 5xx may have created the task; a refusal did not."""
        seen: list[str] = []
        routes = {
            ("POST", self.TASKS): _json({"error": {"code": "x", "retryable": True}}, status=status)
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, reached=seen.append)

        assert caught.value.failure is failure
        assert seen == stages

    @pytest.mark.parametrize(
        ("status", "code", "failure"),
        [
            (403, "key_quota_exhausted", VideoFailure.RATE_LIMITED),
            (403, "forbidden", VideoFailure.CREDENTIALS),
            (401, "unauthorized", VideoFailure.CREDENTIALS),
        ],
    )
    async def test_a_spent_key_quota_is_not_a_key_to_replace(self, status, code, failure):
        routes = {("POST", self.TASKS): _json({"error": {"code": code}}, status=status)}
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5)

        assert caught.value.failure is failure

    async def test_a_task_id_is_read_back_as_giky_wrote_it(self):
        upper = self.ID.upper()
        routes = {
            ("POST", self.TASKS): _json({**self._task("queued"), "id": upper}, status=202),
            ("GET", f"{self.TASKS}/{upper}"): _json(self._done()),
            ("GET", "/out/v.mp4"): _bytes(),
        }
        with _answering(routes) as seen:
            await _make("giky", self.MODEL, duration=5)

        assert seen[1].url.path == f"{self.TASKS}/{upper}"

    @pytest.mark.parametrize(
        "task_id",
        [
            None,
            "../balance",
            "t-1",
            "{" + "0" * 32 + "}",
            "urn:uuid:" + "0" * 32,
            "0" + "_0" * 15 + "0",
        ],
    )
    async def test_an_id_that_is_no_uuid_is_never_put_in_a_url(self, task_id):
        seen: list[str] = []
        routes = {("POST", self.TASKS): _json({"id": task_id, "status": "queued"}, status=202)}
        with _answering(routes) as requests, pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, reached=seen.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert seen == ["sent"]
        assert len(requests) == 1

    UPLOADED = "https://media.giky.example/up/frame.png?sig=abc"

    async def test_a_first_frame_is_uploaded_then_named_in_an_image_to_video_task(self):
        routes = {
            **self._routes(self._done()),
            ("POST", "/v1/uploads"): _json(
                {
                    "url": self.UPLOADED,
                    "expires_at": "2026-12-08T10:00:00Z",
                    "content_type": "image/png",
                    "size_bytes": len(PNG.data),
                },
                status=201,
            ),
        }
        stages: list[str] = []
        with _answering(routes) as seen:
            clip = await _make(
                "giky", self.MODEL, duration=5, first_frame=PNG, reached=stages.append
            )

        upload, submit = seen[0], seen[1]
        assert upload.url == httpx.URL("https://gikyapi.com/v1/uploads")
        assert upload.headers["authorization"] == f"Bearer {KEY}"
        assert "idempotency-key" not in upload.headers
        assert upload.headers["content-type"].startswith("multipart/form-data")
        assert b'name="file"; filename="first-frame.png"' in upload.content
        assert b"Content-Type: image/png" in upload.content
        assert PNG.data in upload.content
        assert _body(submit) == {
            "model": self.MODEL,
            "operation": "image-to-video",
            "input": {
                "prompt": "A red bicycle in the rain.",
                "resolution": "720p",
                "aspect_ratio": "16:9",
                "duration_seconds": 5,
                "image_urls": [self.UPLOADED],
            },
        }
        assert stages == ["submitted", "made"]
        assert clip.data == MP4

    async def test_a_cookie_set_by_the_upload_does_not_fail_the_task_request(self):
        """Sent back, it would fail the task's request as it is built - booked as one that left."""

        def uploaded(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                201,
                json={"url": self.UPLOADED},
                headers=[(b"set-cookie", "s=kłucz; Path=/v1".encode())],
            )

        routes = {**self._routes(self._done()), ("POST", "/v1/uploads"): uploaded}
        stages: list[str] = []
        with _answering(routes) as seen:
            await _make("giky", self.MODEL, duration=5, first_frame=PNG, reached=stages.append)

        assert stages == ["submitted", "made"]
        assert all("cookie" not in request.headers for request in seen)

    @pytest.mark.parametrize(
        ("answer", "failure"),
        [
            (_json({"error": {"code": "payload_too_large"}}, status=413), VideoFailure.REJECTED),
            (_json({"error": {"code": "unsupported_media"}}, status=415), VideoFailure.REJECTED),
            (
                _json({"error": {"code": "upload_storage_unconfigured"}}, status=503),
                VideoFailure.UNAVAILABLE,
            ),
            (_json({"error": {"code": "unauthorized"}}, status=401), VideoFailure.CREDENTIALS),
            (
                _json({"url": "http://media.giky.example/f.png"}, status=201),
                VideoFailure.UNAVAILABLE,
            ),
            (_json({"expires_at": "2026-12-08T10:00:00Z"}, status=201), VideoFailure.UNAVAILABLE),
            (_bytes(b"not json", status=201), VideoFailure.UNAVAILABLE),
        ],
        ids=["too large", "media type", "no storage", "key", "plain http", "no url", "not json"],
    )
    async def test_an_upload_that_fails_ends_the_call_before_any_task(self, answer, failure):
        """An upload is not billed, so a failed one leaves nothing to book."""
        stages: list[str] = []
        routes = {**self._routes(self._done()), ("POST", "/v1/uploads"): answer}
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, first_frame=PNG, reached=stages.append)

        assert caught.value.failure is failure
        assert stages == []
        assert [request.url.path for request in seen] == ["/v1/uploads"]

    @pytest.mark.parametrize("status", [201, 503], ids=["accepted", "refused"])
    async def test_an_upload_answer_nested_too_deep_to_read_submits_no_task(self, status):
        routes = {
            **self._routes(self._done()),
            ("POST", "/v1/uploads"): lambda _r: httpx.Response(status, content=DEEP.encode()),
        }
        stages: list[str] = []
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("giky", self.MODEL, duration=5, first_frame=PNG, reached=stages.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert stages == []
        assert [request.url.path for request in seen] == ["/v1/uploads"]

    async def test_an_upload_lost_in_transit_reports_no_stage(self):
        def lost(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("lost", request=request)

        stages: list[str] = []
        routes = {**self._routes(self._done()), ("POST", "/v1/uploads"): lost}
        with _answering(routes), pytest.raises(VideoProviderError):
            await _make("giky", self.MODEL, duration=5, first_frame=PNG, reached=stages.append)

        assert stages == []

    @pytest.mark.parametrize(
        "timeout_seconds", [0.05, 29.0, 30.05], ids=["past", "short", "used up by the upload"]
    )
    async def test_an_upload_that_leaves_too_little_time_submits_no_task(
        self, timeout_seconds, caplog
    ):
        """A task that cannot finish in time would be abandoned, and possibly
        billed, by a call that has already given up. The time left is read after
        the upload, which can take the call below the margin it started above."""

        def slow(_request: httpx.Request) -> httpx.Response:
            time.sleep(0.1)
            return httpx.Response(201, json={"url": "https://cdn.giky.example/in/f.png"})

        stages: list[str] = []
        routes = {**self._routes(self._done()), ("POST", "/v1/uploads"): slow}
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make(
                "giky",
                self.MODEL,
                duration=5,
                first_frame=PNG,
                timeout_seconds=timeout_seconds,
                reached=stages.append,
            )

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert stages == []
        assert [request.url.path for request in seen] == ["/v1/uploads"]
        assert "left too little time after its upload" in caplog.text

    async def test_a_run_cancelled_during_the_upload_submits_no_task(self):
        """Stopped while the image is uploading, no task exists to book."""

        def stopped(_request: httpx.Request) -> httpx.Response:
            raise asyncio.CancelledError

        stages: list[str] = []
        routes = {**self._routes(self._done()), ("POST", "/v1/uploads"): stopped}
        with _answering(routes) as seen, pytest.raises(asyncio.CancelledError):
            await _make("giky", self.MODEL, duration=5, first_frame=PNG, reached=stages.append)

        assert stages == []
        assert [request.url.path for request in seen] == ["/v1/uploads"]


class TestARefusedOrBrokenAnswer:
    @pytest.mark.parametrize(
        ("status", "body", "failure"),
        [
            (401, "bad key", VideoFailure.CREDENTIALS),
            (403, "no access", VideoFailure.CREDENTIALS),
            (429, "slow down", VideoFailure.RATE_LIMITED),
            # Prepaid credit spent - Gemini's `payment_required` - is the quota.
            (402, '{"error":{"status":"payment_required"}}', VideoFailure.RATE_LIMITED),
            (400, '{"code":"InputTextSensitiveContentDetected"}', VideoFailure.POLICY),
            (400, '{"code":"InvalidParameter"}', VideoFailure.REJECTED),
            (500, "boom", VideoFailure.UNAVAILABLE),
        ],
    )
    async def test_says_what_went_wrong_and_not_what_the_provider_said(self, status, body, failure):
        leaked = f"{body} {KEY}"
        routes = {
            ("POST", "/v1/videos/generations"): lambda _r: httpx.Response(status, text=leaked)
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is failure
        assert caught.value.details == {
            "provider": "xai",
            "failure": failure.value,
            "status": status,
        }
        assert KEY not in caught.value.message

    async def test_only_the_providers_error_code_is_logged(self, caplog):
        body = f'{{"code":"InvalidParameter","message":"A red bicycle {KEY}"}}'
        routes = {("POST", "/v1/videos/generations"): lambda _r: httpx.Response(400, text=body)}
        with (
            caplog.at_level(logging.WARNING),
            _answering(routes),
            pytest.raises(VideoProviderError),
        ):
            await _make("xai", "grok-imagine-video-1.5")

        assert caplog.records[-1].getMessage().endswith("failed (400): InvalidParameter")
        assert KEY not in caplog.text and "red bicycle" not in caplog.text

    async def test_an_empty_download_is_no_clip(self):
        """A storage host answering 200 with nothing - a CDN still publishing the
        object - would otherwise be stored and shown as a zero-byte video."""
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r4"}),
            ("GET", "/v1/videos/r4"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(b""),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is VideoFailure.UNAVAILABLE

    @pytest.mark.parametrize("body", [b"not json", b"[1, 2]"], ids=["not JSON", "not an object"])
    async def test_an_answer_that_is_not_an_object_is_unavailable(self, body):
        routes = {("POST", "/v1/videos/generations"): _bytes(body)}
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is VideoFailure.UNAVAILABLE

    @pytest.mark.parametrize("status", [403, 404])
    async def test_a_download_the_storage_host_refuses_is_unavailable(self, status):
        """An expired signed address says nothing about the key - the storage host
        never saw it - so the operator is not told to replace one."""
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r4"}),
            ("GET", "/v1/videos/r4"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(b"gone", status=status),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert caught.value.details["status"] == status

    async def test_a_download_past_the_size_limit_is_refused(self, monkeypatch):
        monkeypatch.setattr(clients_module, "MAX_BYTES", 4)
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r5"}),
            ("GET", "/v1/videos/r5"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is VideoFailure.UNAVAILABLE

    @pytest.mark.parametrize(
        ("error", "failure"),
        [
            (httpx.ReadTimeout, VideoFailure.UNAVAILABLE),
            (httpx.ConnectError, VideoFailure.UNAVAILABLE),
        ],
    )
    async def test_a_transport_failure_is_a_refusal_too(self, error, failure):
        def fail(request: httpx.Request) -> httpx.Response:
            raise error("no", request=request)

        with (
            _answering({("POST", "/v1/videos/generations"): fail}),
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is failure


class TestWhatTheCallerMustRefuseFirst:
    @pytest.mark.parametrize(
        ("provider", "model", "overrides"),
        [
            ("xai", "grok-imagine-video-9", {}),
            ("xai", "grok-imagine-video-1.5", {"resolution": "4k"}),
            ("xai", "grok-imagine-video-1.5", {"aspect_ratio": "5:4"}),
            ("byteplus", "dreamina-seedance-2-0-260128", {"duration": 16}),
            ("xai", "grok-imagine-video-1.5", {"prompt": "   "}),
            ("giky", "wan-3-0", {"prompt": "A bike \ud800 in the rain"}),
        ],
        ids=[
            "unknown model",
            "resolution",
            "aspect ratio",
            "too long",
            "blank prompt",
            "lone surrogate",
        ],
    )
    async def test_a_request_the_model_cannot_make_is_refused_before_any_call(
        self, provider, model, overrides
    ):
        with _answering({}) as seen, pytest.raises(ValueError):
            await _make(provider, model, **overrides)

        assert seen == []

    async def test_a_model_that_takes_no_image_is_not_sent_one(self, monkeypatch):
        entry = video_models.CATALOG[2]
        no_frames = tuple(
            model.__class__(**{**model.__dict__, "first_frame": False}) for model in entry.models
        )
        monkeypatch.setattr(
            video_models, "CATALOG", (entry.__class__(**{**entry.__dict__, "models": no_frames}),)
        )

        with _answering({}) as seen, pytest.raises(ValueError):
            await _make("xai", "grok-imagine-video-1.5", first_frame=PNG)

        assert seen == []


async def test_the_pause_between_polls_really_waits():
    await REAL_PAUSE(0)


class TestTheKeyAndTheStorageHost:
    BASE = "/v1beta"

    def _gemini_routes(self, download: Route) -> dict[tuple[str, str], Route | list[Route]]:
        return {
            ("POST", f"{self.BASE}/interactions"): _json(
                {
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [{"type": "video", "uri": "/v1beta/files/f9:download"}],
                        }
                    ]
                }
            ),
            ("GET", f"{self.BASE}/files/f9"): _json({"state": "ACTIVE"}),
            ("GET", f"{self.BASE}/files/f9:download"): download,
            ("GET", "/bucket/v.mp4"): _bytes(),
        }

    async def test_a_redirected_gemini_download_leaves_the_key_behind(self):
        """httpx strips only `Authorization` on a cross-host redirect, and Gemini's
        key is `x-goog-api-key` - so the redirect is followed here, without it."""
        to_storage = _redirect("https://storage.example/bucket/v.mp4")
        with _answering(self._gemini_routes(to_storage)) as seen:
            clip = await _make("google", "gemini-omni-1.1-flash")

        storage = seen[-1]
        assert storage.url.host == "storage.example"
        assert "x-goog-api-key" not in storage.headers
        assert clip.data == MP4

    async def test_a_redirect_to_plain_http_is_refused(self):
        to_http = _redirect("http://storage.example/bucket/v.mp4")
        with (
            _answering(self._gemini_routes(to_http)) as seen,
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("google", "gemini-omni-1.1-flash")

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert all(request.url.host != "storage.example" for request in seen)

    async def test_a_redirect_loop_is_refused(self):
        def loop(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"location": "/v1beta/files/f9:download"})

        with (
            _answering(self._gemini_routes(loop)) as seen,
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("google", "gemini-omni-1.1-flash")

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        downloads = [request for request in seen if request.url.path.endswith(":download")]
        assert len(downloads) == clients_module.MAX_REDIRECTS + 1

    async def test_the_key_stays_on_the_same_host_and_goes_at_the_first_other_one(self):
        """A same-host hop may still need the key; once the download leaves for a
        storage host it never comes back."""
        hops = [
            _redirect("/v1beta/files/f9:download2"),
        ]
        routes = self._gemini_routes(hops[0])
        routes[("GET", f"{self.BASE}/files/f9:download2")] = _redirect(
            "https://storage.example/bucket/v.mp4"
        )
        with _answering(routes) as seen:
            await _make("google", "gemini-omni-1.1-flash")

        same_host = next(r for r in seen if r.url.path.endswith(":download2"))
        storage = seen[-1]
        assert same_host.headers["x-goog-api-key"] == KEY
        assert storage.url.host == "storage.example"
        assert "x-goog-api-key" not in storage.headers

    @pytest.mark.parametrize(
        "first",
        [lambda _r: httpx.Response(503), "timeout"],
        ids=["5xx", "timeout"],
    )
    async def test_a_transient_download_failure_is_tried_again(self, first):
        """The clip is finished and billed; one CDN hiccup must not lose it."""
        if first == "timeout":

            def first(request: httpx.Request) -> httpx.Response:
                raise httpx.ReadTimeout("slow", request=request)

        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "rd"}),
            ("GET", "/v1/videos/rd"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): [first, _bytes()],
        }
        with _answering(routes):
            clip = await _make("xai", "grok-imagine-video-1.5")

        assert clip.data == MP4

    async def test_a_download_that_keeps_failing_ends_at_the_grace_period(self, monkeypatch):
        monkeypatch.setattr(clients_module, "DOWNLOAD_GRACE_SECONDS", 0.0)
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "re"}),
            ("GET", "/v1/videos/re"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): lambda _r: httpx.Response(503),
        }
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5", timeout_seconds=0.3)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert [request.url.path for request in seen].count("/v.mp4") > 1

    async def test_a_transient_failure_that_outlasts_the_deadline_is_not_tried_again(
        self, monkeypatch
    ):
        monkeypatch.setattr(clients_module, "DOWNLOAD_GRACE_SECONDS", 0.0)

        def slow_unavailable(_request: httpx.Request) -> httpx.Response:
            # Blocks the loop, so the attempt itself carries the clock past the
            # deadline and nothing else gets to time the job out first.
            time.sleep(0.6)
            return httpx.Response(503)

        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "rt"}),
            ("GET", "/v1/videos/rt"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): slow_unavailable,
        }
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5", timeout_seconds=0.5)

        assert caught.value.failure is VideoFailure.TIMED_OUT
        assert [request.url.path for request in seen].count("/v.mp4") == 1

    @pytest.mark.parametrize(
        "url", ["http://tos.example/v.mp4", "https://[::1", ""], ids=["http", "invalid", "empty"]
    )
    async def test_an_address_that_is_not_https_is_not_fetched(self, url):
        routes = {
            ("POST", "/api/v3/contents/generations/tasks"): _json({"id": "cgt-9"}),
            ("GET", "/api/v3/contents/generations/tasks/cgt-9"): _json(
                {"status": "succeeded", "content": {"video_url": url}}
            ),
        }
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("byteplus", "dreamina-seedance-2-0-260128")

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert len(seen) == 2

    async def test_a_download_past_the_jobs_deadline_times_out(self, monkeypatch):
        monkeypatch.setattr(clients_module, "DOWNLOAD_GRACE_SECONDS", -10_000.0)
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r8"}),
            ("GET", "/v1/videos/r8"): _json(
                {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
            ),
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5")

        assert caught.value.failure is VideoFailure.TIMED_OUT


class TestAStatusReadThatFails:
    @pytest.mark.parametrize(
        "first",
        [
            "timeout",
            lambda _r: httpx.Response(503),
            lambda _r: httpx.Response(429),
        ],
        ids=["timeout", "5xx", "429"],
    )
    async def test_is_read_again_rather_than_abandoning_a_billed_job(self, first):
        """The job is still running and billed; giving up would send the model to
        start a second one."""
        if first == "timeout":

            def first(request: httpx.Request) -> httpx.Response:
                raise httpx.ReadTimeout("slow", request=request)

        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "r9"}),
            ("GET", "/v1/videos/r9"): [
                first,
                _json({"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}),
            ],
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes):
            clip = await _make("xai", "grok-imagine-video-1.5")

        assert clip.data == MP4

    @pytest.mark.parametrize(
        "first",
        [lambda _r: httpx.Response(408), lambda _r: httpx.Response(200, content=b"<html>")],
        ids=["408", "a 2xx that is not JSON"],
    )
    async def test_a_passing_hiccup_is_read_again_too(self, first):
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "rh"}),
            ("GET", "/v1/videos/rh"): [
                first,
                _json({"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}),
            ],
            ("GET", "/v.mp4"): _bytes(),
        }
        with _answering(routes):
            assert (await _make("xai", "grok-imagine-video-1.5")).data == MP4

    async def test_a_refusal_ends_the_poll_at_once(self):
        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "rf"}),
            ("GET", "/v1/videos/rf"): lambda _r: httpx.Response(400, text="bad id"),
        }
        stages: list[str] = []
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5", reached=stages.append)

        assert caught.value.failure is VideoFailure.REJECTED
        assert len([r for r in seen if r.method == "GET"]) == 1
        # The job was taken and may still be made: lost track of, not refused.
        assert stages == ["submitted", "sent"]

    async def test_a_proxy_that_refuses_is_not_retried_until_the_deadline(self):
        def proxy(request: httpx.Request) -> httpx.Response:
            raise httpx.ProxyError("no", request=request)

        routes = {
            ("POST", "/v1/videos/generations"): _json({"request_id": "rp"}),
            ("GET", "/v1/videos/rp"): proxy,
        }
        stages: list[str] = []
        with _answering(routes) as seen, pytest.raises(VideoProviderError) as caught:
            await _make("xai", "grok-imagine-video-1.5", reached=stages.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert len([r for r in seen if r.method == "GET"]) == 1
        assert stages == ["submitted", "sent"]

    async def test_one_slow_request_past_the_deadline_is_a_timeout(self):
        def slow(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow", request=request)

        with (
            _answering({("POST", "/v1/videos/generations"): slow}),
            pytest.raises(VideoProviderError) as caught,
        ):
            await _make("xai", "grok-imagine-video-1.5", timeout_seconds=-1.0)

        assert caught.value.failure is VideoFailure.TIMED_OUT


class TestAnAnswerOfTheWrongShape:
    @pytest.mark.parametrize(
        ("provider", "model", "routes"),
        [
            (
                "google",
                "gemini-omni-1.1-flash",
                {("POST", "/v1beta/interactions"): _json({"steps": "nope"})},
            ),
            (
                "google",
                "gemini-omni-1.1-flash",
                {("POST", "/v1beta/interactions"): _json({})},
            ),
            (
                "google",
                "gemini-omni-1.1-flash",
                {
                    ("POST", "/v1beta/interactions"): _json(
                        {"steps": [{"type": "model_output", "content": 7}]}
                    )
                },
            ),
            (
                "byteplus",
                "dreamina-seedance-2-0-260128",
                {
                    ("POST", "/api/v3/contents/generations/tasks"): _json({"id": "c"}),
                    ("GET", "/api/v3/contents/generations/tasks/c"): _json(
                        {"status": "succeeded", "content": []}
                    ),
                },
            ),
            (
                "xai",
                "grok-imagine-video-1.5",
                {
                    ("POST", "/v1/videos/generations"): _json({"request_id": "r"}),
                    ("GET", "/v1/videos/r"): _json({"status": "done", "video": "x"}),
                },
            ),
            (
                "alibaba",
                "wan3.0-video",
                {
                    ("POST", "/api/v1/services/aigc/video-generation/video-synthesis"): _json(
                        {"output": []}
                    )
                },
            ),
            (
                "alibaba",
                "wan3.0-video",
                {
                    ("POST", "/api/v1/services/aigc/video-generation/video-synthesis"): _json(
                        {"output": {"task_id": "t"}}
                    ),
                    ("GET", "/api/v1/tasks/t"): _json({"output": "x"}),
                },
            ),
        ],
        ids=[
            "gemini steps",
            "gemini no steps",
            "gemini content",
            "byteplus content",
            "xai video",
            "alibaba create",
            "alibaba task",
        ],
    )
    async def test_is_unavailable_rather_than_a_crash(self, provider, model, routes):
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make(provider, model)

        assert caught.value.failure is VideoFailure.UNAVAILABLE

    @pytest.mark.parametrize(
        ("provider", "model", "path", "answer"),
        [
            (
                "byteplus",
                "dreamina-seedance-2-0-260128",
                "/api/v3/contents/generations/tasks",
                '{"id": ID}',
            ),
            ("xai", "grok-imagine-video-1.5", "/v1/videos/generations", '{"request_id": ID}'),
            (
                "alibaba",
                "wan3.0-video",
                "/api/v1/services/aigc/video-generation/video-synthesis",
                '{"output": {"task_id": ID}}',
            ),
        ],
        ids=["byteplus", "xai", "alibaba"],
    )
    @pytest.mark.parametrize(
        "job_id",
        ['"../balance"', '"a?b"', '"a#b"', '".."', '""', '"\\udc00"', f'"{"a" * 65536}"'],
        ids=["dot-segments", "query", "fragment", "parent", "empty", "lone surrogate", "too long"],
    )
    async def test_a_job_id_no_url_can_carry_leaves_the_job_unknown(
        self, provider, model, path, answer, job_id
    ):
        """The job exists, so it is `sent`, and its id is never put in a request
        that carries the key."""
        seen: list[str] = []
        body = answer.replace("ID", job_id).encode()
        routes = {("POST", path): lambda _r: httpx.Response(200, content=body)}
        with _answering(routes) as requests, pytest.raises(VideoProviderError) as caught:
            await _make(provider, model, reached=seen.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert seen == ["sent"]
        assert len(requests) == 1

    @pytest.mark.parametrize(
        "uri",
        [
            "/v1beta/files/a#b",
            "/v1beta/files/..",
            "/v1beta/files/\\udc00",
            "/v1beta/files/../files/other",
            "/v1beta/files/a b/files/other",
            f"/v1beta/files/{'a' * 65536}",
        ],
        ids=[
            "fragment",
            "parent",
            "lone surrogate",
            "a later segment",
            "a later segment again",
            "too long",
        ],
    )
    async def test_a_file_name_no_url_can_carry_is_unusable(self, uri):
        content = f'[{{"type": "video", "uri": "{uri}"}}]'
        answer = f'{{"steps": [{{"type": "model_output", "content": {content}}}]}}'.encode()
        routes = {("POST", "/v1beta/interactions"): lambda _r: httpx.Response(200, content=answer)}
        with _answering(routes) as requests, pytest.raises(VideoProviderError) as caught:
            await _make("google", "gemini-omni-1.1-flash")

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert len(requests) == 1

    @pytest.mark.parametrize(
        ("provider", "model", "submit", "poll", "answer"),
        [
            (
                "byteplus",
                "dreamina-seedance-2-0-260128",
                ("/api/v3/contents/generations/tasks", {"id": "c"}),
                "/api/v3/contents/generations/tasks/c",
                lambda status: {"status": status},
            ),
            (
                "xai",
                "grok-imagine-video-1.5",
                ("/v1/videos/generations", {"request_id": "r"}),
                "/v1/videos/r",
                lambda status: {"status": status},
            ),
            (
                "alibaba",
                "wan3.0-video",
                (
                    "/api/v1/services/aigc/video-generation/video-synthesis",
                    {"output": {"task_id": "t"}},
                ),
                "/api/v1/tasks/t",
                lambda status: {"output": {"task_status": status}},
            ),
        ],
        ids=["byteplus", "xai", "alibaba"],
    )
    @pytest.mark.parametrize(
        "status", [["running"], {"s": 1}, None, 7], ids=["list", "object", "null", "number"]
    )
    async def test_a_status_it_cannot_read_leaves_the_job_unknown(
        self, provider, model, submit, poll, answer, status
    ):
        """Not a failure: the accepted job may still be made and billed, so it is
        booked and answered rather than retried."""
        seen: list[str] = []
        routes = {("POST", submit[0]): _json(submit[1]), ("GET", poll): _json(answer(status))}
        with _answering(routes), pytest.raises(VideoProviderError) as caught:
            await _make(provider, model, reached=seen.append)

        assert caught.value.failure is VideoFailure.UNAVAILABLE
        assert seen == ["submitted", "sent"]

    async def test_an_alibaba_output_that_is_no_object_leaves_the_job_unknown(self):
        seen: list[str] = []
        routes = {
            ("POST", "/api/v1/services/aigc/video-generation/video-synthesis"): _json(
                {"output": {"task_id": "t"}}
            ),
            ("GET", "/api/v1/tasks/t"): _json({"output": "x"}),
        }
        with _answering(routes), pytest.raises(VideoProviderError):
            await _make("alibaba", "wan3.0-video", reached=seen.append)

        assert seen == ["submitted", "sent"]


@pytest.mark.parametrize(
    ("status", "body", "failure"),
    [
        (400, '{"error":{"details":[{"reason":"API_KEY_INVALID"}]}}', VideoFailure.CREDENTIALS),
        (408, "slow", VideoFailure.UNAVAILABLE),
    ],
    ids=["gemini bad key", "request timeout"],
)
async def test_the_providers_reason_outranks_its_status(status, body, failure):
    routes = {("POST", "/v1/videos/generations"): lambda _r: httpx.Response(status, text=body)}
    with _answering(routes), pytest.raises(VideoProviderError) as caught:
        await _make("xai", "grok-imagine-video-1.5")

    assert caught.value.failure is failure


def test_every_api_shape_the_catalog_accepts_has_a_client():
    from app.services.video_generation.clients import CLIENTS
    from app.services.video_models import SUPPORTED_APIS

    assert frozenset(CLIENTS) == SUPPORTED_APIS


def test_a_video_call_keeps_its_key_out_of_its_repr():
    from app.services.video_generation.clients import VideoCall

    call = VideoCall(
        provider="xai",
        base_url="https://x",
        api_key=KEY,
        model="m",
        prompt="p",
        resolution="720p",
        aspect_ratio="16:9",
    )

    assert KEY not in repr(call)


@pytest.mark.parametrize(
    ("status", "body", "failure"),
    [
        (500, "echo: invalid api key", VideoFailure.UNAVAILABLE),
        (429, "invalid api key", VideoFailure.RATE_LIMITED),
        (400, "value is case-sensitive", VideoFailure.REJECTED),
        (400, '{"code":"InputTextSensitiveContentDetected"}', VideoFailure.POLICY),
    ],
    ids=["outage echoing a key", "rate limit echoing a key", "case-sensitive", "sensitive content"],
)
async def test_the_status_is_read_before_the_body(status, body, failure):
    """A rate limit or an outage must not tell the operator to rotate a working key."""
    routes = {("POST", "/v1/videos/generations"): lambda _r: httpx.Response(status, text=body)}
    with _answering(routes), pytest.raises(VideoProviderError) as caught:
        await _make("xai", "grok-imagine-video-1.5")

    assert caught.value.failure is failure


async def test_an_xai_job_done_with_no_address_field_is_malformed_not_moderated():
    routes = {
        ("POST", "/v1/videos/generations"): _json({"request_id": "rx"}),
        ("GET", "/v1/videos/rx"): _json({"status": "done", "video": {"duration": 5}}),
    }
    with _answering(routes), pytest.raises(VideoProviderError) as caught:
        await _make("xai", "grok-imagine-video-1.5")

    assert caught.value.failure is VideoFailure.UNAVAILABLE


async def test_an_inline_gemini_clip_past_the_size_limit_is_refused_before_decoding(monkeypatch):
    monkeypatch.setattr(clients_module, "MAX_BYTES", 4)
    payload = {
        "steps": [
            {
                "type": "model_output",
                "content": [{"type": "video", "data": base64.b64encode(MP4).decode()}],
            }
        ]
    }
    with (
        _answering({("POST", "/v1beta/interactions"): _json(payload)}),
        pytest.raises(VideoProviderError) as caught,
    ):
        await _make("google", "gemini-omni-1.1-flash")

    assert caught.value.failure is VideoFailure.UNAVAILABLE


async def test_a_submit_answered_with_neither_success_nor_error_is_unavailable():
    """A redirect on the submit is not followed: the key would go with it."""
    routes = {("POST", "/v1/videos/generations"): _redirect("https://elsewhere.example/x")}
    with _answering(routes), pytest.raises(VideoProviderError) as caught:
        await _make("xai", "grok-imagine-video-1.5")

    assert caught.value.failure is VideoFailure.UNAVAILABLE


async def test_a_status_read_that_is_no_object_is_unavailable():
    routes = {
        ("POST", "/v1/videos/generations"): _json({"request_id": "rl"}),
        ("GET", "/v1/videos/rl"): _json([1, 2]),
    }
    with _answering(routes), pytest.raises(VideoProviderError) as caught:
        await _make("xai", "grok-imagine-video-1.5")

    assert caught.value.failure is VideoFailure.UNAVAILABLE


async def test_a_host_trickling_bytes_past_the_grace_period_times_out(monkeypatch):
    """A per-read timeout alone lets a byte every few seconds run for ever."""
    monkeypatch.setattr(clients_module, "DOWNLOAD_GRACE_SECONDS", 0.05)

    async def trickle():
        yield b"a"
        await asyncio.sleep(0.5)
        yield b"b"

    routes = {
        ("POST", "/v1/videos/generations"): _json({"request_id": "rt"}),
        ("GET", "/v1/videos/rt"): _json(
            {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
        ),
        ("GET", "/v.mp4"): lambda _r: httpx.Response(200, content=trickle()),
    }
    with _answering(routes), pytest.raises(VideoProviderError) as caught:
        await _make("xai", "grok-imagine-video-1.5", timeout_seconds=0.2)

    assert caught.value.failure is VideoFailure.TIMED_OUT


@pytest.mark.parametrize(
    ("provider", "model", "routes"),
    [
        (
            "byteplus",
            "dreamina-seedance-2-0-260128",
            {
                ("POST", "/api/v3/contents/generations/tasks"): _json({"id": "t1"}),
                ("GET", "/api/v3/contents/generations/tasks/t1"): _json(
                    {"status": "succeeded", "content": {"video_url": "https://cdn.example/v.mp4"}}
                ),
                ("GET", "/v.mp4"): _bytes(b"", status=403),
            },
        ),
        (
            "xai",
            "grok-imagine-video-1.5",
            {
                ("POST", "/v1/videos/generations"): _json({"request_id": "r1"}),
                ("GET", "/v1/videos/r1"): _json(
                    {"status": "done", "video": {"url": "https://vidgen.example/v.mp4"}}
                ),
                ("GET", "/v.mp4"): _bytes(b"", status=403),
            },
        ),
    ],
    ids=["byteplus", "xai"],
)
async def test_a_clip_made_and_not_fetched_reports_both_stages(provider, model, routes):
    """`made` is what tells the tool the provider billed a clip it could not hand over."""
    stages: list[str] = []
    with _answering(routes), pytest.raises(VideoProviderError):
        await _make(provider, model, reached=stages.append)

    assert stages == ["submitted", "made"]


async def test_a_call_cancelled_where_the_provider_has_no_cancel_just_stops(
    monkeypatch: pytest.MonkeyPatch,
):
    """xAI documents no cancel, so a run that went away sends nothing more."""
    monkeypatch.setattr(clients_module, "_pause", lambda _seconds: anyio.sleep(0.01))
    routes = {
        ("POST", "/v1/videos/generations"): _json({"request_id": "r2"}),
        ("GET", "/v1/videos/r2"): _json({"status": "pending"}),
    }
    with _answering(routes) as seen, anyio.move_on_after(0.2):
        await _make("xai", "grok-imagine-video-1.5")

    assert {r.method for r in seen} == {"POST", "GET"}


@pytest.mark.parametrize(
    ("answer", "stages"),
    [
        (httpx.ReadTimeout, ["sent"]),
        (httpx.RemoteProtocolError, ["sent"]),
        (httpx.ConnectError, []),
        (httpx.ConnectTimeout, []),
        (httpx.ProxyError, []),
    ],
    ids=["read-timeout", "dropped", "never-connected", "connect-timeout", "proxy-refused"],
)
async def test_a_creation_request_lost_in_transit_reports_sent_only_if_it_may_have_left(
    answer, stages
):
    """A job the provider may have taken with no answer to say so may be billed."""

    def lost(request: httpx.Request) -> httpx.Response:
        raise answer("lost", request=request)

    seen: list[str] = []
    with _answering({("POST", "/v1/videos/generations"): lost}), pytest.raises(VideoProviderError):
        await _make("xai", "grok-imagine-video-1.5", reached=seen.append)

    assert seen == stages


@pytest.mark.parametrize(
    ("provider", "model", "path"),
    [
        ("xai", "grok-imagine-video-1.5", "/v1/videos/generations"),
        ("byteplus", "dreamina-seedance-2-0-260128", "/api/v3/contents/generations/tasks"),
    ],
    ids=["xai", "byteplus"],
)
async def test_an_accepted_request_that_names_no_job_reports_sent(provider, model, path):
    seen: list[str] = []
    with _answering({("POST", path): _json({"status": "ok"})}), pytest.raises(VideoProviderError):
        await _make(provider, model, reached=seen.append)

    assert seen == ["sent"]


async def test_a_refused_submission_reports_no_stage():
    stages: list[str] = []
    routes = {("POST", "/v1/videos/generations"): lambda _r: httpx.Response(400, text="{}")}
    with _answering(routes), pytest.raises(VideoProviderError):
        await _make("xai", "grok-imagine-video-1.5", reached=stages.append)

    assert stages == []
