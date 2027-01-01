def localization(request):
    lang = getattr(request, "nt_lang", "en")
    return {
        "nt_lang": lang,
        "is_tamil": lang == "ta",
    }
