from .models import CompanySettings, Notification

def company_branding(request):
    """Expose branding and the signed-in user's unread notification count."""
    try:
        branding = CompanySettings.objects.filter(pk=1).first()
    except Exception:
        branding = None
    unread_count = 0
    if getattr(request, 'user', None) is not None and request.user.is_authenticated:
        try:
            unread_count = Notification.objects.filter(user=request.user, read=False).count()
        except Exception:
            # Keep login/public pages available during initial database setup.
            unread_count = 0
    return {"company_settings": branding, "unread_notification_count": unread_count}
