from django.shortcuts import redirect


class PasswordChangeRequiredMiddleware:
    """Restrict accounts using temporary passwords to the password-change flow."""
    ALLOWED_PREFIXES = (
        '/accounts/change-password/',
        '/accounts/logout/',
        '/accounts/password-reset/',
        '/accounts/reset/',
        '/static/',
        '/media/',
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (user and user.is_authenticated and getattr(user, 'must_change_password', False)
                and not request.path.startswith(self.ALLOWED_PREFIXES)):
            return redirect('password_change')
        return self.get_response(request)


class SecurityAuditMiddleware:
    """Record authenticated authorization denials without logging request secrets."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code == 403:
            try:
                from .models import AuditLog
                user = getattr(request, 'user', None)
                if user and user.is_authenticated:
                    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
                    AuditLog.objects.create(
                        actor=user,
                        action='ACCESS_DENIED',
                        entity='Endpoint',
                        entity_id=request.path[:80],
                        details={
                            'path': request.path[:250],
                            'method': request.method,
                            'ip_address': (forwarded or request.META.get('REMOTE_ADDR', ''))[:64],
                            'user_agent': request.META.get('HTTP_USER_AGENT', '')[:500],
                        },
                    )
            except Exception:
                # Security logging must not turn an authorization response into a 500.
                pass
        return response


class SystemConfigurationMiddleware:
    """Apply the persisted maintenance switch and configured session lifetime."""
    EXEMPT_PREFIXES = (
        '/accounts/login/', '/accounts/logout/', '/accounts/change-password/',
        '/accounts/password-reset/', '/accounts/reset/', '/health/', '/static/', '/media/',
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            from .models import SystemConfiguration
            config = SystemConfiguration.objects.filter(pk=1).only('data').first()
            data = (config.data or {}) if config else {}
        except Exception:
            data = {}
        user = getattr(request, 'user', None)
        is_admin = bool(user and user.is_authenticated and user.role == 'ADMIN')
        if data.get('maintenance_mode') and not is_admin and not request.path.startswith(self.EXEMPT_PREFIXES):
            from django.http import HttpResponse
            from django.template import loader
            html = loader.render_to_string('shared/maintenance.html', {
                'message': data.get('maintenance_message') or 'We will be back shortly.'
            }, request=request)
            return HttpResponse(html, status=503)
        if getattr(request, 'session', None) is not None and request.user.is_authenticated:
            # V12.9: sliding 30-day session. The account remains signed in until
            # explicit logout or the session is invalidated by security controls.
            request.session.set_expiry(60 * 60 * 24 * 30)
        return self.get_response(request)
