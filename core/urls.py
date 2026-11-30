"""
URL configuration for Spiritual G-Code project.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework_simplejwt.views import TokenRefreshView, TokenVerifyView

from api.views import CustomLoginView
from api.views_html import (
    content_view,
    dashboard_view,
    login_view,
    logout_view,
    natal_view,
    register_view,
    settings_view,
    solar_system_view,
    test_login_view,
    wheel_view,
)

urlpatterns = [
    # Admin
    path("admin/", admin.site.urls),
    # Frontend Pages
    path("", dashboard_view, name="dashboard"),
    path("natal/", natal_view, name="natal"),
    path("natal/wheel/", wheel_view, name="wheel"),
    path("solar-system/", solar_system_view, name="solar-system"),
    path("content/", content_view, name="content"),
    path("settings/", settings_view, name="settings"),
    path("auth/login/", login_view, name="login"),
    path("auth/logout/", logout_view, name="logout"),
    path("auth/register/", register_view, name="register"),
    path("auth/test-login/", test_login_view, name="test_login"),
    # Phase 9: i18n language switcher
    path("i18n/", include("django.conf.urls.i18n")),
    # API - JWT Authentication with Session support
    path("api/auth/login/", CustomLoginView.as_view(), name="token_obtain_pair"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/auth/token/verify/", TokenVerifyView.as_view(), name="token_verify"),
    # API Routes
    path("api/", include("api.urls")),
    # API Documentation
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]

# Serve media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

# Admin Site Configuration
admin.site.site_header = "Spiritual G-Code Administration"
admin.site.site_title = "G-Code Admin"
admin.site.index_title = "Welcome to Spiritual G-Code Administration"
