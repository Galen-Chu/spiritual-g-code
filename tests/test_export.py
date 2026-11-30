"""Export view (Phase 8): JSON / CSV / PDF formats."""

from __future__ import annotations

import csv
import io
import json

import pytest
from django.urls import reverse

from api.models import DailyTransit


@pytest.mark.django_db
class TestExportJSON:
    def test_default_json_export(self, authenticated_client):
        response = authenticated_client.get(reverse("user-export-data"))
        assert response.status_code == 200
        assert response["Content-Type"].startswith("application/json")
        data = json.loads(response.content)
        assert "user_profile" in data and "daily_transits" in data


@pytest.mark.django_db
class TestExportCSV:
    def test_csv_export_rows_and_header(self, authenticated_client, test_user):
        DailyTransit.objects.create(
            user=test_user,
            transit_date="2026-11-30",
            transit_data={},
            aspects_to_natal=[],
            g_code_score=73,
            themes=["focus", "flow"],
            intensity_level="medium",
            affirmation="Stay present.",
            practical_guidance=["Morning pages"],
        )
        response = authenticated_client.get(reverse("user-export-data") + "?as=csv")
        assert response.status_code == 200
        assert response["Content-Type"].startswith("text/csv")
        assert "spiritual_gcode_data_" in response["Content-Disposition"]
        rows = list(csv.reader(io.StringIO(response.content.decode("utf-8"))))
        assert rows[0] == ["section", "date", "metric", "value", "detail"]
        transit_rows = [r for r in rows if r[0] == "daily_transit"]
        assert transit_rows and transit_rows[0][1] == "2026-11-30"
        assert transit_rows[0][3] == "73"
        # profile row present
        assert any(r[0] == "profile" for r in rows)


@pytest.mark.django_db
class TestExportPDF:
    def test_pdf_export_is_a_valid_pdf(self, authenticated_client):
        response = authenticated_client.get(reverse("user-export-data") + "?as=pdf")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/pdf"
        assert "spiritual_gcode_report_" in response["Content-Disposition"]
        body = response.content
        assert body.startswith(b"%PDF-1.4")
        assert b"%%EOF" in body
        assert b"/Type /Catalog" in body
        assert b"startxref" in body
        # content stream carries the report text (Latin-1 fallback for any CJK)
        assert b"Spiritual G-Code - Personal Report" in body


@pytest.mark.django_db
class TestExportLogsActivity:
    def test_export_logs_the_format(self, authenticated_client):
        from api.models import UserActivity

        authenticated_client.get(reverse("user-export-data") + "?as=csv")
        activity = UserActivity.objects.filter(activity_type="data_exported").latest(
            "created_at"
        )
        assert activity.metadata["export_type"] == "full_user_data_csv"
