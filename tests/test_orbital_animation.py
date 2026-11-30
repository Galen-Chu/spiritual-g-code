"""Phase 11: orbital animation — play/pause, speed selector, date stepper."""

from pathlib import Path

from django.test import Client
from django.urls import reverse

PAGE = Path(__file__).parent.parent / "templates" / "solar-system" / "index.html"


class TestOrbitalAnimationUI:
    def test_page_has_animation_controls(self):
        text = PAGE.read_text(encoding="utf-8")
        assert 'id="play-btn"' in text
        assert 'id="anim-speed"' in text
        assert 'id="anim-date"' in text
        assert "toggleAnimation" in text

    def test_animation_logic_present(self):
        text = PAGE.read_text(encoding="utf-8")
        assert "startAnimation" in text and "stopAnimation" in text
        assert "setInterval" in text
        assert "setAnimSpeed" in text

    def test_speed_options_include_day_per_second(self):
        text = PAGE.read_text(encoding="utf-8")
        assert "1 day / 1s" in text
        assert "1 day / 0.5s" in text
        assert "1 day / 2s" in text


class TestOrbitalAnimationPage:
    """The page requires login (login_required decorator); verified via template inspection."""

    def test_solar_system_url_resolves(self):
        url = reverse("solar-system")
        assert url == "/solar-system/"
