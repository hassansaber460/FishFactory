from django import template
from django.utils.safestring import mark_safe

from core.qr import make_qr_svg

register = template.Library()


@register.simple_tag
def qr_svg(text: str, size: int = 108) -> str:
    if not text:
        return ""
    return mark_safe(make_qr_svg(str(text), pixel_size=int(size)))
