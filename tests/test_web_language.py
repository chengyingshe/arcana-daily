from app.web_language import web_language


def test_browser_languages():
    for header, expected in [('en-US', 'en'), ('ja', 'ja'), ('zh-TW', 'zh'), ('pt', 'en'), ('', 'en')]:
        assert web_language(None, header) == expected


def test_query_overrides_header():
    assert web_language('ko', 'en-US') == 'ko'
    assert web_language('pt', 'zh') == 'en'


def test_quality_and_exclusions():
    assert web_language(None, 'de;q=0.2,fr;q=0.9') == 'fr'
    assert web_language(None, 'zh;q=0,en;q=0.5') == 'en'
    assert web_language(None, 'ja;q=invalid,ko') == 'ko'
