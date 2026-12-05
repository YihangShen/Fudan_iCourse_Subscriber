"""Assemble LLM input by aligning ASR segments and PPT OCR text in 10-min buckets.

Two flavors:
  - assemble_bucketed(): for new lectures (segments captured during ASR, in-memory)
  - assemble_flat():     for old lectures (only joined transcript text)

Important: transcript segments are NEVER persisted. They are produced by the
transcriber, used here at prompt-build time, and discarded. The DB stores only
the joined transcript string. This avoids doubling text storage.
"""

from __future__ import annotations

import base64
import io
import json
from collections import defaultdict

from src.ai.ppt_dedup import clean_ppt_text, dedup_text_subset

BUCKET_SIZE_SEC = 600  # 10 minutes


def _format_timestamp(seconds: int) -> str:
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def assemble_bucketed(
    transcript_segments: list[dict], ppt_pages: list[dict],
) -> str:
    asr_by_bucket = defaultdict(list)
    for seg in transcript_segments or []:
        bucket = int(seg.get("start_ms", 0)) // 1000 // BUCKET_SIZE_SEC
        text = (seg.get("text") or "").strip()
        if text:
            asr_by_bucket[bucket].append(text)

    ppt_by_bucket = defaultdict(list)
    for page in ppt_pages or []:
        bucket = int(page.get("created_sec", 0)) // BUCKET_SIZE_SEC
        ppt_by_bucket[bucket].append(page)

    all_buckets = sorted(set(asr_by_bucket.keys()) | set(ppt_by_bucket.keys()))
    if not all_buckets:
        return ""

    out = []
    for b in all_buckets:
        start = b * BUCKET_SIZE_SEC
        end = (b + 1) * BUCKET_SIZE_SEC
        out.append(
            f"\n=== 时间段 {_format_timestamp(start)} – "
            f"{_format_timestamp(end)} ===\n"
        )

        asr_text = " ".join(asr_by_bucket.get(b, []))
        if asr_text:
            out.append("【音频转录】")
            out.append(asr_text)
            out.append("")

        pages = ppt_by_bucket.get(b, [])
        if pages:
            out.append("【PPT 文字识别】")
            for p in pages:
                ts = _format_timestamp(int(p["created_sec"]))
                page_num = p.get("page_num", "")
                tag = f"[页 {page_num} @ {ts}]" if page_num else f"[@ {ts}]"
                text = clean_ppt_text(p.get("text") or "").strip()
                if text:
                    out.append(f"{tag}\n{text}")
            out.append("")

    return "\n".join(out).strip()


def assemble_flat(transcript: str, ppt_pages: list[dict]) -> str:
    parts = []
    if transcript and transcript.strip():
        parts.append("【音频转录（无时间轴）】")
        parts.append(transcript.strip())
        parts.append("")
    if ppt_pages:
        parts.append("【PPT 文字识别（按出现顺序）】")
        sorted_pages = sorted(
            ppt_pages, key=lambda p: int(p.get("created_sec", 0))
        )
        for p in sorted_pages:
            ts = _format_timestamp(int(p.get("created_sec", 0)))
            page_num = p.get("page_num", "")
            tag = f"[页 {page_num} @ {ts}]" if page_num else f"[@ {ts}]"
            text = (p.get("text") or "").strip()
            if text:
                parts.append(f"{tag}\n{text}")
        parts.append("")
    return "\n".join(parts).strip()


def assemble(
    transcript: str,
    transcript_segments: list[dict] | None,
    ppt_pages: list[dict] | None,
) -> tuple[str, str]:
    """Single entry point used by main.py.

    Args:
        transcript: joined transcript string (always available; persisted in DB).
        transcript_segments: in-memory list of {start_ms, end_ms, text}, or None
            for re-summarized old lectures.
        ppt_pages: list of {created_sec, page_num, text}; usually loaded from
            DB's ppt_ocr JSON column. Can be empty for transition cases.

    Returns:
        (assembled_text, mode) where mode is 'bucketed' or 'flat'.
    """
    pages = dedup_text_subset(ppt_pages or [])
    if transcript_segments:
        return assemble_bucketed(transcript_segments, pages), "bucketed"
    return assemble_flat(transcript or "", pages), "flat"


def encode_ppt_image(
    image_bytes: bytes,
    max_side: int = 1280,
    quality: int = 82,
) -> str | None:
    """Resize and JPEG-encode a PPT screenshot into a data URI for VLM input."""
    if not image_bytes:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image_bytes)) as img:
            if img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info
            ):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                rgb = bg
            elif img.mode != "RGB":
                rgb = img.convert("RGB")
            else:
                rgb = img.copy()

        if max_side > 0 and max(rgb.size) > max_side:
            resample = getattr(
                getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC
            )
            rgb.thumbnail((max_side, max_side), resample)

        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=quality, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"
    except Exception as e:
        print(f"[Bucketer] Failed to encode PPT image: {type(e).__name__}: {e}")
        return None


def select_vision_page_nums(
    pages: list[dict],
    max_images: int,
) -> set[int]:
    """Select up to ``max_images`` page_nums uniformly across ``pages``.

    Always preserves the first and last slide when downsampling so lecture
    coverage spans start-to-end evenly.
    """
    if max_images <= 0 or not pages:
        return set()
    n = len(pages)
    if n <= max_images:
        return {int(p["page_num"]) for p in pages}
    if max_images == 1:
        return {int(pages[0]["page_num"])}
    indices = {round(i * (n - 1) / (max_images - 1)) for i in range(max_images)}
    return {int(pages[idx]["page_num"]) for idx in indices}


def _coalesce_text_parts(parts: list[dict]) -> list[dict]:
    """Merge adjacent text content blocks to keep multimodal payloads tidy."""
    merged: list[dict] = []
    for part in parts:
        if part.get("type") == "text":
            text = part.get("text") or ""
            if not text:
                continue
            if merged and merged[-1].get("type") == "text":
                merged[-1]["text"] += "\n" + text
            else:
                merged.append({"type": "text", "text": text})
        else:
            merged.append(part)
    return merged


def _append_page_multimodal(
    parts: list[dict],
    page: dict,
    data_uri: str | None,
    detail: str,
    *,
    clean_text: bool,
) -> bool:
    ts = _format_timestamp(int(page.get("created_sec", 0)))
    page_num = page.get("page_num", "")
    tag = f"[页 {page_num} @ {ts}]" if page_num else f"[@ {ts}]"
    raw_text = page.get("text") or ""
    text = clean_ppt_text(raw_text).strip() if clean_text else raw_text.strip()

    if data_uri:
        label = f"{tag}\n（辅助 OCR：{text}）" if text else f"{tag}（原图如下）"
        parts.append({"type": "text", "text": label})
        parts.append({
            "type": "image_url",
            "image_url": {"url": data_uri, "detail": detail},
        })
        return True
    if text:
        parts.append({"type": "text", "text": f"{tag}\n{text}"})
    return False


def assemble_multimodal(
    transcript: str,
    transcript_segments: list[dict] | None,
    ppt_pages: list[dict] | None,
    page_images: dict[int, bytes] | None,
    *,
    max_images: int = 60,
    max_side: int = 1280,
    quality: int = 82,
    detail: str = "high",
    already_deduped: bool = False,
) -> tuple[str, list[dict] | None, str, int]:
    """Assemble both plain-text fallback and interleaved multimodal parts.

    Returns:
        (text_fallback, multimodal_parts, mode, image_count)
        ``multimodal_parts`` is None when no images are available/encoded.
    """
    pages = list(ppt_pages or [])
    if not already_deduped:
        pages = dedup_text_subset(pages)

    if transcript_segments:
        text_fallback = assemble_bucketed(transcript_segments, pages)
        mode = "bucketed"
    else:
        text_fallback = assemble_flat(transcript or "", pages)
        mode = "flat"

    if not page_images or max_images <= 0:
        return text_fallback, None, mode, 0

    sorted_pages = sorted(pages, key=lambda p: int(p.get("created_sec", 0)))
    pages_with_img = [
        p for p in sorted_pages
        if p.get("page_num") is not None and int(p["page_num"]) in page_images
    ]
    selected_nums = select_vision_page_nums(pages_with_img, max_images)
    if not selected_nums:
        return text_fallback, None, mode, 0

    encoded_uris: dict[int, str] = {}
    for pn in sorted(selected_nums):
        uri = encode_ppt_image(
            page_images[pn], max_side=max_side, quality=quality,
        )
        if uri:
            encoded_uris[pn] = uri

    if not encoded_uris:
        return text_fallback, None, mode, 0

    parts: list[dict] = []
    img_count = 0

    if transcript_segments:
        asr_by_bucket = defaultdict(list)
        for seg in transcript_segments:
            bucket = int(seg.get("start_ms", 0)) // 1000 // BUCKET_SIZE_SEC
            text = (seg.get("text") or "").strip()
            if text:
                asr_by_bucket[bucket].append(text)

        ppt_by_bucket = defaultdict(list)
        for page in sorted_pages:
            bucket = int(page.get("created_sec", 0)) // BUCKET_SIZE_SEC
            ppt_by_bucket[bucket].append(page)

        all_buckets = sorted(set(asr_by_bucket.keys()) | set(ppt_by_bucket.keys()))
        for b in all_buckets:
            start = b * BUCKET_SIZE_SEC
            end = (b + 1) * BUCKET_SIZE_SEC
            parts.append({
                "type": "text",
                "text": (
                    f"\n=== 时间段 {_format_timestamp(start)} – "
                    f"{_format_timestamp(end)} ===\n"
                ),
            })
            asr_text = " ".join(asr_by_bucket.get(b, []))
            if asr_text:
                parts.append({"type": "text", "text": f"【音频转录】\n{asr_text}\n"})
            b_pages = ppt_by_bucket.get(b, [])
            if b_pages:
                parts.append({"type": "text", "text": "【PPT 截屏与文字参考】"})
                for p in b_pages:
                    pn = p.get("page_num")
                    uri = encoded_uris.get(int(pn)) if pn is not None else None
                    if _append_page_multimodal(
                        parts, p, uri, detail, clean_text=True,
                    ):
                        img_count += 1
    else:
        if transcript and transcript.strip():
            parts.append({
                "type": "text",
                "text": f"【音频转录（无时间轴）】\n{transcript.strip()}\n",
            })
        if sorted_pages:
            parts.append({
                "type": "text",
                "text": "【PPT 截屏与文字参考（按出现顺序）】",
            })
            for p in sorted_pages:
                pn = p.get("page_num")
                uri = encoded_uris.get(int(pn)) if pn is not None else None
                if _append_page_multimodal(
                    parts, p, uri, detail, clean_text=False,
                ):
                    img_count += 1

    if img_count == 0:
        return text_fallback, None, mode, 0

    return text_fallback, _coalesce_text_parts(parts), f"{mode}+vision", img_count
