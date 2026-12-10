"""Speech dataset collection - logic copied from the user script ``collect.py``
(read-only source in C:/Project/referances/downloader-ui/).

Downloads audio + Turkish subtitles, cuts clips at subtitle timings, writes manifests.
Refactored only as needed: the output folder is a parameter instead of an argv global,
``print`` became a ``log`` callback, cookies come from Settings. Parsing is unchanged.

Layout under ``out``::

    manifest.jsonl            all clips (use this for training)
    done.txt                  downloaded videos (skipped on re-run; yt-dlp download archive)
    no_transcript.txt         videos without Turkish subtitles
    videos/<platform>_<id>/
      info.json  source/audio.wav  source/altyazi.<lang>.vtt
      clips/0000.wav ...  transcripts/0000.txt ...  manifest.jsonl
"""
from __future__ import annotations

import json
import re
import wave
from pathlib import Path
from typing import Any, Callable, Iterator

TR = ["tr", "tr-TR", "tr-orig"]
MIN_S, MAX_S = 1.0, 30.0


def read_links_text(text: str) -> Iterator[tuple[str, bool]]:
    """Same rules as ``collect.read_links`` but on text: ``URL`` or ``URL izinli``, ``#`` = comment."""
    for line in text.replace("\ufeff", "").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            permitted = line.endswith(" izinli")
            yield line.removesuffix(" izinli").strip(), permitted


def ts(s):
    h, m, rest = ("0:" + s if s.count(":") == 1 else s).split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest.replace(",", "."))


def parse_vtt(text, auto):
    """(start, end, text) list. Auto subtitles repeat lines while scrolling; keep only the new line."""
    cues, last = [], None
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        m = re.search(r"([\d:.,]+)\s+-->\s+([\d:.,]+)", block)
        if not m:
            continue
        start, end = ts(m[1]), ts(m[2])
        lines = [re.sub(r"<[^>]+>", "", l).strip() for l in block[m.end():].split("\n")[1:]]  # [0]: rest of the timing line
        lines = [l for l in lines if l]
        if not lines or end - start < 0.05:
            continue
        line = lines[-1] if auto else " ".join(lines)
        if line != last:
            cues.append((start, end, line))
            last = line
    return cues


def merge(cues, max_len=15.0, max_gap=0.5):
    """Merge consecutive short cues into sentence blocks no longer than max_len seconds."""
    out = []
    for s, e, t in cues:
        if out and s - out[-1][1] <= max_gap and e - out[-1][0] <= max_len:
            out[-1] = (out[-1][0], e, out[-1][2] + " " + t)
        else:
            out.append((s, e, t))
    return out


def cut(wav_path, cues, clips_dir):
    clips_dir.mkdir(parents=True, exist_ok=True)
    with wave.open(str(wav_path)) as src:
        rate, params = src.getframerate(), src.getparams()
        for i, (s, e, _) in enumerate(cues):
            src.setpos(int(s * rate))
            frames = src.readframes(int((e - s) * rate))
            with wave.open(str(clips_dir / f"{i:04d}.wav"), "wb") as dst:
                dst.setparams(params)
                dst.writeframes(frames)


def ydl_options(out: Path, cookies_file: str = "", cookies_browser: str = "",
                ffmpeg_location: str | None = None) -> dict[str, Any]:
    videos = out / "videos"
    src = str(videos / "%(extractor)s_%(id)s" / "source")
    opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "outtmpl": {"default": src + "/audio.%(ext)s", "subtitle": src + "/altyazi.%(ext)s"},
        "writesubtitles": True, "writeautomaticsub": True,
        "subtitleslangs": TR, "subtitlesformat": "vtt",  # excludes machine translations like tr-xx
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "wav"}],
        "postprocessor_args": {"extractaudio": ["-ar", "16000", "-ac", "1"]},
        "download_archive": str(out / "done.txt"),
        "sleep_interval": 5, "max_sleep_interval": 15,  # avoid getting the IP blocked
        "ignoreerrors": True, "quiet": True, "no_warnings": True, "noprogress": True,
    }
    if cookies_file and Path(cookies_file).is_file():
        opts["cookiefile"] = str(cookies_file)
    elif cookies_browser:
        opts["cookiesfrombrowser"] = (cookies_browser, None, None, None)
    if ffmpeg_location:
        opts["ffmpeg_location"] = ffmpeg_location
    return opts


def process(out: Path, info, link, permitted, man, missing, log: Callable[[str], None]) -> dict[str, Any]:
    """Same as ``collect.process``; returns a summary dict for the run result."""
    videos = out / "videos"
    url = info.get("webpage_url") or link
    vid = f"{info['extractor']}_{info['id']}"
    vdir = videos / vid
    wav = vdir / "source" / "audio.wav"
    summary = {"url": url, "title": info.get("title"), "clip_count": 0, "transcript_type": None, "status": "ok"}
    if not wav.exists():
        log(f"audio conversion failed: {url}")
        summary["status"] = "audio_failed"
        return summary
    manual = [l for l in TR if l in (info.get("subtitles") or {})]
    langs = [l for l in (manual or TR) if (vdir / "source" / f"altyazi.{l}.vtt").exists()]
    sub_type = ("manual" if manual else "auto") if langs else "none"
    cues = []
    if langs:
        vtt = (vdir / "source" / f"altyazi.{langs[0]}.vtt").read_text(encoding="utf-8")
        cues = [c for c in merge(parse_vtt(vtt, not manual)) if MIN_S <= c[1] - c[0] <= MAX_S]
    meta = {
        "video": vid, "url": url, "link": link, "platform": info.get("extractor_key"),
        "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
        "upload_date": info.get("upload_date"), "video_duration": info.get("duration"),
        "license": info.get("license"), "izinli": permitted,
        "transcript_type": sub_type, "transcript_lang": langs[0] if langs else None,
        "clip_count": len(cues), "clips_total_sec": round(sum(e - s for s, e, _ in cues), 1),
    }
    (vdir / "info.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["transcript_type"] = sub_type
    if not cues:
        missing.write(f"{url}\t{vid}\n")
        log(f"no subtitles: {url}")
        summary["status"] = "no_transcript"
        return summary
    cut(wav, cues, vdir / "clips")
    (vdir / "transcripts").mkdir(exist_ok=True)
    with open(vdir / "manifest.jsonl", "w", encoding="utf-8") as vman:
        for i, (s, e, text) in enumerate(cues):
            (vdir / "transcripts" / f"{i:04d}.txt").write_text(text, encoding="utf-8")
            row = json.dumps({
                "audio": f"videos/{vid}/clips/{i:04d}.wav", "text": text,
                "duration": round(e - s, 2), "start": round(s, 2), "end": round(e, 2),
                "transcript_type": sub_type, "izinli": permitted, "license": meta["license"],
                "video": vid, "title": meta["title"], "channel": meta["channel"],
                "platform": meta["platform"], "url": url,
            }, ensure_ascii=False) + "\n"
            man.write(row)
            vman.write(row)
    log(f"{len(cues)} clips ({sub_type}): {url}")
    summary["clip_count"] = len(cues)
    return summary
