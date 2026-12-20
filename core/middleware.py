"""Middleware for tracking live users, user activity logs, devices, countries, and errors."""

from __future__ import annotations

import ipaddress

from django.utils import timezone


_IGNORED_PREFIXES = (
    "/static/",
    "/media/",
    "/favicon.ico",
)
_POLLING_PATHS = {
    "/inventory/cold-storage-3d/state/",
    "/inventory/cold-storage-3d/reports/check/",
}


def _extract_client_ip(request) -> str:
    for header in ("HTTP_CF_CONNECTING_IP", "HTTP_X_FORWARDED_FOR", "REMOTE_ADDR"):
        raw = (request.META.get(header) or "").strip()
        if raw:
            return raw.split(",")[0].strip()[:64]
    return ""


def _extract_country(request, ip_addr: str) -> str:
    cf_country = (request.META.get("HTTP_CF_IPCOUNTRY") or "").strip().upper()
    if cf_country and cf_country not in ("XX", "T1"):
        return cf_country[:64]
    if ip_addr:
        try:
            ip_obj = ipaddress.ip_address(ip_addr)
            if ip_obj.is_loopback or ip_obj.is_private:
                return "Local"
        except ValueError:
            pass
    return "Unknown"


def _parse_user_agent(ua: str) -> tuple[str, str, str]:
    low = (ua or "").lower()
    if any(tok in low for tok in ("ipad", "tablet", "kindle", "silk")):
        device = "Tablet"
    elif any(tok in low for tok in ("mobi", "android", "iphone", "ipod", "windows phone")):
        device = "Mobile"
    else:
        device = "Desktop"

    if "edg/" in low or "edge/" in low:
        browser = "Edge"
    elif "opr/" in low or "opera" in low:
        browser = "Opera"
    elif "chrome/" in low and "chromium" not in low:
        browser = "Chrome"
    elif "firefox/" in low:
        browser = "Firefox"
    elif "safari/" in low and "chrome/" not in low:
        browser = "Safari"
    else:
        browser = "Other"

    if "android" in low:
        os_name = "Android"
    elif "iphone" in low or "ipad" in low or "ios" in low:
        os_name = "iOS"
    elif "windows" in low:
        os_name = "Windows"
    elif "mac os" in low or "macintosh" in low:
        os_name = "macOS"
    elif "linux" in low:
        os_name = "Linux"
    else:
        os_name = "Other"

    return device, browser, os_name


def _classify_action(method: str, path: str, status_code: int) -> str:
    if status_code >= 400:
        return "ERROR"
    if "/login" in path and method == "POST":
        return "LOGIN"
    if "/export/" in path:
        return "EXPORT"
    if method in ("POST", "PUT", "PATCH"):
        if "delete" in path or "cancel" in path:
            return "DELETE"
        if "edit" in path or "update" in path or "toggle" in path:
            return "UPDATE"
        return "CREATE"
    if method == "DELETE":
        return "DELETE"
    return "VIEW"


class SystemMonitoringMiddleware:
    """Record live user sessions, activity logs, device/country stats, and HTTP/server errors."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path or "/"
        if path.startswith(_IGNORED_PREFIXES) or path in _POLLING_PATHS:
            return self.get_response(request)

        try:
            response = self.get_response(request)
        except Exception as exc:
            self._record_event(request, status_code=500, error_detail=f"{type(exc).__name__}: {exc}")
            raise

        self._record_event(request, status_code=getattr(response, "status_code", 200))
        return response

    def _record_event(self, request, *, status_code: int, error_detail: str = "") -> None:
        try:
            from core.models import LiveUserSession, UserActivityLog

            path = (request.path or "/")[:255]
            method = (request.method or "GET")[:10]
            user = getattr(request, "user", None)
            is_auth = bool(user is not None and getattr(user, "is_authenticated", False))
            ip_addr = _extract_client_ip(request)
            country = _extract_country(request, ip_addr)
            ua = (request.META.get("HTTP_USER_AGENT") or "")[:300]
            device_type, browser, os_name = _parse_user_agent(ua)

            if is_auth and hasattr(request, "session"):
                if not request.session.session_key:
                    request.session.save()
                skey = (request.session.session_key or f"user-{user.pk}")[:64]
                LiveUserSession.objects.update_or_create(
                    session_key=skey,
                    defaults={
                        "user": user,
                        "ip_address": ip_addr,
                        "country": country,
                        "device_type": device_type,
                        "browser": browser,
                        "os_name": os_name,
                        "user_agent": ua,
                        "last_path": path,
                        "last_seen_at": timezone.now(),
                    },
                )

            # Avoid logging monitoring self-polling noise unless error/export
            if path.startswith("/monitoring/") and method == "GET" and status_code < 400 and "export" not in path:
                return

            action = _classify_action(method, path, status_code)
            summary = f"{method} {path} ({status_code})"
            UserActivityLog.objects.create(
                user=user if is_auth else None,
                username_snapshot=(getattr(user, "full_name", "") or getattr(user, "username", "")) if is_auth else "زائر",
                action_type=action,
                method=method,
                path=path,
                status_code=status_code,
                ip_address=ip_addr,
                country=country,
                device_type=device_type,
                browser=browser,
                summary=summary[:300],
                error_detail=(error_detail or "")[:1000],
            )
        except Exception:
            # Telemetry must never break normal factory operations
            pass
