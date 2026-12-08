"""Quality gates. build.py fails loudly if any check fails."""
from __future__ import annotations

from pathlib import Path

from PIL import Image
import numpy as np

from . import config as C
from . import errors as E
from . import media
from .words import normalize


def _ok(name: str, ok: bool, detail: str, hard: bool = True) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail, "hard": hard}


def _fps(stream: dict) -> float:
    num, _, den = stream.get("r_frame_rate", "0/1").partition("/")
    try:
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def duration_range(n_words: int, mode: str | None = None) -> tuple:
    # Sentence-based lessons need more room than the original one-word Object format.
    if n_words == 3 and mode not in (None, "", "object"):
        return (20.0, 60.0)
    if n_words == 3:
        return C.DURATION_RANGE
    return (12.0, 60.0)       # custom word counts: relaxed range


def _stream_checks(path: str | Path, expected_total: float, lo: float, hi: float,
                   fps: int = C.FPS) -> list:
    """Codec / geometry / audio / duration / loudness checks shared by every video type."""
    res = []
    info = media.probe(path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
    res.append(_ok("video codec h264", v.get("codec_name") == "h264", str(v.get("codec_name"))))
    res.append(_ok("profile High", v.get("profile") == "High", str(v.get("profile"))))
    res.append(_ok("pixel format yuv420p", v.get("pix_fmt") == "yuv420p", str(v.get("pix_fmt"))))
    res.append(_ok("resolution 1080x1920", (v.get("width"), v.get("height")) == (C.W, C.H),
                   f"{v.get('width')}x{v.get('height')}"))
    res.append(_ok(f"{fps} fps", abs(_fps(v) - fps) < 0.01, f"{_fps(v):.3f}"))
    cs = v.get("color_space")
    res.append(_ok("colour space bt709", cs in (None, "bt709"), str(cs)))
    res.append(_ok("audio codec aac", a.get("codec_name") == "aac", str(a.get("codec_name"))))
    res.append(_ok("audio 48 kHz", str(a.get("sample_rate")) == str(C.AUDIO_RATE),
                   str(a.get("sample_rate"))))
    dur = float(info["format"]["duration"])
    res.append(_ok("duration in range", lo <= dur <= hi, f"{dur:.2f}s (allowed {lo:.0f}-{hi:.0f}s)"))
    vd, ad = float(v.get("duration", dur)), float(a.get("duration", dur))
    res.append(_ok("audio/video length match <=50 ms", abs(vd - ad) <= 0.05,
                   f"video {vd:.3f}s audio {ad:.3f}s diff {abs(vd - ad) * 1000:.0f} ms"))
    res.append(_ok("length equals timeline", abs(vd - expected_total) <= 0.05,
                   f"{vd:.3f}s vs plan {expected_total:.3f}s"))
    ld = media.measure_loudness(path)
    res.append(_ok("loudness within +-1 LU of -14", abs(ld["lufs"] - C.TARGET_LUFS) <= 1.0,
                   f"{ld['lufs']:.1f} LUFS"))
    if ld["true_peak"] is not None:
        res.append(_ok("true peak <= -1 dBTP", ld["true_peak"] <= C.TRUE_PEAK + 1e-6,
                       f"{ld['true_peak']:.2f} dBTP"))
    return res


def check_video(path: str | Path, n_words: int, words: list, image_infos: list,
                expected_total: float, mode: str | None = None) -> list:
    """Return the list of check results (see _ok)."""
    lo, hi = duration_range(n_words, mode)
    res = _stream_checks(path, expected_total, lo, hi)
    # words
    norm = [normalize(w) for w in words]
    res.append(_ok("no duplicate words", len(set(norm)) == len(norm), ", ".join(words)))
    res.append(_ok("word count", len(words) == n_words, f"{len(words)} words"))
    # images: flagged if upscaled; hard fail only for extreme upscaling
    for w, inf in zip(words, image_infos):
        flagged = inf["upscaled"] or inf["upscaled_at_zoom"]
        extreme = inf["cover_scale"] > 2.0
        res.append(_ok(f"image resolution: {w}", not extreme,
                       f"{inf['width']}x{inf['height']}" + (" (FLAGGED: upscaled)" if flagged else ""),
                       hard=True))
    return res


# ---------------------------------------------------------------- short modes
def short_duration_range(n_items: int) -> tuple:
    """Allowed length of a short-mode lesson video: a few seconds minimum per item
    (intro/outro included) up to ~36 s per item. Replaces the old three-word rule."""
    n = max(1, int(n_items))
    return (6.0 * n + 6.0, 36.0 * n + 12.0)


def check_narration(tl, clips: dict) -> list:
    """Every narrated step must have a real, audible clip of the duration the timeline used."""
    res = []
    bad = []
    for ev in tl.events:
        for c in ev.clips:
            x = clips.get(c.key)
            if x is None or len(x) == 0:
                bad.append(f"{c.key}: missing")
                continue
            dur = len(x) / C.AUDIO_RATE
            rms = float(np.sqrt(np.mean(np.asarray(x, dtype=np.float64) ** 2)))
            if dur < 0.15 or rms < 0.005:
                bad.append(f"{c.key}: silent or too short ({dur:.2f}s, rms {rms:.4f})")
            elif abs(dur - c.duration) > 1e-3:
                bad.append(f"{c.key}: timeline used {c.duration:.3f}s but clip is {dur:.3f}s")
    res.append(_ok("narration clips audible and match the timeline", not bad,
                   "; ".join(bad[:5]) or f"{sum(len(e.clips) for e in tl.events)} clips"))
    unnarrated = [ev.uid for ev in tl.events if ev.kind in ("content", "intro", "outro") and not ev.clips]
    res.append(_ok("every content step is narrated", not unnarrated, ", ".join(unnarrated) or "all steps"))
    return res


def check_short_video(path: str | Path, mode: str, item_ids: list, image_infos: dict,
                      expected_total: float, tl=None, clips: dict | None = None,
                      required_images: bool = False, displayed: list | None = None,
                      mock: bool = False) -> list:
    """Quality gate for the five short learning modes (no old three-word rules)."""
    lo, hi = short_duration_range(len(item_ids))
    if tl is not None:      # optional fields / long dialogues legitimately need more time
        spoken = sum(len(c.text) for c in tl.clips())
        hi = max(hi, 0.12 * spoken + 2.0 * len(tl.events) + 12.0)
    res = _stream_checks(path, expected_total, lo, hi, tl.fps if tl is not None else C.FPS)
    res.append(_ok("items selected", len(item_ids) >= 1, f"{len(item_ids)} items"))
    res.append(_ok("no duplicate items", len(set(item_ids)) == len(item_ids), ", ".join(item_ids)))
    if required_images:
        missing = [i for i in item_ids if i not in image_infos]
        res.append(_ok("required image present for every item", not missing,
                       ", ".join(missing) or f"{len(item_ids)} images"))
    for item_id, inf in image_infos.items():
        flagged = inf["upscaled"] or inf["upscaled_at_zoom"]
        res.append(_ok(f"image resolution: {item_id}", inf["cover_scale"] <= 2.0,
                       f"{inf['width']}x{inf['height']}" + (" (FLAGGED: upscaled)" if flagged else "")))
    if tl is not None:
        from . import short_timeline as ST
        problems = ST.validate_timeline(tl)
        res.append(_ok("timeline consistent", not problems, "; ".join(problems[:4]) or f"{len(tl.events)} steps"))
        if clips is not None:
            res += check_narration(tl, clips)
    if displayed is not None:
        bad = [t for t in displayed if not str(t).isascii()]
        res.append(_ok("video text is ASCII English", not bad, "; ".join(map(repr, bad[:3])) or "ok"))
    res.append(_ok("voice is real speech (not mock tones)", not mock,
                   "mock tones" if mock else "TTS provider audio", hard=False))
    return res


def check_assets(paths: dict, min_size: int = 1000) -> list:
    res = []
    for name, p in paths.items():
        ok = Path(p).exists() and Path(p).stat().st_size > min_size
        res.append(_ok(f"asset present: {name}", ok, str(p)))
    return res


def check_frame_not_blank(jpg: str | Path) -> dict:
    arr = np.asarray(Image.open(jpg).convert("L"), dtype=np.float32)
    return _ok("cover frame not blank", float(arr.std()) > 12.0, f"std={arr.std():.1f}")


def assert_all(results: list) -> None:
    failed = [r for r in results if r["hard"] and not r["ok"]]
    if failed:
        msg = "; ".join(f"{r['name']} -> {r['detail']}" for r in failed)
        raise E.WCError(E.GATE_FAILED, msg, "quality")
