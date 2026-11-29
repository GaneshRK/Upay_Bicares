from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import (
    User, CollectorGroup, LoanProduct, LoanApplication, Loan, Installment,
    ActiveCollectorAssignment, Payment, PaymentAllocation, Notification,
    AuditLog, CollectorLoanPermission, ApplicationReviewNote,
    ApplicationRevision, CompanySettings,
)


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'role', 'public_id', 'is_active')
    fieldsets = UserAdmin.fieldsets + (('UPAY profile', {
        'fields': ('role', 'public_id', 'phone', 'address', 'must_change_password',
                  'is_supervisor', 'can_switch_receiver', 'upi_id', 'upi_approved')
    }),)

    def has_delete_permission(self, request, obj=None):
        # User removal can orphan operational history; deactivate accounts instead.
        return False


class ImmutableRecordAdmin(admin.ModelAdmin):
    """Read-only admin visibility for financial, decision and audit history."""
    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LoanApplication)
class LoanApplicationAdmin(ImmutableRecordAdmin):
    list_display = ('id', 'customer', 'requested_amount', 'status', 'assigned_collector', 'created_at')
    list_filter = ('status', 'frequency')
    search_fields = ('applicant_name', 'applicant_email', 'applicant_phone')


@admin.register(Loan)
class LoanAdmin(ImmutableRecordAdmin):
    list_display = ('id', 'customer', 'principal', 'total_payable', 'status')
    list_filter = ('status', 'frequency')


@admin.register(Installment)
class InstallmentAdmin(ImmutableRecordAdmin):
    list_display = ('loan', 'number', 'due_date', 'scheduled_amount')


@admin.register(Payment)
class PaymentAdmin(ImmutableRecordAdmin):
    list_display = ('id', 'loan', 'customer', 'amount', 'method', 'status', 'created_at')
    list_filter = ('status', 'method')
    search_fields = ('reference',)


@admin.register(PaymentAllocation)
class PaymentAllocationAdmin(ImmutableRecordAdmin):
    list_display = ('payment', 'installment', 'amount')


@admin.register(ActiveCollectorAssignment)
class ActiveCollectorAssignmentAdmin(ImmutableRecordAdmin):
    list_display = ('collector', 'upi_id_snapshot', 'started_at', 'ended_at', 'changed_by')


@admin.register(AuditLog)
class AuditLogAdmin(ImmutableRecordAdmin):
    list_display = ('created_at', 'actor', 'action', 'entity', 'entity_id')
    list_filter = ('action', 'entity')
    search_fields = ('entity_id', 'action')


@admin.register(ApplicationRevision)
class ApplicationRevisionAdmin(ImmutableRecordAdmin):
    list_display = ('application', 'actor', 'created_at')


@admin.register(ApplicationReviewNote)
class ApplicationReviewNoteAdmin(ImmutableRecordAdmin):
    list_display = ('application', 'author', 'note_type', 'created_at')
    list_filter = ('note_type',)


@admin.register(CompanySettings)
class CompanySettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not CompanySettings.objects.filter(pk=1).exists()

    def has_delete_permission(self, request, obj=None):
        return False


for model in (CollectorGroup, LoanProduct, Notification, CollectorLoanPermission):
    admin.site.register(model)
