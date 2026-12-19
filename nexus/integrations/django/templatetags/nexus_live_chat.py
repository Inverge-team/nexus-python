"""``{% load nexus_live_chat %}{% nexus_live_chat %}`` — see :mod:`nexus.integrations.django.live_chat`."""

from django import template
from django.utils.safestring import mark_safe

from ..live_chat import render_widget

register = template.Library()


@register.simple_tag(takes_context=True)
def nexus_live_chat(context, widget=None, locale=None, identity=True, hidden=False, **attributes):
    """The Live Chat widget, signed in as ``request.user`` (anonymous for guests).

    Extra keyword arguments are shown to your agents (``plan=user.plan``)."""
    # Every value is escaped by widget_script(), so the markup is safe to emit.
    return mark_safe(render_widget(context.get("request"), widget=widget, locale=locale, identity=bool(identity), attributes=attributes, hidden=bool(hidden)))
