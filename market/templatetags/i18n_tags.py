from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def lang_url(context, lang):
    """Current URL with ?lang= set, keeping other query parameters (e.g. filters)."""
    request = context["request"]
    params = request.GET.copy()
    params["lang"] = lang
    query = params.urlencode()
    return f"{request.path}?{query}" if query else request.path
