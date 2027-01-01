"""Language selection and server-side Tamil response translation."""
from . import localize


class LanguageMiddleware:
    """Read the nt-lang cookie (or ?lang=), set request.nt_lang and translate HTML responses."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        lang = request.COOKIES.get(localize.COOKIE_NAME)
        query_lang = request.GET.get("lang")
        if query_lang in localize.LANGUAGES:
            lang = query_lang
            request._nt_set_lang_cookie = query_lang
        # Staff/admin screens are English-only. The public farmer pages honour the switch.
        is_staff = request.path.startswith("/staff/")
        request.nt_lang = "en" if is_staff else localize.normalize_lang(lang)
        response = self.get_response(request)
        if getattr(request, "_nt_set_lang_cookie", None):
            response.set_cookie(
                localize.COOKIE_NAME, request._nt_set_lang_cookie,
                max_age=365 * 24 * 60 * 60, samesite="Lax", secure=request.is_secure(),
            )
        content_type = response.get("Content-Type", "")
        if (
            not is_staff
            and request.nt_lang == "ta"
            and "text/html" in content_type
            and not getattr(response, "streaming", False)
            and not response.get("Content-Encoding")
        ):
            try:
                html = response.content.decode(response.charset or "utf-8")
            except (UnicodeDecodeError, LookupError):
                return response
            translated = localize.tr_html(html, "ta")
            response.content = translated.encode(response.charset or "utf-8")
            response["Content-Length"] = str(len(response.content))
        return response
