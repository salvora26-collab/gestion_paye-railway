from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path


urlpatterns = [
    path("api/auth/", include("accounts.auth_urls")),
    path("api/", include("accounts.companies_urls")),
    path("api/accounts/", include("accounts.users_urls")),
    path("api/", include("hr.urls")),
]

if "django.contrib.admin" in settings.INSTALLED_APPS:
    from django.contrib import admin

    urlpatterns.insert(0, path("admin/", admin.site.urls))

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
