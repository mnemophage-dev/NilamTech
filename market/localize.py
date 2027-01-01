"""Server-side English/Tamil localisation without requiring JavaScript.

Templates and Python strings stay in English. For Tamil requests, a response middleware translates
the rendered HTML text nodes and safe attributes using the catalog in ``translations_ta.py``.
This keeps the existing templates simple while making the whole public site work in Tamil even
when JavaScript is disabled.
"""
import html as html_lib
import re
from functools import lru_cache
from html.parser import HTMLParser

from .translations_ta import PATTERNS, TA

LANGUAGES = ("en", "ta")
COOKIE_NAME = "nt-lang"

_SKIP_TAGS = {"script", "style", "textarea", "code"}
_TRANSLATE_ATTRS = {"title", "placeholder", "aria-label", "alt", "content"}
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
}

_TA_MONTHS = {
    "January": "ஜனவரி", "February": "பிப்ரவரி", "March": "மார்ச்", "April": "ஏப்ரல்",
    "May": "மே", "June": "ஜூன்", "July": "ஜூலை", "August": "ஆகஸ்ட்",
    "September": "செப்டம்பர்", "October": "அக்டோபர்", "November": "நவம்பர்", "December": "டிசம்பர்",
    "Jan": "ஜன.", "Feb": "பிப்.", "Mar": "மார்.", "Apr": "ஏப்.", "Jun": "ஜூன்",
    "Jul": "ஜூலை", "Aug": "ஆக.", "Sep": "செப்.", "Oct": "அக்.", "Nov": "நவ.", "Dec": "டிச.",
}
_MONTH_RE = re.compile(r"\b(" + "|".join(sorted(_TA_MONTHS, key=len, reverse=True)) + r")\b")
_COMPILED_PATTERNS = [(re.compile(p), r) for p, r in PATTERNS]


def normalize_lang(value):
    value = (value or "").strip().lower()
    return value if value in LANGUAGES else "en"


@lru_cache(maxsize=4096)
def _group(value):
    """Translate a captured dynamic value (district, crop, soil, month/date) when known."""
    if not value:
        return ""
    if value in TA:
        return TA[value]
    return _months(value)


def _dynamic(text):
    for pattern, template in _COMPILED_PATTERNS:
        match = pattern.fullmatch(text)
        if match:
            return template.format(*[_group(g) for g in match.groups()])
    return None


def _months(text):
    return _MONTH_RE.sub(lambda m: _TA_MONTHS[m.group(1)], text)


@lru_cache(maxsize=4096)
def translate_core(core: str) -> str:
    """Translate one trimmed English string to Tamil; return it unchanged if unknown."""
    if core in TA:
        return TA[core]
    dynamic = _dynamic(core)
    if dynamic is not None:
        return _months(dynamic)
    for prefix in ("/ ", "· "):
        if core.startswith(prefix):
            rest = core[len(prefix):]
            translated = translate_core(rest)
            if translated != rest:
                return prefix + translated
    return _months(core)


def translate_text(text: str) -> str:
    if not text or not text.strip():
        return text
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]
    core = text.strip()
    result = translate_core(core)
    if result == core:
        return text
    return lead + result + trail


def translate_attr(value: str) -> str:
    if not value or not value.strip():
        return value
    core = value.strip()
    return translate_core(core)


def tr(text: str, lang: str) -> str:
    """Translate a plain Python string when language is Tamil (used for views/JSON)."""
    return translate_text(text) if normalize_lang(lang) == "ta" else text


def tr_html(html: str, lang: str) -> str:
    if normalize_lang(lang) != "ta" or not html:
        return html
    parser = _HtmlTranslator()
    parser.feed(html)
    parser.close()
    return parser.out()


class _HtmlTranslator(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._out = []
        self._skip_depth = 0

    def out(self):
        return "".join(self._out)

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        self._out.append(self._start(tag, attrs, self_closing=False))

    def handle_startendtag(self, tag, attrs):
        self._out.append(self._start(tag, attrs, self_closing=True))

    def _start(self, tag, attrs, self_closing):
        parts = ["<", tag]
        for name, value in attrs:
            if value is None:
                parts.append(f" {name}")
                continue
            if tag == "html" and name == "lang":
                value = "ta"
            elif name in _TRANSLATE_ATTRS:
                value = translate_attr(value)
            escaped = (value.replace("&", "&amp;").replace('"', "&quot;")
                       .replace("<", "&lt;").replace(">", "&gt;"))
            parts.append(f' {name}="{escaped}"')
        parts.append(" />" if self_closing and tag not in _VOID_TAGS else ">")
        return "".join(parts)

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        if tag in _VOID_TAGS:
            return
        self._out.append(f"</{tag}>")

    def handle_data(self, data):
        if self._skip_depth:
            self._out.append(data)
        else:
            self._out.append(html_lib.escape(translate_text(data), quote=False))

    def handle_comment(self, data):
        self._out.append(f"<!--{data}-->")

    def handle_decl(self, decl):
        self._out.append(f"<!{decl}>")

    def handle_pi(self, data):
        self._out.append(f"<?{data}>")

    def unknown_decl(self, data):
        self._out.append(f"<![{data}]>")
