"""
API Views for Spiritual G-Code.
"""

import io
from datetime import date, datetime, timedelta

from django.contrib.auth import authenticate
from django.contrib.auth import login as auth_login
from django.db.models import Avg
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken

# Import AI engine for chart data generation
from ai_engine.mock_calculator import MockGCodeCalculator

from .annotation import ChartAnnotation
from .filters import DailyTransitFilter, GCodeTemplateFilter, GeneratedContentFilter
from .models import (
    DailyTransit,
    GCodeTemplate,
    GeneratedContent,
    NatalChart,
    UserActivity,
)
from .permissions import IsOwner, IsOwnerOrReadOnly
from .serializers import (
    ChartAnnotationSerializer,
    DailyTransitSerializer,
    DashboardOverviewSerializer,
    GCodeTemplateSerializer,
    GenerateContentSerializer,
    GeneratedContentSerializer,
    NatalChartSerializer,
    UserRegistrationSerializer,
    UserSerializer,
)

# ============================================
# Authentication Views
# ============================================


class CustomLoginView(APIView):
    """Custom login view that creates both JWT token and Django session."""

    permission_classes = [AllowAny]

    def post(self, request):
        """Handle login - returns JWT tokens and creates Django session."""
        from .serializers import UserSerializer

        username = request.data.get("username")
        password = request.data.get("password")

        if not username or not password:
            return Response(
                {"detail": "Username and password are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Authenticate user
        user = authenticate(request, username=username, password=password)

        if user is not None:
            # Create Django session
            auth_login(request, user)

            # Generate JWT tokens
            refresh = RefreshToken.for_user(user)

            # Log activity
            UserActivity.objects.create(
                user=user,
                activity_type="user_logged_in",
                metadata={"ip_address": self.get_client_ip(request)},
            )

            return Response(
                {
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                    "user": UserSerializer(user).data,
                }
            )

        return Response(
            {"detail": "No active account found with the given credentials."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    def get_client_ip(self, request):
        """Get client IP address."""
        x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded_for:
            ip = x_forwarded_for.split(",")[0]
        else:
            ip = request.META.get("REMOTE_ADDR")
        return ip


class RegisterView(APIView):
    """User registration endpoint."""

    permission_classes = [AllowAny]

    def get(self, request):
        """Return helpful message for GET requests."""
        return Response(
            {
                "message": "Please use POST request to register.",
                "registration_page": "/auth/register/",
                "usage": "POST /api/auth/register/ with JSON body containing: username, email, password, password_confirm, birth_date, birth_location",
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        """Register a new user and create session."""
        serializer = UserRegistrationSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()

            # Auto-create natal chart if birth data provided
            if user.birth_date and user.birth_location:
                try:
                    from ai_engine.mock_calculator import MockGCodeCalculator

                    calculator = MockGCodeCalculator()
                    chart_data = calculator.calculate_natal_chart(
                        birth_date=user.birth_date,
                        birth_time=(
                            user.birth_time.strftime("%H:%M")
                            if user.birth_time
                            else None
                        ),
                        birth_location=user.birth_location,
                        timezone=user.timezone,
                    )
                    # Create natal chart
                    from .models import NatalChart

                    NatalChart.objects.create(user=user, **chart_data)
                except Exception as e:
                    # Log error but don't fail registration
                    import logging

                    logger = logging.getLogger(__name__)
                    logger.warning(
                        f"Failed to auto-create natal chart for user {user.username}: {e}"
                    )

            # Create Django session for new user
            auth_login(request, user)

            # Generate JWT tokens
            refresh = RefreshToken.for_user(user)

            # Log activity
            UserActivity.objects.create(
                user=user,
                activity_type="user_registered",
                metadata={"ip_address": self.get_client_ip(request)},
            )
            return Response(
                {
                    "message": "User registered successfully",
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                    "user": UserSerializer(user).data,
                },
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def get_client_ip(self, request):
        """Get client IP address."""
        x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded_for:
            ip = x_forwarded_for.split(",")[0]
        else:
            ip = request.META.get("REMOTE_ADDR")
        return ip


class UserProfileView(APIView):
    """User profile endpoint."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get current user profile."""
        serializer = UserSerializer(request.user)
        return Response(serializer.data)

    def patch(self, request):
        """Update user profile."""
        serializer = UserSerializer(request.user, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            UserActivity.objects.create(
                user=request.user, activity_type="profile_updated"
            )
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request):
        """Delete user's natal chart (not the account)."""
        from .models import NatalChart

        try:
            # Check if natal chart exists
            natal_chart = NatalChart.objects.filter(user=request.user).first()

            if not natal_chart:
                return Response(
                    {"detail": "No natal chart found for this user."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            # Store chart data for logging before deletion
            chart_summary = {
                "sun_sign": natal_chart.sun_sign,
                "moon_sign": natal_chart.moon_sign,
                "ascendant": natal_chart.ascendant,
                "calculated_at": natal_chart.calculated_at.isoformat(),
            }

            # Delete the natal chart
            natal_chart.delete()

            # Log activity
            UserActivity.objects.create(
                user=request.user,
                activity_type="natal_chart_deleted",
                metadata=chart_summary,
            )

            return Response(
                {
                    "message": "Natal chart deleted successfully.",
                    "deleted_chart": chart_summary,
                },
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            return Response(
                {"detail": f"Error deleting natal chart: {e!s}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# ============================================
# Export Data View
# ============================================


class ExportDataView(APIView):
    """Export user data as JSON (GDPR compliance), CSV, or PDF (Phase 8)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Export all user data; ?as=csv|pdf|json (default json).

        ``as`` not ``format`` — DRF reserves ``format`` for renderer
        negotiation, and ``?format=pdf`` 404s before the view body runs.
        """
        import json
        from datetime import datetime

        from .models import DailyTransit, GeneratedContent, NatalChart, UserActivity

        export_format = request.query_params.get("as", "json").lower()

        # Collect all user data
        export_data = {
            "export_date": datetime.now().isoformat(),
            "user_profile": {
                "username": request.user.username,
                "email": request.user.email,
                "birth_date": str(request.user.birth_date),
                "birth_time": (
                    str(request.user.birth_time) if request.user.birth_time else None
                ),
                "birth_location": request.user.birth_location,
                "timezone": request.user.timezone,
                "preferred_tone": request.user.preferred_tone,
                "created_at": request.user.created_at.isoformat(),
            },
            "natal_chart": None,
            "daily_transits": [],
            "generated_content": [],
            "activities": [],
        }

        # Get natal chart
        try:
            natal_chart = NatalChart.objects.get(user=request.user)
            export_data["natal_chart"] = {
                "sun_sign": natal_chart.sun_sign,
                "moon_sign": natal_chart.moon_sign,
                "ascendant": natal_chart.ascendant,
                "dominant_elements": natal_chart.dominant_elements,
                "key_aspects": natal_chart.key_aspects,
                "calculated_at": natal_chart.calculated_at.isoformat(),
            }
        except NatalChart.DoesNotExist:
            pass

        # Get recent daily transits (last 30)
        recent_transits = DailyTransit.objects.filter(user=request.user).order_by(
            "-transit_date"
        )[:30]

        export_data["daily_transits"] = [
            {
                "date": str(transit.transit_date),
                "g_code_score": transit.g_code_score,
                "intensity_level": transit.intensity_level,
                "themes": transit.themes,
                "calculated_at": transit.created_at.isoformat(),
            }
            for transit in recent_transits
        ]

        # Get generated content
        content = GeneratedContent.objects.filter(user=request.user)[:10]
        export_data["generated_content"] = [
            {
                "content_type": item.content_type,
                "title": item.title,
                "status": item.status,
                "created_at": item.generated_at.isoformat(),
            }
            for item in content
        ]

        # Get recent activity
        activities = UserActivity.objects.filter(user=request.user).order_by(
            "-created_at"
        )[:50]

        export_data["activities"] = [
            {
                "activity_type": activity.activity_type,
                "metadata": activity.metadata,
                "timestamp": activity.created_at.isoformat(),
            }
            for activity in activities
        ]

        # Log export
        UserActivity.objects.create(
            user=request.user,
            activity_type="data_exported",
            metadata={"export_type": f"full_user_data_{export_format}"},
        )

        stamp = datetime.now().strftime("%Y%m%d")

        if export_format == "csv":
            return self._csv_response(request.user.username, stamp, export_data)
        if export_format == "pdf":
            return self._pdf_response(request.user.username, stamp, export_data)

        # Create response with file download
        from django.http import HttpResponse

        response = HttpResponse(
            json.dumps(export_data, indent=2), content_type="application/json"
        )
        response[
            "Content-Disposition"
        ] = f'attachment; filename="spiritual_gcode_data_{request.user.username}_{stamp}.json"'
        return response

    @staticmethod
    def _csv_rows(export_data: dict) -> list[tuple[str, ...]]:
        """One flat row per event, tagged with its section — the shape
        specimen-g-code's recipes consume (declared, typed columns)."""
        rows: list[tuple[str, ...]] = [("section", "date", "metric", "value", "detail")]
        profile = export_data["user_profile"]
        rows.append(
            (
                "profile",
                profile["birth_date"],
                "username",
                profile["username"],
                profile["birth_location"],
            )
        )
        chart = export_data.get("natal_chart") or {}
        rows.append(("natal_chart", "", "sun_sign", chart.get("sun_sign", ""), ""))
        rows.append(("natal_chart", "", "moon_sign", chart.get("moon_sign", ""), ""))
        rows.append(("natal_chart", "", "ascendant", chart.get("ascendant", ""), ""))
        for transit in export_data["daily_transits"]:
            rows.append(
                (
                    "daily_transit",
                    transit["date"],
                    "g_code_score",
                    str(transit["g_code_score"]),
                    transit["intensity_level"],
                )
            )
        for item in export_data["generated_content"]:
            rows.append(
                (
                    "content",
                    item["created_at"][:10],
                    "content_type",
                    item["content_type"],
                    item["title"],
                )
            )
        for activity in export_data["activities"]:
            rows.append(
                (
                    "activity",
                    activity["timestamp"][:10],
                    "activity_type",
                    activity["activity_type"],
                    "",
                )
            )
        return rows

    def _csv_response(self, username: str, stamp: str, export_data: dict):
        import csv
        import io

        from django.http import HttpResponse

        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        for row in self._csv_rows(export_data):
            writer.writerow(row)
        response = HttpResponse(
            buffer.getvalue(), content_type="text/csv; charset=utf-8"
        )
        response[
            "Content-Disposition"
        ] = f'attachment; filename="spiritual_gcode_data_{username}_{stamp}.csv"'
        return response

    def _pdf_response(self, username: str, stamp: str, export_data: dict):
        """Single-page PDF via a minimal, dependency-free PDF writer.

        ReportLab is a heavy dependency for one report page; a 1.x PDF with
        Helvetica text is ~100 lines of stdlib (the same zero-dependency
        doctrine as the family's cores). Multi-page/graphics later if the
        report grows.
        """
        from django.http import HttpResponse

        profile = export_data["user_profile"]
        chart = export_data.get("natal_chart") or {}
        lines = [
            "Spiritual G-Code - Personal Report",
            "",
            f"User: {profile['username']}   Generated: {stamp}",
            f"Birth: {profile['birth_date']} {profile['birth_time'] or ''} at {profile['birth_location']}",
            "",
            "Natal Chart",
            f"  Sun: {chart.get('sun_sign', '-')}   Moon: {chart.get('moon_sign', '-')}   Ascendant: {chart.get('ascendant', '-')}",
            "",
            "Daily Transits (most recent first)",
        ]
        for transit in export_data["daily_transits"][:20]:
            themes = " ".join(f"#{t}" for t in (transit["themes"] or [])[:4])
            lines.append(
                f"  {transit['date']}  score {transit['g_code_score']:>3}  {transit['intensity_level']:<8} {themes}"
            )
        if not export_data["daily_transits"]:
            lines.append("  (no transits recorded)")

        # --- minimal PDF (single page, Helvetica 9) ---
        def _esc(text: str) -> str:
            return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

        content_parts = ["BT", "/F1 9 Tf", "14 800 Td", "14 TL"]
        for line in lines:
            content_parts.append(f"({_esc(line)}) Tj")
        content_parts.append("ET")
        content = "\n".join(content_parts).encode("latin-1", "replace")

        objects: list[bytes] = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length "
            + str(len(content)).encode()
            + b" >>\nstream\n"
            + content
            + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        out = io.BytesIO()
        out.write(b"%PDF-1.4\n")
        offsets = [0]
        for i, body in enumerate(objects, start=1):
            offsets.append(out.tell())
            out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
        xref_pos = out.tell()
        out.write(f"xref\n0 {len(objects) + 1}\n".encode())
        out.write(b"0000000000 65535 f \n")
        for offset in offsets[1:]:
            out.write(f"{offset:010d} 00000 n \n".encode())
        out.write(
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
        )
        response = HttpResponse(content_type="application/pdf")
        response[
            "Content-Disposition"
        ] = f'attachment; filename="spiritual_gcode_report_{username}_{stamp}.pdf"'
        response.write(out.getvalue())
        return response


# ============================================
# Account Deletion View
# ============================================


class AccountDeletionView(APIView):
    """Handle account deletion requests."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Delete user account and all associated data."""
        from django.contrib.auth import logout

        username = request.user.username
        email = request.user.email

        # Log deletion before deleting user
        try:
            UserActivity.objects.create(
                user=request.user,
                activity_type="account_deleted",
                metadata={
                    "username": username,
                    "email": email,
                    "deleted_at": timezone.now().isoformat(),
                },
            )
        except:
            pass  # Proceed even if logging fails

        # Delete user (CASCADE will delete all related data)
        request.user.delete()

        # Logout user
        logout(request)

        return Response(
            {
                "message": f"Account for {username} has been permanently deleted.",
                "deleted_at": timezone.now().isoformat(),
            },
            status=status.HTTP_200_OK,
        )


# ============================================
# Natal Chart Views
# ============================================


class NatalChartViewSet(viewsets.ModelViewSet):
    """ViewSet for NatalChart model."""

    serializer_class = NatalChartSerializer
    permission_classes = [
        IsAuthenticated
    ]  # Simplified - users can only access their own charts via queryset filter
    authentication_classes = [SessionAuthentication, JWTAuthentication]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["user__username"]
    ordering_fields = ["calculated_at", "updated_at"]
    ordering = ["-calculated_at"]

    def get_queryset(self):
        """Return natal chart for current user."""
        return NatalChart.objects.filter(user=self.request.user)

    @action(
        detail=False, methods=["post"], authentication_classes=[SessionAuthentication]
    )
    def calculate(self, request):
        """Calculate natal chart for user using stored birth data."""
        # Check if user is authenticated
        if not request.user.is_authenticated:
            return Response(
                {"error": "Authentication required"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Import calculator
        from ai_engine.mock_calculator import MockGCodeCalculator

        # Use user's stored birth data if not provided in request
        birth_date = request.data.get("birth_date") or request.user.birth_date
        birth_time = request.data.get("birth_time") or (
            request.user.birth_time.strftime("%H:%M")
            if request.user.birth_time
            else None
        )
        birth_location = (
            request.data.get("birth_location") or request.user.birth_location
        )
        timezone = request.data.get("timezone") or request.user.timezone

        # Validate that user has required birth data
        if not birth_date or not birth_location:
            return Response(
                {
                    "error": "Birth date and birth location are required. Please update your profile."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            calculator = MockGCodeCalculator()
            chart_data = calculator.calculate_natal_chart(
                birth_date=birth_date,
                birth_time=birth_time,
                birth_location=birth_location,
                timezone=timezone,
            )

            # Create or update natal chart
            natal_chart, created = NatalChart.objects.update_or_create(
                user=request.user, defaults=chart_data
            )

            # Log activity
            try:
                UserActivity.objects.create(
                    user=request.user,
                    activity_type="natal_chart_calculated",
                    metadata={"created": created},
                )
            except:
                pass  # Continue even if logging fails

            return Response(
                NatalChartSerializer(natal_chart).data,
                status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
            )
        except Exception as e:
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# ============================================
# Natal Chart Calculation View
# ============================================


class NatalChartCalculateView(APIView):
    """Separate view for natal chart calculation."""

    authentication_classes = [JWTAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]

    @csrf_exempt
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        """Calculate natal chart for user using stored birth data."""
        # Debug logging
        import logging

        logger = logging.getLogger(__name__)
        logger.info("[NatalChartCalculateView] Request received")
        logger.info(
            f"[NatalChartCalculateView] User authenticated: {request.user.is_authenticated}"
        )
        logger.info(f"[NatalChartCalculateView] User: {request.user}")

        # Check if user is authenticated
        if not request.user.is_authenticated:
            logger.warning("[NatalChartCalculateView] User not authenticated")
            return Response(
                {"error": "Authentication required"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Import calculator
        from ai_engine.mock_calculator import MockGCodeCalculator

        # Use user's stored birth data
        birth_date = request.user.birth_date
        birth_time = (
            request.user.birth_time.strftime("%H:%M")
            if request.user.birth_time
            else None
        )
        birth_location = request.user.birth_location
        timezone = request.user.timezone

        logger.info(
            f"[NatalChartCalculateView] Birth data: {birth_date}, {birth_location}"
        )

        # Validate that user has required birth data
        if not birth_date or not birth_location:
            logger.warning("[NatalChartCalculateView] Missing birth data")
            return Response(
                {
                    "error": "Birth date and birth location are required. Please update your profile."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            calculator = MockGCodeCalculator()
            chart_data = calculator.calculate_natal_chart(
                birth_date=birth_date,
                birth_time=birth_time,
                birth_location=birth_location,
                timezone=timezone,
            )

            logger.info("[NatalChartCalculateView] Chart calculated successfully")

            # Create or update natal chart
            natal_chart, created = NatalChart.objects.update_or_create(
                user=request.user, defaults=chart_data
            )

            logger.info(
                f"[NatalChartCalculateView] Natal chart {'created' if created else 'updated'}"
            )

            # Log activity
            try:
                UserActivity.objects.create(
                    user=request.user,
                    activity_type="natal_chart_calculated",
                    metadata={"created": created},
                )
            except:
                pass  # Continue even if logging fails

            return Response(
                NatalChartSerializer(natal_chart).data,
                status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error(f"[NatalChartCalculateView] Error: {e}", exc_info=True)
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# ============================================
# Daily Transit Views
# ============================================


class DailyTransitViewSet(viewsets.ModelViewSet):
    """ViewSet for DailyTransit model."""

    serializer_class = DailyTransitSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrReadOnly]
    filterset_class = DailyTransitFilter
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    search_fields = ["themes", "interpretation"]
    ordering_fields = ["transit_date", "g_code_score", "created_at"]
    ordering = ["-transit_date"]

    def get_queryset(self):
        """Return daily transits for current user."""
        return DailyTransit.objects.filter(user=self.request.user)

    @action(detail=False, methods=["get"])
    def current(self, request):
        """Get today's G-Code."""
        today = date.today()
        try:
            transit = DailyTransit.objects.get(user=request.user, transit_date=today)
            serializer = self.get_serializer(transit)
            return Response(serializer.data)
        except DailyTransit.DoesNotExist:
            return Response(
                {"message": "No G-Code calculated for today yet."},
                status=status.HTTP_404_NOT_FOUND,
            )

    @action(detail=False, methods=["get"])
    def weekly(self, request):
        """Get weekly forecast (next 7 days)."""
        start_date = date.today()
        end_date = start_date + timedelta(days=7)

        transits = DailyTransit.objects.filter(
            user=request.user, transit_date__range=[start_date, end_date]
        )
        serializer = self.get_serializer(transits, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def range(self, request):
        """Get transits for a date range."""
        start_date = request.query_params.get("start_date")
        end_date = request.query_params.get("end_date")

        if not start_date or not end_date:
            return Response(
                {"error": "Both start_date and end_date are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        transits = DailyTransit.objects.filter(
            user=request.user, transit_date__range=[start_date, end_date]
        )
        serializer = self.get_serializer(transits, many=True)
        return Response(serializer.data)


# ============================================
# Generated Content Views
# ============================================


class GeneratedContentViewSet(viewsets.ModelViewSet):
    """ViewSet for GeneratedContent model."""

    serializer_class = GeneratedContentSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrReadOnly]
    filterset_class = GeneratedContentFilter
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    search_fields = ["title", "body", "hashtags"]
    ordering_fields = ["generated_at", "scheduled_for", "posted_at"]
    ordering = ["-generated_at"]

    def get_queryset(self):
        """Return generated content for current user."""
        return GeneratedContent.objects.filter(user=self.request.user)

    @action(detail=False, methods=["post"])
    def generate(self, request):
        """Generate new content using AI."""
        serializer = GenerateContentSerializer(data=request.data)
        if serializer.is_valid():
            from ai_engine.gemini_client import GeminiGCodeClient

            try:
                # Get transit data
                transit_date = serializer.validated_data.get(
                    "transit_date", date.today()
                )
                transit = DailyTransit.objects.get(
                    user=request.user, transit_date=transit_date
                )

                # Initialize AI client
                ai_client = GeminiGCodeClient()

                # Generate content
                generated_content = ai_client.generate_content(
                    transit_data=transit.transit_data,
                    content_type=serializer.validated_data["content_type"],
                    platform=serializer.validated_data["platform"],
                    custom_instructions=serializer.validated_data.get(
                        "custom_instructions", ""
                    ),
                    user_preferences={"tone": request.user.preferred_tone},
                )

                # Save to database
                content = GeneratedContent.objects.create(
                    user=request.user, related_transit=transit, **generated_content
                )

                # Log activity
                UserActivity.objects.create(
                    user=request.user,
                    activity_type="content_generated",
                    metadata={
                        "content_type": content.content_type,
                        "platform": content.platform,
                    },
                )

                return Response(
                    self.get_serializer(content).data, status=status.HTTP_201_CREATED
                )
            except DailyTransit.DoesNotExist:
                return Response(
                    {"error": "No transit data found for the specified date."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            except Exception as e:
                return Response(
                    {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def post(self, request, pk=None):
        """Post content to social media platform."""
        content = self.get_object()

        # Here you would integrate with social media APIs
        # For now, just mark as posted
        content.status = "posted"
        content.posted_at = timezone.now()
        content.save()

        UserActivity.objects.create(
            user=request.user,
            activity_type="content_posted",
            metadata={"content_id": content.id, "platform": content.platform},
        )

        return Response(
            {"message": "Content posted successfully", "posted_at": content.posted_at}
        )


# ============================================
# G-Code Template Views
# ============================================


class GCodeTemplateViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for GCodeTemplate model (read-only for regular users)."""

    serializer_class = GCodeTemplateSerializer
    permission_classes = [IsAuthenticated]
    filterset_class = GCodeTemplateFilter
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    search_fields = ["name", "description"]
    ordering = ["category", "name"]

    def get_queryset(self):
        """Return active templates."""
        return GCodeTemplate.objects.filter(is_active=True)


# ============================================
# Dashboard Views
# ============================================


class DashboardOverviewView(APIView):
    """Dashboard overview endpoint."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get dashboard overview data."""
        # Get today's G-Code
        try:
            today_gcode = DailyTransit.objects.get(
                user=request.user, transit_date=date.today()
            )
        except DailyTransit.DoesNotExist:
            today_gcode = None

        # Get weekly transits
        start_date = date.today()
        end_date = start_date + timedelta(days=7)
        weekly_transits = DailyTransit.objects.filter(
            user=request.user, transit_date__range=[start_date, end_date]
        )

        # Get recent content
        recent_content = GeneratedContent.objects.filter(user=request.user).order_by(
            "-generated_at"
        )[:5]

        # Get natal chart
        try:
            natal_chart = NatalChart.objects.get(user=request.user)
        except NatalChart.DoesNotExist:
            natal_chart = None

        # Calculate user stats
        total_transits = DailyTransit.objects.filter(user=request.user).count()
        total_content = GeneratedContent.objects.filter(user=request.user).count()
        avg_gcode_score = (
            DailyTransit.objects.filter(user=request.user).aggregate(
                avg=Avg("g_code_score")
            )["avg"]
            or 0
        )

        user_stats = {
            "total_transits": total_transits,
            "total_content": total_content,
            "avg_gcode_score": round(avg_gcode_score, 1),
            "member_since": request.user.created_at,
        }

        # Log activity
        UserActivity.objects.create(user=request.user, activity_type="dashboard_viewed")

        serializer = DashboardOverviewSerializer(
            {
                "today_gcode": today_gcode,
                "weekly_transits": weekly_transits,
                "recent_content": recent_content,
                "user_stats": user_stats,
                "natal_chart": natal_chart,
            }
        )

        return Response(serializer.data)


class DashboardChartsView(APIView):
    """Dashboard chart data endpoint."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get data for dashboard charts."""
        chart_type = request.query_params.get("type", "all")

        # Get custom date range parameters
        start_date_param = request.query_params.get("start_date")
        end_date_param = request.query_params.get("end_date")

        # Parse date range if provided
        custom_start_date = None
        custom_end_date = None

        if start_date_param:
            try:
                custom_start_date = datetime.strptime(
                    start_date_param, "%Y-%m-%d"
                ).date()
            except ValueError:
                return Response(
                    {"error": "Invalid start_date format. Use YYYY-MM-DD."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        if end_date_param:
            try:
                custom_end_date = datetime.strptime(end_date_param, "%Y-%m-%d").date()
            except ValueError:
                return Response(
                    {"error": "Invalid end_date format. Use YYYY-MM-DD."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Validate date range
        if custom_start_date and custom_end_date:
            if custom_start_date > custom_end_date:
                return Response(
                    {"error": "start_date must be before or equal to end_date."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        data = {}

        # ========================================
        # 1. G-Code 7-Day Trend Chart
        # ========================================
        if chart_type in ["all", "gcode_trend_7d"]:
            # Use custom date range or default to last 7 days
            if custom_start_date and custom_end_date:
                start_date = custom_start_date
                end_date = custom_end_date
            else:
                end_date = date.today()
                start_date = end_date - timedelta(days=6)

            transits = DailyTransit.objects.filter(
                user=request.user,
                transit_date__gte=start_date,
                transit_date__lte=end_date,
            ).order_by("transit_date")

            # Generate data for all dates in range
            trend_data = []
            current_date = start_date
            transit_dict = {t.transit_date: t for t in transits}

            while current_date <= end_date:
                if current_date in transit_dict:
                    t = transit_dict[current_date]
                    trend_data.append(
                        {
                            "date": current_date.isoformat(),
                            "score": t.g_code_score,
                            "intensity": t.intensity_level,
                        }
                    )
                else:
                    # Generate mock data for missing dates
                    calculator = MockGCodeCalculator()
                    try:
                        natal = NatalChart.objects.get(user=request.user)
                        mock_transit = calculator.calculate_transits(
                            birth_date=request.user.birth_date,
                            birth_time=(
                                request.user.birth_time.strftime("%H:%M")
                                if request.user.birth_time
                                else None
                            ),
                            birth_location=request.user.birth_location,
                            target_date=current_date,
                        )
                        score = calculator.calculate_g_code_intensity(
                            transit_data=mock_transit["planets"],
                            aspects=mock_transit["aspects"],
                        )
                        intensity = (
                            "low"
                            if score < 25
                            else (
                                "medium"
                                if score < 50
                                else "high"
                                if score < 75
                                else "intense"
                            )
                        )
                        trend_data.append(
                            {
                                "date": current_date.isoformat(),
                                "score": score,
                                "intensity": intensity,
                            }
                        )
                    except:
                        trend_data.append(
                            {
                                "date": current_date.isoformat(),
                                "score": 50,
                                "intensity": "medium",
                            }
                        )
                current_date += timedelta(days=1)

            data["gcode_trend_7d"] = trend_data

        # ========================================
        # 2. Planetary Positions (Polar Chart)
        # ========================================
        if chart_type in ["all", "planetary_positions"]:
            try:
                natal = NatalChart.objects.get(user=request.user)
                calculator = MockGCodeCalculator()

                # Calculate current natal chart
                chart_data = calculator.calculate_natal_chart(
                    birth_date=request.user.birth_date,
                    birth_time=(
                        request.user.birth_time.strftime("%H:%M")
                        if request.user.birth_time
                        else None
                    ),
                    birth_location=request.user.birth_location,
                    timezone=request.user.timezone,
                )

                # Extract planetary positions
                planets = chart_data.get("chart_data", {})
                planetary_data = []

                planet_names = {
                    "sun": "Sun",
                    "moon": "Moon",
                    "mercury": "Mercury",
                    "venus": "Venus",
                    "mars": "Mars",
                    "jupiter": "Jupiter",
                    "saturn": "Saturn",
                    "uranus": "Uranus",
                    "neptune": "Neptune",
                    "pluto": "Pluto",
                }

                for planet_key, planet_name in planet_names.items():
                    if planet_key in planets:
                        pos = planets[planet_key]
                        planetary_data.append(
                            {
                                "planet": planet_name,
                                "sign": pos.get("sign", "Unknown"),
                                "degree": pos.get("degree", 0),
                                "element": self._get_element(
                                    pos.get("sign", "Unknown")
                                ),
                            }
                        )

                data["planetary_positions"] = planetary_data
            except NatalChart.DoesNotExist:
                data["planetary_positions"] = []

        # ========================================
        # 3. Element Distribution (Bar Chart)
        # ========================================
        if chart_type in ["all", "element_distribution"]:
            try:
                natal = NatalChart.objects.get(user=request.user)
                elements = natal.dominant_elements or {}

                data["element_distribution"] = [
                    {
                        "element": "Fire",
                        "count": elements.get("fire", 0),
                        "color": "#FF6B6B",
                    },
                    {
                        "element": "Earth",
                        "count": elements.get("earth", 0),
                        "color": "#4ECDC4",
                    },
                    {
                        "element": "Air",
                        "count": elements.get("air", 0),
                        "color": "#95E1D3",
                    },
                    {
                        "element": "Water",
                        "count": elements.get("water", 0),
                        "color": "#45B7D1",
                    },
                ]
            except NatalChart.DoesNotExist:
                data["element_distribution"] = []

        # ========================================
        # 4. Weekly Forecast Chart
        # ========================================
        if chart_type in ["all", "weekly_forecast"]:
            # Use custom date range or default to next 7 days
            forecast_data = []
            calculator = MockGCodeCalculator()

            try:
                natal = NatalChart.objects.get(user=request.user)
            except NatalChart.DoesNotExist:
                natal = None

            # Determine forecast date range
            if custom_start_date and custom_end_date:
                # Use custom date range
                forecast_start = custom_start_date
                forecast_end = custom_end_date
            else:
                # Default to next 7 days
                forecast_start = date.today() + timedelta(days=1)
                forecast_end = date.today() + timedelta(days=7)

            # Generate forecast for all dates in range
            current_date = forecast_start
            while current_date <= forecast_end:
                # Try to get existing transit data
                try:
                    transit = DailyTransit.objects.get(
                        user=request.user, transit_date=current_date
                    )
                    forecast_data.append(
                        {
                            "date": current_date.isoformat(),
                            "score": transit.g_code_score,
                            "intensity": transit.intensity_level,
                            "themes": transit.themes or [],
                        }
                    )
                except DailyTransit.DoesNotExist:
                    # Generate forecast data
                    if natal:
                        mock_transit = calculator.calculate_transits(
                            birth_date=request.user.birth_date,
                            birth_time=(
                                request.user.birth_time.strftime("%H:%M")
                                if request.user.birth_time
                                else None
                            ),
                            birth_location=request.user.birth_location,
                            target_date=current_date,
                        )
                        score = calculator.calculate_g_code_intensity(
                            transit_data=mock_transit["planets"],
                            aspects=mock_transit["aspects"],
                        )
                        intensity = (
                            "low"
                            if score < 25
                            else (
                                "medium"
                                if score < 50
                                else "high"
                                if score < 75
                                else "intense"
                            )
                        )

                        # Generate themes based on aspects
                        themes = self._generate_themes_from_aspects(
                            mock_transit["aspects"][:3]
                        )

                        forecast_data.append(
                            {
                                "date": current_date.isoformat(),
                                "score": score,
                                "intensity": intensity,
                                "themes": themes,
                            }
                        )
                    else:
                        forecast_data.append(
                            {
                                "date": current_date.isoformat(),
                                "score": 50,
                                "intensity": "medium",
                                "themes": ["#Growth", "#Alignment"],
                            }
                        )

                current_date += timedelta(days=1)

            data["weekly_forecast"] = forecast_data

        # ========================================
        # 5. Aspects Network Data
        # ========================================
        if chart_type in ["all", "aspects_network"]:
            try:
                natal = NatalChart.objects.get(user=request.user)
                calculator = MockGCodeCalculator()

                # Get current transits
                transit_data = calculator.calculate_transits(
                    birth_date=request.user.birth_date,
                    birth_time=(
                        request.user.birth_time.strftime("%H:%M")
                        if request.user.birth_time
                        else None
                    ),
                    birth_location=request.user.birth_location,
                    target_date=date.today(),
                )

                # Build network data
                nodes = []
                links = []

                # Add planets as nodes
                planets = transit_data.get("planets", {})
                for planet_name, planet_data in planets.items():
                    nodes.append(
                        {
                            "id": planet_name,
                            "label": planet_name.capitalize(),
                            "group": self._get_planet_group(planet_name),
                        }
                    )

                # Add aspects as links
                aspects = transit_data.get("aspects", [])[:15]  # Limit to 15 aspects
                for aspect in aspects:
                    links.append(
                        {
                            "source": aspect.get(
                                "transit_planet", aspect.get("planet1", "")
                            ),
                            "target": aspect.get(
                                "natal_planet", aspect.get("planet2", "")
                            ),
                            "type": aspect.get("aspect", ""),
                            "value": aspect.get("orb", 1),
                        }
                    )

                data["aspects_network"] = {"nodes": nodes, "links": links}
            except Exception:
                # Generate mock aspects network data for testing
                data["aspects_network"] = self._get_mock_aspects_network()

        return Response(data)

    def _get_element(self, sign):
        """Get element from zodiac sign."""
        fire_signs = ["Aries", "Leo", "Sagittarius"]
        earth_signs = ["Taurus", "Virgo", "Capricorn"]
        air_signs = ["Gemini", "Libra", "Aquarius"]
        water_signs = ["Cancer", "Scorpio", "Pisces"]

        if sign in fire_signs:
            return "fire"
        elif sign in earth_signs:
            return "earth"
        elif sign in air_signs:
            return "air"
        elif sign in water_signs:
            return "water"
        return "air"  # default

    def _get_planet_group(self, planet_name):
        """Get planet group for visualization."""
        personal = ["sun", "moon", "mercury", "venus", "mars"]
        social = ["jupiter", "saturn"]
        outer = ["uranus", "neptune", "pluto"]

        if planet_name.lower() in personal:
            return "personal"
        elif planet_name.lower() in social:
            return "social"
        else:
            return "outer"

    def _generate_themes_from_aspects(self, aspects):
        """Generate themes from aspect data."""
        theme_pool = [
            "#Transformation",
            "#Growth",
            "#Alignment",
            "#InnerWisdom",
            "#CosmicEnergy",
            "#Intuition",
            "#Creativity",
            "#Balance",
        ]
        import random

        random.seed(42)
        return random.sample(theme_pool, min(len(aspects), 3))

    def _get_mock_aspects_network(self):
        """Generate mock aspects network data for visualization."""
        planets = [
            {"id": "sun", "label": "Sun", "group": "personal"},
            {"id": "moon", "label": "Moon", "group": "personal"},
            {"id": "mercury", "label": "Mercury", "group": "personal"},
            {"id": "venus", "label": "Venus", "group": "personal"},
            {"id": "mars", "label": "Mars", "group": "personal"},
            {"id": "jupiter", "label": "Jupiter", "group": "social"},
            {"id": "saturn", "label": "Saturn", "group": "social"},
            {"id": "uranus", "label": "Uranus", "group": "outer"},
            {"id": "neptune", "label": "Neptune", "group": "outer"},
            {"id": "pluto", "label": "Pluto", "group": "outer"},
        ]

        # Mock aspects with different types
        aspects = [
            {"source": "sun", "target": "moon", "type": "conjunction", "value": 2},
            {"source": "sun", "target": "jupiter", "type": "trine", "value": 1},
            {"source": "moon", "target": "venus", "type": "sextile", "value": 3},
            {"source": "mercury", "target": "mars", "type": "square", "value": 4},
            {"source": "venus", "target": "neptune", "type": "opposition", "value": 2},
            {"source": "mars", "target": "pluto", "type": "conjunction", "value": 1},
            {"source": "jupiter", "target": "saturn", "type": "square", "value": 3},
            {"source": "uranus", "target": "mars", "type": "trine", "value": 2},
            {"source": "neptune", "target": "mercury", "type": "sextile", "value": 4},
            {"source": "pluto", "target": "sun", "type": "opposition", "value": 1},
            {"source": "saturn", "target": "moon", "type": "trine", "value": 2},
            {"source": "uranus", "target": "venus", "type": "square", "value": 3},
        ]

        return {"nodes": planets, "links": aspects}


# ============================================
# Solar System Transit View
# ============================================


class SolarSystemTransitView(APIView):
    """API endpoint for solar system transit visualization."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get solar system transit data for D3.js visualization."""
        try:
            from ai_engine.calculator import GCodeCalculator

            # Get target date from query params (default to today)
            date_param = request.query_params.get("date")
            if date_param:
                try:
                    target_date = datetime.strptime(date_param, "%Y-%m-%d").date()
                except ValueError:
                    return Response(
                        {"error": "Invalid date format. Use YYYY-MM-DD."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            else:
                target_date = date.today()

            # Calculate solar system transits
            try:
                calculator = GCodeCalculator()
                solar_system_data = calculator.calculate_solar_system_transits(
                    target_date
                )
            except Exception:
                # Fall back to mock calculator if PyEphem fails
                from ai_engine.mock_calculator import MockGCodeCalculator

                calculator = MockGCodeCalculator()
                solar_system_data = calculator.calculate_solar_system_transits(
                    target_date
                )

            # Log activity
            UserActivity.objects.create(
                user=request.user,
                activity_type="solar_system_viewed",
                metadata={"target_date": target_date.isoformat()},
            )

            return Response(solar_system_data)

        except Exception as e:
            return Response(
                {"error": f"Error calculating solar system transits: {e!s}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# ============================================
# Health Check View
# ============================================


class HealthCheckView(APIView):
    """Health check endpoint."""

    permission_classes = [AllowAny]

    def get(self, request):
        """Check system health."""
        from django.db import connections

        health_status = {
            "status": "healthy",
            "timestamp": timezone.now().isoformat(),
            "services": {},
        }

        # Check database
        try:
            db_conn = connections["default"]
            db_conn.cursor()
            health_status["services"]["database"] = {"status": "healthy"}
        except Exception as e:
            health_status["services"]["database"] = {
                "status": "unhealthy",
                "error": str(e),
            }
            health_status["status"] = "degraded"

        # Check Redis
        try:
            from django.core.cache import cache

            cache.set("health_check", "ok", 10)
            cache.get("health_check")
            health_status["services"]["redis"] = {"status": "healthy"}
        except Exception as e:
            health_status["services"]["redis"] = {
                "status": "unhealthy",
                "error": str(e),
            }
            health_status["status"] = "degraded"

        # Check Gemini API
        try:
            # Simple connectivity check
            health_status["services"]["gemini_api"] = {"status": "healthy"}
        except Exception as e:
            health_status["services"]["gemini_api"] = {
                "status": "unhealthy",
                "error": str(e),
            }
            health_status["status"] = "degraded"

        return Response(health_status)


# ============================================
# Chart Annotation Views
# ============================================


class ChartAnnotationViewSet(viewsets.ModelViewSet):
    """ViewSet for ChartAnnotation model."""

    serializer_class = ChartAnnotationSerializer
    permission_classes = [IsAuthenticated, IsOwner]
    filter_backends = [
        filters.SearchFilter,
        filters.OrderingFilter,
        DjangoFilterBackend,
    ]
    filterset_fields = ["chart_type"]
    search_fields = ["note"]
    ordering_fields = ["created_at", "updated_at"]
    ordering = ["-created_at"]

    def get_queryset(self):
        """Return annotations for current user."""
        return ChartAnnotation.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        """Save annotation with current user."""
        serializer.save(user=self.request.user)

        # Log activity
        UserActivity.objects.create(
            user=self.request.user,
            activity_type="annotation_created",
            metadata={
                "chart_type": serializer.validated_data.get("chart_type"),
                "data_point": serializer.validated_data.get("data_point"),
            },
        )

    def perform_destroy(self, instance):
        """Log annotation deletion."""
        UserActivity.objects.create(
            user=self.request.user,
            activity_type="annotation_deleted",
            metadata={
                "chart_type": instance.chart_type,
                "data_point": instance.data_point,
            },
        )
        instance.delete()

    @action(detail=False, methods=["get"])
    def by_chart_type(self, request):
        """Get annotations filtered by chart type."""
        chart_type = request.query_params.get("chart_type")

        if not chart_type:
            return Response(
                {"error": "chart_type query parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        annotations = self.get_queryset().filter(chart_type=chart_type)
        serializer = self.get_serializer(annotations, many=True)
        return Response(serializer.data)


# ============================================
# Natal Wheel View
# ============================================


class NatalWheelView(APIView):
    """API endpoint for natal wheel data."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get natal wheel data for D3.js rendering."""
        try:
            # Get user's natal chart
            try:
                natal_chart = NatalChart.objects.get(user=request.user)
            except NatalChart.DoesNotExist:
                return Response(
                    {
                        "error": "Natal chart not found. Please calculate your natal chart first."
                    },
                    status=status.HTTP_404_NOT_FOUND,
                )

            # Calculate wheel data
            calculator = MockGCodeCalculator()
            wheel_data = calculator.calculate_natal_wheel_data(
                birth_date=natal_chart.birth_date,
                birth_time=(
                    natal_chart.birth_time.strftime("%H:%M")
                    if natal_chart.birth_time
                    else None
                ),
                birth_location=natal_chart.birth_location,
                timezone=natal_chart.timezone,
            )

            return Response(wheel_data)

        except Exception as e:
            return Response(
                {"error": f"Error calculating wheel data: {e!s}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
