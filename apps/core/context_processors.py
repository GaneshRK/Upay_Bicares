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
    from django.conf import settings
    return {
        "company_settings": branding,
        "unread_notification_count": unread_count,
        "developer_website_url": getattr(settings, "DEVELOPER_WEBSITE_URL", ""),
    }

COLLECTOR_ACCESS_KEYS = (
    'can_view_customers', 'can_add_customers', 'can_edit_customers',
    'can_view_applications', 'can_review_applications', 'can_edit_applications',
    'can_approve_applications', 'can_reject_applications', 'can_view_assigned_accounts',
    'can_view_payments', 'can_verify_payments', 'can_record_collections',
    'can_view_reports', 'can_send_notifications', 'can_modify_terms', 'can_activate_loans',
)

def collector_access(request):
    """Expose the same per-Collector access flags used by server-side guards."""
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated or user.role != 'COLLECTOR':
        return {'collector_access': {key: True for key in COLLECTOR_ACCESS_KEYS}}
    state = {key: False for key in COLLECTOR_ACCESS_KEYS}
    for key in ('can_view_customers','can_view_assigned_accounts','can_view_payments','can_record_collections','can_view_reports','can_send_notifications'):
        state[key] = True
    try:
        permission = user.loan_permissions
        for key in ('can_view_applications','can_review_applications','can_edit_applications',
                    'can_approve_applications','can_reject_applications','can_modify_terms',
                    'can_activate_loans','can_verify_payments'):
            state[key] = bool(getattr(permission, key))
        from .models import AuditLog
        latest = AuditLog.objects.filter(
            action='COLLECTOR_ACCESS_PERMISSIONS_UPDATED', entity='CollectorLoanPermission',
            entity_id=str(permission.pk)
        ).order_by('-created_at','-pk').first()
        if latest and isinstance(latest.details, dict):
            for key in state:
                if key in latest.details:
                    state[key] = bool(latest.details[key])
    except Exception:
        pass
    return {'collector_access': state}
