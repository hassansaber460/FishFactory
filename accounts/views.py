from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from accounts.forms import AppUserCreateForm, AppUserUpdateForm
from accounts.models import AppUser
from accounts.services import AccountsValidationError, create_user, set_user_active, update_user
from core.auth import ManagerRequiredMixin, manager_required

PAGE_SIZE = 20


class UserListView(ManagerRequiredMixin, ListView):
    model = AppUser
    template_name = "accounts/user_list.html"
    context_object_name = "users"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        qs = AppUser.objects.order_by("username")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(username__icontains=q) | Q(full_name__icontains=q))
        is_active = self.request.GET.get("is_active")
        if is_active == "1":
            qs = qs.filter(is_active=True)
        elif is_active == "0":
            qs = qs.filter(is_active=False)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        context["filter_querystring"] = params.urlencode()
        context["q"] = (self.request.GET.get("q") or "").strip()
        context["selected_active"] = self.request.GET.get("is_active", "")
        return context


class UserDetailView(ManagerRequiredMixin, DetailView):
    model = AppUser
    template_name = "accounts/user_detail.html"
    context_object_name = "account_user"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        u = self.object
        context["inspections_count"] = u.quality_inspections.count()
        context["movements_count"] = u.performed_stock_movements.count()
        context["approved_invoices_count"] = u.approved_sales_invoices.count()
        context["is_self"] = u.pk == self.request.user.pk
        return context


@manager_required
def user_create_view(request):
    if request.method == "POST":
        form = AppUserCreateForm(request.POST)
        if form.is_valid():
            try:
                user = create_user(
                    username=form.cleaned_data["username"],
                    full_name=form.cleaned_data["full_name"],
                    password=form.cleaned_data["password"],
                    is_active=form.cleaned_data["is_active"],
                    is_staff=form.cleaned_data["is_staff"],
                )
            except AccountsValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم إنشاء حساب المستخدم بنجاح.")
                return redirect("accounts:user_detail", pk=user.pk)
    else:
        form = AppUserCreateForm()
    return render(request, "accounts/user_form.html", {"form": form, "is_create": True})


@manager_required
def user_update_view(request, pk):
    account_user = get_object_or_404(AppUser, pk=pk)
    if request.method == "POST":
        form = AppUserUpdateForm(request.POST, instance=account_user)
        if form.is_valid():
            try:
                updated = update_user(
                    account_user,
                    username=form.cleaned_data["username"],
                    full_name=form.cleaned_data["full_name"],
                    is_active=form.cleaned_data["is_active"],
                    is_staff=form.cleaned_data["is_staff"],
                    password=form.cleaned_data.get("new_password") or None,
                    actor=request.user,
                )
            except AccountsValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                if updated.pk == request.user.pk and form.cleaned_data.get("new_password"):
                    update_session_auth_hash(request, updated)
                messages.success(request, "تم تحديث بيانات المستخدم بنجاح.")
                return redirect("accounts:user_detail", pk=account_user.pk)
    else:
        form = AppUserUpdateForm(instance=account_user)
    return render(
        request,
        "accounts/user_form.html",
        {"form": form, "account_user": account_user, "is_create": False},
    )


@manager_required
@require_POST
def user_toggle_active_view(request, pk):
    account_user = get_object_or_404(AppUser, pk=pk)
    try:
        updated = set_user_active(account_user, not account_user.is_active, actor=request.user)
    except AccountsValidationError as exc:
        messages.error(request, exc.message)
    else:
        state_text = "تفعيل" if updated.is_active else "تعطيل"
        messages.success(request, f"تم {state_text} حساب '{updated.username}' بنجاح.")
    return redirect("accounts:user_detail", pk=account_user.pk)
