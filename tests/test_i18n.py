"""Phase 9: i18n — language switcher, zh_Hant locale, template trans tags."""

from __future__ import annotations

import pytest
from django.test import override_settings
from django.urls import reverse


@pytest.mark.django_db
class TestI18nInfrastructure:
    def test_locale_middleware_in_settings(self):
        from django.conf import settings

        assert "django.middleware.locale.LocaleMiddleware" in settings.MIDDLEWARE

    def test_languages_configured(self):
        from django.conf import settings

        codes = [code for code, _ in settings.LANGUAGES]
        assert "en" in codes and "zh-hant" in codes

    def test_locale_paths_exist(self):
        from pathlib import Path

        from django.conf import settings

        for p in settings.LOCALE_PATHS:
            assert Path(p).exists()

    def test_mo_file_compiled(self):
        from pathlib import Path

        from django.conf import settings

        mo = Path(settings.LOCALE_PATHS[0]) / "zh_Hant" / "LC_MESSAGES" / "django.mo"
        assert mo.exists() and mo.stat().st_size > 0


@pytest.mark.django_db
class TestI18nBehavior:
    def test_zh_hant_translation_works(self):
        with override_settings(LANGUAGE_CODE="zh-hant"):
            from django.utils import translation

            with translation.override("zh-hant"):
                assert translation.gettext("Dashboard") == "儀表板"
                assert translation.gettext("Settings") == "設定"
                assert translation.gettext("Login") == "登入"

    def test_english_default_unchanged(self):
        from django.utils import translation

        with translation.override("en"):
            assert translation.gettext("Dashboard") == "Dashboard"


@pytest.mark.django_db
class TestLanguageSwitcher:
    def test_set_language_url_resolves(self):
        url = reverse("set_language")
        assert url == "/i18n/setlang/"

    def test_language_switcher_in_nav(self, authenticated_client):
        response = authenticated_client.get(reverse("dashboard"))
        assert response.status_code == 200
        # The select element and form should be present
        assert b'name="language"' in response.content
        assert b"/i18n/setlang/" in response.content

    def test_trans_tags_in_base_template(self):
        from pathlib import Path

        base = Path("templates/base.html").read_text(encoding="utf-8")
        assert "{% load i18n %}" in base
        assert "{% trans" in base
        assert "get_current_language" in base
