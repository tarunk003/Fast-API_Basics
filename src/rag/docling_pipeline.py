import base64
import io
import logging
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


def _build_pipeline_options(*, force_full_page_ocr: bool) -> PdfPipelineOptions:
    options = PdfPipelineOptions()
    options.do_ocr = True
    options.ocr_options = EasyOcrOptions(force_full_page_ocr=force_full_page_ocr)
    options.do_table_structure = True
    options.generate_picture_images = True
    options.images_scale = 2.0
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
        InputFormat.PDF: PdfFormatOption(pipeline_options=_build_pipeline_options(force_full_page_ocr=True))
    }
)


def convert_pdf(file_bytes: bytes):
    """Two-pass conversion: normal pass first, then a full-page-OCR pass
    reserved for pages that came back with little/no native text.

    Returns (doc, pages) where `doc` is the DoclingDocument from the normal
    pass (used afterward for picture extraction) and `pages` is a list of
    (page_number, page_text), merged from whichever pass produced usable
    text for that page.
    """
    source = DocumentStream(name="document.pdf", stream=io.BytesIO(file_bytes))
    result = _normal_converter.convert(source)
    doc = result.document
    num_pages = len(doc.pages)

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


def _describe_image(pil_image, prompt: str) -> str:
    buf = io.BytesIO()
    pil_image.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()

    response = _vlm_client.chat.completions.create(
        model=_GROQ_VLM_MODEL,
        max_tokens=1000,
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

    if not pending:
        return []

    to_describe = [item for item in pending if item["needs_vlm"]]
    descriptions: dict[int, str] = {}

    if to_describe:
        with ThreadPoolExecutor(max_workers=MAX_VLM_WORKERS) as executor:
            future_to_item = {
                executor.submit(_describe_image, item["pil_image"], _prompt_for_class(item["predicted_class"])): item
                for item in to_describe
            }
            for future in as_completed(future_to_item):
                item = future_to_item[future]
                try:
                    descriptions[id(item)] = future.result()
                except Exception:
                    logger.exception("VLM description failed for picture %s", item["picture"].self_ref)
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