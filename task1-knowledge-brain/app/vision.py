"""Multimodal HTML parsing, Gemini screenshot understanding, chunking, and embeddings."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import re
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag
from google import genai
from google.genai import types

from .config import Settings, get_settings
from .crawler import PoliteCrawler
from .db import ChunkRecord

DECORATIVE_URL_TOKENS = (
    "avatar",
    "icon",
    "logo",
    "emoji",
    "smiley",
    "spinner",
    "loader",
    "badge",
    "favicon",
    "sprite",
    "pixel",
    "tracking",
    "/assets/",
)
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_CHUNK_CHARS = 1600


@dataclass
class SectionImage:
    """Relevant screenshot image paired with its surrounding section context."""

    url: str
    alt_text: str
    heading: str
    surrounding_text: str


@dataclass
class ExtractedSection:
    """Structured article section extracted from HTML."""

    heading: str
    text: str
    images: list[SectionImage] = field(default_factory=list)


@dataclass
class ParsedArticle:
    """Parsed help-center article with 3-level hierarchy and sections."""

    url: str
    category: str
    folder: str
    title: str
    content_hash: str
    sections: list[ExtractedSection]


class GeminiBackend(Protocol):
    """Protocol for Gemini vision & embedding operations (enables clean unit mocking)."""

    def describe_screenshot(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        article_title: str,
        heading: str,
        surrounding_text: str,
        alt_text: str,
    ) -> str: ...

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    def generate_grounded_answer(
        self,
        *,
        question: str,
        context_hint: str | None,
        retrieved_contexts: list[dict[str, Any]],
    ) -> dict[str, Any]: ...


class GoogleGenAIBackend:
    """Concrete Gemini backend using the official `google-genai` SDK."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if not self.settings.gemini_api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Add it to the root .env file before running ingestion."
            )
        self._client = genai.Client(api_key=self.settings.gemini_api_key)

    def describe_screenshot(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        article_title: str,
        heading: str,
        surrounding_text: str,
        alt_text: str,
    ) -> str:
        """Analyze a documentation screenshot with gemini-2.5-flash."""
        prompt = (
            "You are documenting Brilliant Directories support screenshots for an engineering knowledge base.\n"
            f"Article Title: {article_title}\n"
            f"Section Heading: {heading}\n"
            f"Image Alt Text: {alt_text or 'None'}\n"
            f"Surrounding Text: {surrounding_text[:700]}\n\n"
            "Describe the exact UI elements visible in this screenshot in 2-4 concise sentences: "
            "Admin menu paths, tab names, setting labels, toggle states, dropdown options, or button names. "
            "Only state what is visibly shown in the screenshot."
        )
        response = self._client.models.generate_content(
            model=self.settings.vision_model,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ],
        )
        return (response.text or "").strip()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate 768-dimensional embeddings using gemini-embedding-001."""
        if not texts:
            return []

        vectors: list[list[float]] = []
        # Batch in small groups to stay well within API request limits.
        batch_size = 32
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            response = self._client.models.embed_content(
                model=self.settings.embedding_model,
                contents=batch,
                config=types.EmbedContentConfig(
                    output_dimensionality=self.settings.embedding_dim
                ),
            )
            for emb in response.embeddings:
                vectors.append([float(val) for val in emb.values])
        return vectors

    def generate_grounded_answer(
        self,
        *,
        question: str,
        context_hint: str | None,
        retrieved_contexts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Generate a strictly grounded JSON answer using gemini-2.5-flash."""
        formatted_blocks: list[str] = []
        for idx, ctx in enumerate(retrieved_contexts, start=1):
            img_notes = ctx.get("image_descriptions") or []
            img_section = (
                "\nScreenshot UI Notes:\n" + "\n".join(f"- {n}" for n in img_notes)
                if img_notes
                else ""
            )
            formatted_blocks.append(
                f"[Source {idx}]\n"
                f"Title: {ctx['title']}\n"
                f"URL: {ctx['url']}\n"
                f"Heading: {ctx.get('heading') or ''}\n"
                f"Content:\n{ctx['text_content']}"
                f"{img_section}"
            )

        context_blob = "\n\n---\n\n".join(formatted_blocks)
        hint_line = f"\nCaller Context Hint: {context_hint}\n" if context_hint else ""
        prompt = (
            "You are a Brilliant Directories technical specialist.\n"
            "Answer the user's question ONLY using facts present in the retrieved help-center sources below "
            "(including Screenshot UI Notes). Do NOT guess or invent features, menu paths, or settings.\n"
            "Always cite the exact article titles and URLs from the sources you used.\n"
            f"{hint_line}\n"
            f"Question: {question}\n\n"
            f"Retrieved Help-Center Sources:\n{context_blob}\n\n"
            'Return ONLY valid JSON with keys: '
            '{"grounded": boolean, "confidence": number (0.0 to 1.0), "answer": string}. '
            "Set grounded=false and confidence < 0.65 if the sources do not contain enough information to answer accurately."
        )
        response = self._client.models.generate_content(
            model=self.settings.vision_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        raw_text = (response.text or "").strip()
        try:
            parsed = json.loads(raw_text)
            return {
                "grounded": bool(parsed.get("grounded", False)),
                "confidence": max(0.0, min(1.0, float(parsed.get("confidence", 0.0)))),
                "answer": str(parsed.get("answer", "")).strip(),
            }
        except (ValueError, TypeError):
            return {"grounded": False, "confidence": 0.0, "answer": ""}


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_decorative_image(img_tag: Tag, resolved_url: str) -> bool:
    """Filter out decorative icons, avatars, tracking pixels, and SVGs."""
    lowered = resolved_url.lower()
    if not lowered.startswith(("http://", "https://")):
        return True
    if lowered.startswith("data:") or lowered.endswith(".svg"):
        return True

    parsed = urlparse(lowered)
    path = parsed.path
    if any(token in lowered for token in DECORATIVE_URL_TOKENS):
        return True

    # Skip tiny explicit dimensions typical of icons/avatars.
    for attr in ("width", "height"):
        raw = img_tag.get(attr)
        if raw is not None:
            digits = re.sub(r"[^\d]", "", str(raw))
            if digits and int(digits) < 48:
                return True

    # If extension is known and unsupported (e.g., .ico), skip.
    for ext in (".ico", ".cur"):
        if path.endswith(ext):
            return True

    css_classes = " ".join(img_tag.get("class") or []).lower()
    if any(tok in css_classes for tok in ("avatar", "icon", "emoji", "logo")):
        return True

    return False


def _extract_breadcrumbs(soup: BeautifulSoup, page_url: str) -> tuple[str, str]:
    """Extract (category, folder) from breadcrumbs with safe fallbacks."""
    selectors = [
        "ol.breadcrumb a",
        "nav[aria-label*='breadcrumb' i] a",
        ".breadcrumb a",
        ".c-breadcrumbs a",
        "#solution-breadcrumb a",
    ]
    crumbs: list[str] = []
    for selector in selectors:
        links = soup.select(selector)
        if links:
            crumbs = [_clean_whitespace(a.get_text(" ", strip=True)) for a in links]
            crumbs = [c for c in crumbs if c]
            break

    # Drop generic root items like "Home" or "Solutions" or "Knowledge Base".
    ignored = {"home", "solutions", "knowledge base", "support"}
    filtered = [c for c in crumbs if c.lower() not in ignored]

    if len(filtered) >= 2:
        return filtered[0], filtered[1]
    if len(filtered) == 1:
        return filtered[0], "General"

    # Fallback from URL path segments if breadcrumbs are absent.
    parts = [p for p in urlparse(page_url).path.split("/") if p]
    if len(parts) >= 2:
        return parts[0].replace("-", " ").title(), parts[1].replace("-", " ").title()
    return "General", "General"


def _find_article_root(soup: BeautifulSoup) -> Tag:
    """Locate the main article body container in Freshdesk / BD HTML."""
    for selector in (
        ".article-body",
        "#article-body",
        "[itemprop='articleBody']",
        "article .content",
        "article",
        "main",
    ):
        found = soup.select_one(selector)
        if found is not None:
            return found
    return soup.body or soup


def parse_article_html(html: str, page_url: str) -> ParsedArticle:
    """Parse HTML into 3-level hierarchy, clean section text, and content images."""
    soup = BeautifulSoup(html, "html.parser")
    category, folder = _extract_breadcrumbs(soup, page_url)

    title_tag = (
        soup.select_one("h1.heading")
        or soup.select_one("article h1")
        or soup.select_one(".article-title")
        or soup.find("h1")
    )
    title = _clean_whitespace(title_tag.get_text(" ", strip=True)) if title_tag else ""
    if not title and soup.title:
        title = _clean_whitespace(soup.title.get_text(" ", strip=True))
    if not title:
        title = page_url

    root = _find_article_root(soup)
    # Remove noisy non-content elements inside the article container.
    for noisy in root.select("script, style, noscript, nav, footer, .feedback, .related-articles"):
        noisy.decompose()

    sections: list[ExtractedSection] = []
    current_heading = title
    text_parts: list[str] = []
    section_images: list[SectionImage] = []
    seen_img_urls: set[str] = set()

    def flush_section() -> None:
        nonlocal text_parts, section_images
        joined = "\n\n".join(p for p in text_parts if p)
        if joined or section_images:
            sections.append(
                ExtractedSection(
                    heading=current_heading,
                    text=joined,
                    images=list(section_images),
                )
            )
        text_parts = []
        section_images = []

    block_tags = {"h1", "h2", "h3", "h4", "p", "ul", "ol", "pre", "blockquote", "table", "img"}
    for element in root.descendants:
        if not isinstance(element, Tag) or element.name not in block_tags:
            continue

        # Avoid double-counting nested tags inside <li>/<table>/<p> except <img>.
        if element.name != "img" and any(
            parent.name in {"p", "ul", "ol", "pre", "blockquote", "table", "h1", "h2", "h3", "h4"}
            for parent in element.parents
            if parent is not root
        ):
            continue

        if element.name in {"h1", "h2", "h3", "h4"}:
            heading_text = _clean_whitespace(element.get_text(" ", strip=True))
            if heading_text:
                flush_section()
                current_heading = heading_text
        elif element.name == "img":
            raw_src = element.get("src") or element.get("data-src") or element.get("data-original")
            if not raw_src:
                continue
            resolved_url = urljoin(page_url, str(raw_src).strip())
            if resolved_url in seen_img_urls or _is_decorative_image(element, resolved_url):
                continue
            seen_img_urls.add(resolved_url)
            surrounding = text_parts[-1] if text_parts else current_heading
            section_images.append(
                SectionImage(
                    url=resolved_url,
                    alt_text=_clean_whitespace(str(element.get("alt") or "")),
                    heading=current_heading,
                    surrounding_text=surrounding,
                )
            )
        elif element.name in {"ul", "ol"}:
            items = [
                f"- {_clean_whitespace(li.get_text(' ', strip=True))}"
                for li in element.find_all("li", recursive=False)
            ]
            bullet_block = "\n".join(item for item in items if item != "-")
            if bullet_block:
                text_parts.append(bullet_block)
        else:
            block_text = _clean_whitespace(element.get_text(" ", strip=True))
            if block_text:
                text_parts.append(block_text)

    flush_section()

    # Fallback if article body had plain text without standard block tags.
    if not sections:
        fallback_text = _clean_whitespace(root.get_text(" ", strip=True))
        if fallback_text:
            sections.append(ExtractedSection(heading=title, text=fallback_text, images=[]))

    full_text = "\n\n".join(
        f"## {sec.heading}\n{sec.text}".strip() for sec in sections if sec.text or sec.images
    )
    content_hash = hashlib.sha256(full_text.encode("utf-8")).hexdigest()

    return ParsedArticle(
        url=page_url,
        category=category,
        folder=folder,
        title=title,
        content_hash=content_hash,
        sections=sections,
    )


def _split_long_text(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Split oversized section text cleanly along paragraph or sentence boundaries."""
    if not text:
        return [""]
    if len(text) <= max_chars:
        return [text]

    paragraphs = text.split("\n\n")
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(para) <= max_chars:
            current = para
        else:
            # Hard split very long single paragraphs on spaces.
            words = para.split(" ")
            buf = ""
            for word in words:
                next_buf = f"{buf} {word}".strip() if buf else word
                if len(next_buf) <= max_chars:
                    buf = next_buf
                else:
                    if buf:
                        chunks.append(buf)
                    buf = word
            if buf:
                current = buf
    if current:
        chunks.append(current)
    return chunks


def _infer_mime_type(url: str, content_type: str) -> str:
    if content_type.startswith("image/"):
        return content_type
    guessed, _ = mimetypes.guess_type(urlparse(url).path)
    if guessed and guessed.startswith("image/"):
        return guessed
    return "image/png"


class VisionIndexer:
    """Orchestrates screenshot description, semantic chunking, and embedding generation."""

    def __init__(
        self,
        backend: GeminiBackend | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._backend = backend

    def _get_backend(self) -> GeminiBackend:
        if self._backend is None:
            self._backend = GoogleGenAIBackend(self.settings)
        return self._backend

    async def build_chunks(
        self,
        *,
        article: ParsedArticle,
        crawler: PoliteCrawler,
        include_images: bool = True,
    ) -> tuple[list[ChunkRecord], int]:
        """Generate multimodal descriptions and 768-dim embeddings for an article."""
        backend = self._get_backend()
        raw_chunks: list[tuple[str, str, list[str], list[str]]] = []
        images_processed = 0

        for section in article.sections:
            image_urls: list[str] = []
            image_descriptions: list[str] = []

            if include_images:
                for img in section.images:
                    try:
                        img_bytes, content_type = await crawler.fetch_bytes(img.url)
                        mime_type = _infer_mime_type(img.url, content_type)
                        desc = await asyncio.to_thread(
                            backend.describe_screenshot,
                            image_bytes=img_bytes,
                            mime_type=mime_type,
                            article_title=article.title,
                            heading=section.heading,
                            surrounding_text=img.surrounding_text or section.text,
                            alt_text=img.alt_text,
                        )
                        if desc:
                            image_urls.append(img.url)
                            image_descriptions.append(desc)
                            images_processed += 1
                    except Exception:
                        # Skip individual broken screenshot downloads without failing the whole page.
                        continue

            subtexts = _split_long_text(section.text)
            for idx, subtext in enumerate(subtexts):
                chunk_img_urls = image_urls if idx == 0 else []
                chunk_img_descs = image_descriptions if idx == 0 else []

                combined_parts = [
                    f"Hierarchy: {article.category} > {article.folder} > {article.title}",
                    f"Section: {section.heading}",
                ]
                if subtext:
                    combined_parts.append(subtext)
                if chunk_img_descs:
                    notes = "\n".join(f"- Screenshot UI Note: {d}" for d in chunk_img_descs)
                    combined_parts.append(notes)

                combined_text = "\n\n".join(combined_parts)
                raw_chunks.append(
                    (section.heading, combined_text, chunk_img_urls, chunk_img_descs)
                )

        if not raw_chunks:
            fallback = f"Hierarchy: {article.category} > {article.folder} > {article.title}"
            raw_chunks.append((article.title, fallback, [], []))

        embeddings = await asyncio.to_thread(
            backend.embed_texts, [item[1] for item in raw_chunks]
        )
        records: list[ChunkRecord] = []
        for idx, ((heading, text_content, img_urls, img_descs), embedding) in enumerate(
            zip(raw_chunks, embeddings, strict=True)
        ):
            records.append(
                ChunkRecord(
                    chunk_index=idx,
                    heading=heading,
                    text_content=text_content,
                    image_urls=img_urls,
                    image_descriptions=img_descs,
                    embedding=embedding,
                )
            )
        return records, images_processed
