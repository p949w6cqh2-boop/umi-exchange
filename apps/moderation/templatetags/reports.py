"""Who would read a report, for the page that shows the form (founder's key 598)."""

from django import template

from apps.moderation import services

register = template.Library()


@register.simple_tag
def report_route(community, target_type, target, member):
    """Asked before the form is drawn, with the same function that decides when it is sent."""
    about = services.person_behind(target_type, target)
    return services.report_route(community, target_type, about=about, reporter=member)
