"""Structure-aware Markdown parsing for the RAGFlow 0.22 worker."""

import re
from types import SimpleNamespace

from markdown_it import MarkdownIt


MARKDOWN = MarkdownIt("commonmark").enable("table")
LABEL = re.compile(
    r"^\s*(?:\*\*|__)?(?P<label>Q(?:uestion)?|A(?:nswer)?|问题|回答|答案|问|答)"
    r"(?:[ \t]*\d+)?(?:\*\*|__)?\s*[:：](?:\*\*|__)?[ \t]*(?P<text>.*)$",
    re.IGNORECASE,
)
QUESTION_LABELS = {"q", "question", "问", "问题"}


def blocks(source):
    lines = source.lstrip("\ufeff").splitlines()
    tokens = MARKDOWN.parse("\n".join(lines))
    for index, token in enumerate(tokens):
        if token.level != 0 or token.map is None or token.type == "hr":
            continue
        start, stop = token.map
        raw = "\n".join(lines[start:stop]).rstrip()
        if token.type == "heading_open":
            inline = tokens[index + 1]
            title = "".join(part.content for part in inline.children or []
                            if part.type in {"text", "code_inline", "image"})
            yield "heading", int(token.tag[1:]), raw, title
        else:
            yield token.type, 0, raw, ""


def paragraphs(source):
    headings = []
    for kind, level, raw, title in blocks(source):
        if kind == "heading":
            headings = [(depth, text) for depth, text in headings if depth < level]
            headings.append((level, title))
        elif raw.strip():
            prefix = "\n".join(f"{'#' * depth} {text}" for depth, text in headings)
            yield f"{prefix}\n\n{raw}" if prefix else raw


def question_heading(title):
    label = LABEL.match(title)
    if label and label["label"].lower() in QUESTION_LABELS:
        return label["text"].strip()
    if title.rstrip().endswith(("?", "？")):
        return title.strip()
    return ""


def qa_events(document):
    for kind, level, raw, title in document:
        if kind == "heading":
            match = LABEL.match(title)
            if match and match["label"].lower() not in QUESTION_LABELS:
                yield "answer", level, match["text"]
            else:
                question = question_heading(title)
                yield ("question", level, question) if question else ("heading", level, raw)
        elif kind == "paragraph_open":
            # Labels may be on adjacent lines in the same Markdown paragraph.
            for line in raw.splitlines():
                match = LABEL.match(line)
                if match:
                    label = match["label"].lower()
                    yield ("question" if label in QUESTION_LABELS else "answer"), 0, match["text"].strip()
                else:
                    yield "text", 0, line
        else:
            yield "text", 0, raw
        yield "text", 0, ""


def qa_pairs(source):
    document = list(blocks(source))
    events = list(qa_events(document))
    if not any(kind == "question" for kind, _, _ in events):
        # RAGFlow also accepts FAQs whose questions are headings without punctuation.
        events = list(legacy_qa_events(document))
    question = ""
    answer = []
    boundary = 6
    section_level = 6
    for kind, level, text in events:
        if kind == "question" or (kind == "heading" and level <= boundary):
            if question:
                yield completed_pair(question, answer)
            question = text if kind == "question" else ""
            answer = []
            boundary = level or section_level
        elif question:
            answer.append(text)
        if kind == "heading":
            section_level = level
    if question:
        yield completed_pair(question, answer)


def legacy_qa_events(document):
    heading_levels = iter([level for kind, level, _, _ in document if kind == "heading"])
    next(heading_levels, None)
    for kind, level, raw, title in document:
        if kind != "heading":
            yield "text", 0, raw + "\n"
            continue
        next_level = next(heading_levels, 0)
        if next_level > level:
            yield "heading", level, raw
        else:
            yield "question", level, title


def completed_pair(question, answer):
    body = "\n".join(answer).strip()
    if not body:
        raise ValueError(f"Markdown FAQ: missing answer for {question}")
    return question, body


def install(factory):
    from deepdoc.parser.utils import get_text
    from rag.nlp import rag_tokenizer, tokenize

    qa = factory["qa"]

    def wrap(original, mode):
        def chunk(filename, binary=None, *args, **kwargs):
            if not filename.lower().endswith((".md", ".markdown")):
                return original(filename, binary, *args, **kwargs)
            config = kwargs.get("parser_config") or {}
            if mode == "paragraph" and config.get("delimiter") != "\n":
                return original(filename, binary, *args, **kwargs)

            source = get_text(filename, binary)
            doc = {
                "docnm_kwd": filename,
                "title_tks": rag_tokenizer.tokenize(filename.rsplit(".", 1)[0]),
            }
            english = kwargs.get("lang", "Chinese").lower() == "english"
            if mode == "qa":
                chunks = [qa.beAdoc(dict(doc), q, a, english, index)
                          for index, (q, a) in enumerate(qa_pairs(source))]
            else:
                chunks = []
                for index, content in enumerate(paragraphs(source)):
                    item = dict(doc, top_int=[index])
                    tokenize(item, content, english)
                    chunks.append(item)
            if not chunks:
                raise ValueError(f"Markdown {mode}: no matching content found in {filename}")
            callback = kwargs.get("callback")
            if callback:
                callback(0.8, f"Parsed {len(chunks)} Markdown {mode} chunks")
            return chunks

        return chunk

    factory["naive"] = SimpleNamespace(chunk=wrap(factory["naive"].chunk, "paragraph"))
    factory["qa"] = SimpleNamespace(chunk=wrap(qa.chunk, "qa"))
