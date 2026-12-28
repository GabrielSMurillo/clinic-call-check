"""OpenTelemetry spans for each stage of a call: hearing, model and voice.

LiveKit already traces its own steps. This adds the two local stages, keeps names and times only
(never what was said), and gives each call its own list.
"""

import statistics

from livekit.agents import telemetry
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

STAGES = {"hearing": "hearing", "llm_request": "model", "voice": "voice"}

tracer = trace.get_tracer("clinic-call-check")
_spans = InMemorySpanExporter()


def start() -> None:
    global tracer
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(_spans))
    telemetry.set_tracer_provider(provider, allow_pii=False)
    tracer = provider.get_tracer("clinic-call-check")


def take() -> list[dict]:
    """The spans since the last time, oldest first. Times are in seconds from the first one."""
    spans = sorted(_spans.get_finished_spans(), key=lambda s: s.start_time)
    _spans.clear()
    zero = spans[0].start_time if spans else 0
    return [
        {
            "name": s.name,
            "start_s": round((s.start_time - zero) / 1e9, 3),
            "seconds": round((s.end_time - s.start_time) / 1e9, 3),
        }
        for s in spans
    ]


def by_stage(spans: list[dict]) -> dict[str, dict]:
    result = {}
    for name, stage in STAGES.items():
        times = [s["seconds"] for s in spans if s["name"] == name]
        if times:
            result[stage] = {
                "times": len(times),
                "median_s": round(statistics.median(times), 2),
                "max_s": round(max(times), 2),
            }
    return result
