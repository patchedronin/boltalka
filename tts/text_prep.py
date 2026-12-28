"""Prepare Markdown assistant responses for Russian Silero TTS."""

from __future__ import annotations

import re

from num2words import num2words

# Common IT/chat abbreviations and words (matched case-insensitively as whole words).
LATIN_DICT: dict[str, str] = {
    "tts": "ти ти эс",
    "gpu": "джи пи ю",
    "cpu": "си пи ю",
    "tpu": "ти пи ю",
    "ram": "оперативка",
    "vram": "видеопамять",
    "api": "эй пи ай",
    "colab": "колаб",
    "google": "гугл",
    "python": "пайтон",
    "silero": "силеро",
    "windows": "виндоус",
    "antigravity": "антигравити",
    "github": "гитхаб",
    "onnx": "о эн эн икс",
    "json": "джейсон",
    "wav": "вав",
    "mp3": "эм пэ три",
    "cuda": "куда",
    "pytorch": "пайторч",
    "t4": "тэ четыре",
    "v5": "вэ пять",
    "ai": "ии",
    "llm": "эл эл эм",
    "cli": "си эл ай",
    "usb": "ю эс би",
    "ok": "окей",
    "android": "андроид",
    "chrome": "хром",
    "apk": "а пэ ка",
    "adb": "а дэ бэ",
    "gigaam": "гига ам",
    "tinyasr": "тайни а эс эр",
    "https": "эйч ти ти пи эс",
    "http": "эйч ти ти пи",
    "enter": "энтер",
    "ru": "ру",
    "en": "эн",
    "uk": "ук",
    "ime": "клавиатура",
    "vad": "вад",
    "vpn": "ви пи эн",
    "telegram": "телеграм",
    "whatsapp": "ватсап",
    "hold": "удержание",
    "ip": "айпи",
}

UNIT_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<![А-Яа-яЁёA-Za-z])МБ(?![А-Яа-яЁёA-Za-z])"), "мегабайт"),
    (re.compile(r"(?<![А-Яа-яЁёA-Za-z])ГБ(?![А-Яа-яЁёA-Za-z])"), "гигабайт"),
    (re.compile(r"(?<![А-Яа-яЁёA-Za-z])КБ(?![А-Яа-яЁёA-Za-z])"), "килобайт"),
    (re.compile(r"(?<![А-Яа-яЁёA-Za-z])кГц(?![А-Яа-яЁёA-Za-z])"), "килогерц"),
    (re.compile(r"(?<![А-Яа-яЁёA-Za-z])Гц(?![А-Яа-яЁёA-Za-z])"), "герц"),
    (re.compile(r"(?<![А-Яа-яЁёA-Za-z])мс(?![А-Яа-яЁёA-Za-z])"), "миллисекунд"),
    (re.compile(r"(?<![А-Яа-яЁёA-Za-z])сек(?![А-Яа-яЁёA-Za-z])\.?"), "секунд"),
]

DIGRAPHS: list[tuple[str, str]] = [
    ("sh", "ш"),
    ("ch", "ч"),
    ("zh", "ж"),
    ("th", "з"),
    ("ph", "ф"),
    ("kh", "х"),
    ("yu", "ю"),
    ("ya", "я"),
    ("yo", "ё"),
    ("ee", "и"),
    ("oo", "у"),
    ("ck", "к"),
]

CHAR_MAP: dict[str, str] = {
    "a": "а",
    "b": "б",
    "c": "к",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "х",
    "i": "и",
    "j": "дж",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "к",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "и",
    "z": "з",
}

_DICT_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])("
    + "|".join(re.escape(k) for k in sorted(LATIN_DICT, key=len, reverse=True))
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)

_NUMBER_PATTERN = re.compile(r"(?<![A-Za-zА-Яа-яЁё0-9])(\d+(?:[.,]\d+)?)(\s*%)?")
_CYRILLIC_PATTERN = re.compile(r"[А-Яа-яЁё]")
_SENTENCE_SPLIT_PATTERN = re.compile(r"(?<=[.!?…])\s+")

_URL_PATTERN = re.compile(
    r"(?:https?|file)://[^\s<>\"'()]*[^\s<>\"'().,;:!?]|\bwww\.[^\s<>\"'()]*[^\s<>\"'().,;:!?]",
    re.IGNORECASE,
)
_IPV4_PATTERN = re.compile(
    r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?:/\d{1,2})?\b"
)
_LOCALHOST_PATTERN = re.compile(r"\blocalhost(?::\d{1,5})?\b", re.IGNORECASE)
_DANGLING_PORT_PATTERN = re.compile(r"(?<=\s):\d{2,5}\b")
_FILE_EXT_PATTERN = re.compile(
    r"\b[A-Za-z0-9_-]+\.(?:py|json|apk|tzf|onnx|bat|md|java|xml|wav|pt|txt|jks|so|sh|cmd|log|html|js|css|exe|gz|zip)\b",
    re.IGNORECASE,
)
_PACKAGE_PATTERN = re.compile(r"\b[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2,}\b")
_KEY_VAL_PATTERN = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*=\S+")
_ERR_CONST_PATTERN = re.compile(r"\b(?:ERR|NET::ERR)_[A-Z0-9_]+\b|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")
_SNAKE_ASCII_PATTERN = re.compile(r"\b[A-Za-z]+_[A-Za-z0-9_]+\b")
_CLI_FLAG_PATTERN = re.compile(r"(?<!\w)--[A-Za-z0-9_-]+")
_ALLOWED_ASCII_SPAN = re.compile(
    r"^(?:ctrl\+[vc]|wi-?fi|v\d+(?:\.\d+){0,2})$",
    re.IGNORECASE,
)
_VERSION_MULTI_PATTERN = re.compile(r"\bv(\d+)\.(\d+)(?:\.(\d+))?\b", re.IGNORECASE)
_VERSION_SINGLE_PATTERN = re.compile(r"\bv(\d+)\b", re.IGNORECASE)


def _num_to_ru(raw: str) -> str:
    try:
        if len(raw) > 15:
            return " ".join(num2words(int(d), lang="ru") for d in raw)
        return num2words(int(raw), lang="ru")
    except Exception:
        return raw


def _replace_latin_dict(text: str) -> str:
    return _DICT_PATTERN.sub(lambda m: LATIN_DICT[m.group(1).lower()], text)


def _transliterate_word(word: str) -> str:
    s = word.lower()
    for src, dst in DIGRAPHS:
        s = s.replace(src, dst)
    return "".join(CHAR_MAP.get(ch, ch) for ch in s)


def _replace_versions(text: str) -> str:
    def _multi(m: re.Match[str]) -> str:
        parts = [_num_to_ru(m.group(1)), _num_to_ru(m.group(2))]
        if m.group(3) is not None:
            parts.append(_num_to_ru(m.group(3)))
        return "версия " + " ".join(parts)

    def _single(m: re.Match[str]) -> str:
        return "версия " + _num_to_ru(m.group(1))

    text = _VERSION_MULTI_PATTERN.sub(_multi, text)
    text = _VERSION_SINGLE_PATTERN.sub(_single, text)
    return text


def _replace_shortcuts(text: str) -> str:
    text = re.sub(r"\bCtrl\s*\+\s*V\b", "контрол вэ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bCtrl\s*\+\s*C\b", "контрол цэ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bWi[\s-]?Fi\b", "вай фай", text, flags=re.IGNORECASE)
    return text


def _replace_units(text: str) -> str:
    for pattern, word in UNIT_MAP:
        text = pattern.sub(word, text)
    return text


def _replace_numbers(text: str) -> str:
    def _conv(match: re.Match[str]) -> str:
        raw_num = match.group(1)
        is_pct = bool(match.group(2))
        try:
            if "." in raw_num or "," in raw_num:
                sep = "." if "." in raw_num else ","
                int_part_s, frac_part_s = raw_num.split(sep, 1)
                val = float(f"{int_part_s}.{frac_part_s}")
                try:
                    words = num2words(val, lang="ru")
                except Exception:
                    int_w = _num_to_ru(int_part_s)
                    frac_w = " ".join(_num_to_ru(d) for d in frac_part_s)
                    words = f"{int_w} точка {frac_w}"
            else:
                words = _num_to_ru(raw_num)
        except Exception:
            words = raw_num
        if is_pct:
            return f"{words} процентов"
        return words

    return _NUMBER_PATTERN.sub(_conv, text)


def _strip_tech_tokens(text: str) -> str:
    text = _URL_PATTERN.sub(" ", text)
    text = _IPV4_PATTERN.sub(" ", text)
    text = _LOCALHOST_PATTERN.sub(" ", text)
    text = _DANGLING_PORT_PATTERN.sub(" ", text)
    text = re.sub(r"\b[A-Za-z]:\\[^\s\"'`<>()\[\],;]+", " ", text)
    text = re.sub(r"\b[A-Za-z]:/[^\s\"'`<>()\[\],;]+", " ", text)
    text = re.sub(r"(?<!\w)(?:/[^\s\"'`<>()\[\],;/]+){2,}/?", " ", text)
    text = _PACKAGE_PATTERN.sub(" ", text)
    text = _FILE_EXT_PATTERN.sub(" ", text)
    text = _KEY_VAL_PATTERN.sub(" ", text)
    text = _ERR_CONST_PATTERN.sub(" ", text)
    text = _SNAKE_ASCII_PATTERN.sub(" ", text)
    text = _CLI_FLAG_PATTERN.sub(" ", text)
    return text


def _filter_inline_code(match: re.Match[str]) -> str:
    inner = match.group(1).strip()
    if not inner:
        return " "
    if _CYRILLIC_PATTERN.search(inner):
        return _strip_tech_tokens(inner)
    if len(inner) > 24:
        return " "
    if any(ch in inner for ch in ("/", "\\", "=", "_", ":")) or "--" in inner:
        return " "
    if _IPV4_PATTERN.search(inner) or _FILE_EXT_PATTERN.search(inner) or _PACKAGE_PATTERN.search(inner):
        return " "
    if _ALLOWED_ASCII_SPAN.match(inner):
        return inner
    tokens = inner.split()
    if tokens and all(tok.lower() in LATIN_DICT for tok in tokens):
        return inner
    return " "


def _strip_non_cyrillic_parens(text: str) -> str:
    # Remove innermost (...) groups containing zero Cyrillic letters, iteratively.
    inner_paren = re.compile(r"\(([^()]*)\)")
    for _ in range(6):
        changed = False

        def _repl(m: re.Match[str]) -> str:
            nonlocal changed
            if not _CYRILLIC_PATTERN.search(m.group(1)):
                changed = True
                return " "
            return m.group(0)

        text = inner_paren.sub(_repl, text)
        if not changed:
            break
    return text


def _strip_markdown(text: str, skip_code_blocks: bool) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # 1. Fenced code blocks.
    if skip_code_blocks:
        text = re.sub(r"```[\s\S]*?```", " ", text)
        text = re.sub(r"~~~[\s\S]*?~~~", " ", text)
    else:
        text = re.sub(r"```[A-Za-z0-9_+-]*\n?", " ", text)
        text = re.sub(r"```|~~~", " ", text)

    # 2. Markdown images and links: keep readable label text.
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)

    # 3. Markdown tables, horizontal rules, headings, blockquotes, bullets.
    cleaned_lines: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if re.match(r"^\|?[\s:\-|]+\|?$", stripped) and "-" in stripped and "|" in stripped:
            continue
        if "|" in stripped:
            cells = [c.strip() for c in stripped.strip("|").split("|") if c.strip()]
            cleaned_lines.append(", ".join(cells))
            continue
        if re.match(r"^(?:[-*_]\s*){3,}$", stripped):
            continue
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^\s*[-*+•]\s+", "", line)
        cleaned_lines.append(line)
    text = "\n".join(cleaned_lines)

    # 4. Smart inline code filtering BEFORE stripping general tech tokens.
    text = re.sub(r"`([^`]+)`", _filter_inline_code, text)
    text = text.replace("`", " ")

    # 5. Strip bare URLs, IPs, paths, key=val, filenames, package IDs, flags.
    text = _strip_tech_tokens(text)

    # 6. Markdown emphasis / strikethrough tokens.
    text = re.sub(r"\*\*|__|~~", "", text)
    text = re.sub(r"(?<!\w)\*|\*(?!\w)", "", text)
    text = text.replace("_", " ")

    # 7. Strip pure-technical parentheticals (zero Cyrillic inside).
    text = _strip_non_cyrillic_parens(text)

    # Replace newlines with sentence-friendly pauses.
    parts: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        if parts and not re.search(r"[.!?;:,…]$", parts[-1]):
            parts[-1] = parts[-1] + "."
        parts.append(s)
    return " ".join(parts)


def _split_long_sentence(sentence: str, max_chunk_chars: int) -> list[str]:
    if len(sentence) <= max_chunk_chars:
        return [sentence]

    segments = re.split(r"(?<=[,;:])\s+|\s+[—-]\s+", sentence)
    chunks: list[str] = []
    current = ""
    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        if not current:
            if len(seg) <= max_chunk_chars:
                current = seg
            else:
                for word in seg.split():
                    if not current:
                        current = word
                    elif len(current) + 1 + len(word) <= max_chunk_chars:
                        current = f"{current} {word}"
                    else:
                        chunks.append(current)
                        current = word
        elif len(current) + 1 + len(seg) <= max_chunk_chars:
            current = f"{current} {seg}"
        else:
            chunks.append(current)
            if len(seg) <= max_chunk_chars:
                current = seg
            else:
                current = ""
                for word in seg.split():
                    if not current:
                        current = word
                    elif len(current) + 1 + len(word) <= max_chunk_chars:
                        current = f"{current} {word}"
                    else:
                        chunks.append(current)
                        current = word
    if current:
        chunks.append(current)
    return chunks


def _clean_punctuation(text: str) -> str:
    text = re.sub(r"[^А-Яа-яЁё\s.,!?;:\-—()…]", " ", text)
    text = re.sub(r"\(\s*[,;:\-—.]*\s*\)", " ", text)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    text = re.sub(r"([,;:\-—])\s*(?=[.,!?;:])", "", text)
    text = re.sub(r"([.,!?;:])\1+", r"\1", text)
    text = re.sub(r"\.{2,}", "…", text)
    text = re.sub(r"[-—]{2,}", "—", text)
    text = re.sub(r"\s+[-—]\s*(?=[.,!?;:]|$)", " ", text)
    text = re.sub(r"\s*\(\s+", " (", text)
    text = re.sub(r"\s+\)", ")", text)
    text = re.sub(r"^\s*[,;:.!?\-—…]+\s*", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def prepare_chunks(
    markdown_text: str,
    max_chars_total: int = 4000,
    max_chunk_chars: int = 450,
    skip_code_blocks: bool = True,
    first_chunk_chars: int | None = None,
) -> list[str]:
    """Clean Markdown text and split it into Silero-safe Russian chunks."""
    if not markdown_text or not markdown_text.strip():
        return []

    text = _strip_markdown(markdown_text, skip_code_blocks=skip_code_blocks)

    # Natural expansions before general number/Latin conversion.
    text = _replace_shortcuts(text)
    text = _replace_versions(text)
    text = _replace_latin_dict(text)

    # Separate transitions like "foo.bar" if any remain.
    text = re.sub(r"\.(?=[A-Za-z])", ". ", text)

    # Expand numbers and Russian unit abbreviations.
    text = _replace_numbers(text)
    text = _replace_units(text)

    # Transliterate any remaining Latin words.
    text = re.sub(r"[A-Za-z]+", lambda m: _transliterate_word(m.group(0)), text)

    # Final punctuation and whitespace cleanup.
    text = _clean_punctuation(text)
    if not text:
        return []

    # Drop any sentence that has no Cyrillic letters.
    sentences = [
        s.strip()
        for s in _SENTENCE_SPLIT_PATTERN.split(text)
        if s.strip() and _CYRILLIC_PATTERN.search(s)
    ]
    if not sentences:
        return []

    # Truncate cleanly at a sentence boundary if total length exceeds max_chars_total.
    kept_sentences: list[str] = []
    total_len = 0
    for sent in sentences:
        added = len(sent) + (1 if kept_sentences else 0)
        if kept_sentences and total_len + added > max_chars_total:
            break
        if not kept_sentences and len(sent) > max_chars_total:
            kept_sentences.extend(_split_long_sentence(sent[:max_chars_total], max_chunk_chars))
            break
        kept_sentences.append(sent)
        total_len += added

    # Pack sentences into chunks (first chunk capped at first_chunk_chars, rest at max_chunk_chars).
    first_limit = max_chunk_chars if first_chunk_chars is None else max(1, min(first_chunk_chars, max_chunk_chars))
    chunks: list[str] = []
    current = ""
    pending = list(kept_sentences)
    while pending:
        sent = pending.pop(0)
        limit = first_limit if not chunks else max_chunk_chars
        if not chunks and not current and len(sent) > limit:
            pieces = _split_long_sentence(sent, limit)
            chunks.append(pieces[0])
            rest = " ".join(pieces[1:]).strip()
            if rest:
                pending.insert(0, rest)
            continue

        pieces = _split_long_sentence(sent, limit)
        for p_idx, piece in enumerate(pieces):
            limit = first_limit if not chunks else max_chunk_chars
            if not current:
                current = piece
            elif len(current) + 1 + len(piece) <= limit:
                current = f"{current} {piece}"
            else:
                chunks.append(current)
                current = ""
                rest = " ".join(pieces[p_idx:]).strip()
                if rest:
                    pending.insert(0, rest)
                break
    if current:
        chunks.append(current)

    return [c for c in chunks if _CYRILLIC_PATTERN.search(c)]
