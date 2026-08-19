import base64
import io
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.constant import load_dotenv
from docling.datamodel.base_models import DocumentStream, InputFormat
from docling.datamodel.pipeline_options import (
    EasyOcrOptions,
    PdfPipelineOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import TextItem
from groq import Groq

import re

_THINK_TAG_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


logger = logging.getLogger(__name__)

_vlm_client = Groq()  # reads GROQ_API_KEY from the environment, same as answer_generation.py

# Pages with fewer native characters than this are treated as "flattened
# design" pages (headings/paragraphs baked into a background image rather
# than kept as real text) and get a second, full-page-OCR pass.
LOW_TEXT_CHAR_THRESHOLD = 30

# Only call the vision model when OCR on a picture's bounding box found
# next to nothing -- logos and text-heavy images are handled by OCR alone,
# for free, with no API call.
OCR_SUFFICIENT_CHAR_THRESHOLD = 5

MAX_VLM_WORKERS = 5

# Without a timeout, a single slow/hanging Groq response occupies one of
# the MAX_VLM_WORKERS threads indefinitely -- with only 5 workers total,
# even one or two stuck calls can stall the whole batch for a very long
# time with no visible error. 60s is generous for a single image
# description; if it needs more than that, something's wrong and it's
# better to fail that one image and move on than block silently.
_VLM_CALL_TIMEOUT_SECONDS = 60

# Images sent to the VLM are downscaled to this max dimension before
# encoding. This is separate from `images_scale` above (which controls
# resolution for LOCAL OCR accuracy and should stay high) -- a smaller
# image is usually just as legible to a vision model for transcription
# purposes, while uploading and processing much faster over the network.
_VLM_MAX_IMAGE_DIMENSION = 1280

_GROQ_VLM_MODEL = "qwen/qwen3.6-27b"

_DEFAULT_PROMPT = (
    "Describe this image factually in 2-3 sentences. "
    "If it contains any text, numbers, or labels, transcribe them exactly."
)
_CHART_PROMPT = (
    "This image is a chart or graph. Extract ALL data points, axis labels, "
    "categories, legend entries, and numeric values shown, as precisely as "
    "possible. List them out (e.g. 'Q1: 120, Q2: 150, Q3: 90'). Then give one "
    "sentence summarizing the overall trend. Do not skip any visible numbers."
)
_LOGO_PROMPT = (
    "This image is a logo, letterhead, or brand mark. Transcribe any visible "
    "text or company name exactly as written. Do not describe the visual style."
)
_CHART_CLASSES = {"bar_chart", "line_chart", "pie_chart", "flow_chart", "scatter_chart", "chart"}


def _build_pipeline_options(*, force_full_page_ocr: bool, images_scale: float = 2.0) -> PdfPipelineOptions:
    options = PdfPipelineOptions()
    options.do_ocr = True
    options.ocr_options = EasyOcrOptions(force_full_page_ocr=force_full_page_ocr)
    options.do_table_structure = True
    options.generate_picture_images = True
    options.images_scale = images_scale
    options.do_picture_classification = True
    options.do_picture_description = False  # we call the VLM ourselves, per-class, only when needed
    return options


# Two converters: a cheap normal pass, and an expensive full-page-OCR pass
# reserved for pages that come back near-empty from the normal pass.
_normal_converter = DocumentConverter(
    format_options={
        InputFormat.PDF: PdfFormatOption(pipeline_options=_build_pipeline_options(force_full_page_ocr=False))
    }
)
_full_ocr_converter = DocumentConverter(
    format_options={
        InputFormat.PDF: PdfFormatOption(pipeline_options=_build_pipeline_options(force_full_page_ocr=True, images_scale=1.3))
    }
)

def convert_pdf(file_bytes: bytes):
    """Two-pass conversion.

    Normal pass first (selective OCR, fast). Any page that comes back with
    little/no text is treated as a "flattened design" page -- text baked
    into a background image rather than kept as real text -- and the whole
    document is re-run through a full-page-OCR pass; only the flagged
    pages' text is taken from that second pass, everything else keeps the
    normal pass's output.

    Returns (doc, pages) where `doc` is the DoclingDocument used afterward
    for picture extraction, and `pages` is a list of (page_number,
    page_text), merged from whichever pass produced usable text for that
    page.
    """
    source = DocumentStream(name="document.pdf", stream=io.BytesIO(file_bytes))
    t0 = time.monotonic()
    result = _normal_converter.convert(source)
    doc = result.document
    num_pages = len(doc.pages)
    logger.info("Normal pass extracted %d pages in %.1fs", num_pages, time.monotonic() - t0)

    pages: list[tuple[int, str]] = []
    low_text_page_numbers: list[int] = []

    for page_number in range(1, num_pages + 1):
        text = doc.export_to_markdown(page_no=page_number).strip()
        pages.append((page_number, text))
        if len(text) < LOW_TEXT_CHAR_THRESHOLD:
            low_text_page_numbers.append(page_number)

    if low_text_page_numbers:
        logger.info(
            "Re-running full-page OCR for %d/%d low-text pages",
            len(low_text_page_numbers), num_pages,
        )
        t1 = time.monotonic()
        source2 = DocumentStream(name="document.pdf", stream=io.BytesIO(file_bytes))
        ocr_result = _full_ocr_converter.convert(source2)
        ocr_doc = ocr_result.document

        low_text_set = set(low_text_page_numbers)
        pages = [
            (
                page_number,
                ocr_doc.export_to_markdown(page_no=page_number).strip()
                if page_number in low_text_set else text,
            )
            for page_number, text in pages
        ]
        logger.info("Full-page OCR pass complete in %.1fs", time.monotonic() - t1)

    return doc, pages


def _classify_picture(picture) -> str | None:
    if not picture.annotations:
        return None
    for ann in picture.annotations:
        if getattr(ann, "predicted_classes", None):
            return ann.predicted_classes[0].class_name
    return None


def _prompt_for_class(predicted_class: str | None) -> str:
    if predicted_class in _CHART_CLASSES:
        return _CHART_PROMPT
    if predicted_class == "logo":
        return _LOGO_PROMPT
    return _DEFAULT_PROMPT


def _downscale_for_vlm(pil_image):
    """Shrink an image so its longest side is at most _VLM_MAX_IMAGE_DIMENSION,
    keeping aspect ratio. No-op if it's already smaller than that.

    This only affects what's sent to the VLM API -- the original crop (at
    the full images_scale resolution) is untouched everywhere else.
    """
    width, height = pil_image.size
    longest_side = max(width, height)
    if longest_side <= _VLM_MAX_IMAGE_DIMENSION:
        return pil_image

    scale = _VLM_MAX_IMAGE_DIMENSION / longest_side
    new_size = (int(width * scale), int(height * scale))
    return pil_image.resize(new_size)


def _describe_image(pil_image, prompt: str) -> str:
    small_image = _downscale_for_vlm(pil_image)

    buf = io.BytesIO()
    small_image.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()

    response = _vlm_client.chat.completions.create(
        model=_GROQ_VLM_MODEL,
        max_tokens=1000,
        timeout=_VLM_CALL_TIMEOUT_SECONDS,
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ],
        }],
    )
    content = response.choices[0].message.content
    content = _THINK_TAG_RE.sub("", content)  # strip the model's chain-of-thought, keep only the final answer
    return content.strip()


def extract_page_images(doc) -> list[dict]:
    """Walk every embedded picture in the doc (photos, logos, charts...).

    For each picture: OCR its bounding box first (free, local). Only call
    the Groq vision model if OCR found next to nothing -- e.g. a genuine
    photo or a chart with no printed data labels. Returns one record per
    image that produced non-empty content.
    """
    pending: list[dict] = []
    for picture in doc.pictures:
        pil_image = picture.get_image(doc)
        if pil_image is None:
            continue

        ocr_text = " ".join(
            item.text
            for item, _ in doc.iterate_items(root=picture, traverse_pictures=True)
            if isinstance(item, TextItem)
        ).strip()

        pending.append({
            "picture": picture,
            "pil_image": pil_image,
            "ocr_text": ocr_text,
            "predicted_class": _classify_picture(picture),
            "page_number": picture.prov[0].page_no if picture.prov else None,
            "needs_vlm": len(ocr_text) < OCR_SUFFICIENT_CHAR_THRESHOLD,
        })

    logger.info("Found %d embedded pictures total", len(pending))

    if not pending:
        return []

    to_describe = [item for item in pending if item["needs_vlm"]]
    descriptions: dict[int, str] = {}

    if to_describe:
        logger.info(
            "%d/%d pictures need a VLM call (OCR alone found little/no text on the rest)",
            len(to_describe), len(pending),
        )
        completed = 0
        with ThreadPoolExecutor(max_workers=MAX_VLM_WORKERS) as executor:
            future_to_item = {
                executor.submit(_describe_image, item["pil_image"], _prompt_for_class(item["predicted_class"])): item
                for item in to_describe
            }
            for future in as_completed(future_to_item):
                item = future_to_item[future]
                completed += 1
                try:
                    descriptions[id(item)] = future.result()
                    logger.info(
                        "VLM description %d/%d done (page %s)",
                        completed, len(to_describe), item["page_number"],
                    )
                except Exception:
                    logger.exception(
                        "VLM description %d/%d FAILED for picture %s (page %s) -- continuing without it",
                        completed, len(to_describe), item["picture"].self_ref, item["page_number"],
                    )
                    descriptions[id(item)] = ""

    records: list[dict] = []
    for item in pending:
        description = descriptions.get(id(item), "")
        combined = "\n".join(part for part in (description, item["ocr_text"]) if part)
        if not combined:
            continue

        buf = io.BytesIO()
        item["pil_image"].save(buf, format="PNG")

        records.append({
            "page_number": item["page_number"],
            "text": combined,
            "image_bytes": buf.getvalue(),
            "source_ref": item["picture"].self_ref,
            "picture_class": item["predicted_class"],
        })

    return records