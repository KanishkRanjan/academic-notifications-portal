"""Allowed email domains for the two account categories."""

import re

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework import serializers

from . import access
from .academic_api import StrictInput
from .models import PortalState, default_management_domains, default_student_domains


class DomainSettingsInput(StrictInput):
    student_domains = serializers.ListField(
        child=serializers.CharField(max_length=253), min_length=1, max_length=20
    )
    management_domains = serializers.ListField(
        child=serializers.CharField(max_length=253), min_length=1, max_length=20
    )
    reason = serializers.CharField(max_length=500)


def allowed_email(email, category, state=None):
    state = state or PortalState.objects.filter(pk=1).first()
    lists = {
        "student": state.student_domains if state else default_student_domains(),
        "management": state.management_domains if state else default_management_domains(),
    }
    _, separator, domain = email.strip().casefold().rpartition("@")
    return bool(separator and domain in lists[category])


@transaction.atomic
def save(actor, data):
    access.require_global(actor, "accounts.domains")
    state = access.lock_portal()
    before = {"student_domains": state.student_domains, "management_domains": state.management_domains}
    for key in ("student_domains", "management_domains"):
        domains = sorted({item.casefold().strip() for item in data[key]})
        if any(
            not re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain
            )
            for domain in domains
        ):
            raise ValidationError("Enter exact email domains, such as adypu.edu.in.")
        setattr(state, key, domains)
    if not allowed_email(actor.email, "management", state):
        raise ValidationError("Keep your own email domain enabled for Management accounts.")
    if state.owner and not allowed_email(state.owner.email, "management", state):
        raise ValidationError("Keep the portal owner's email domain enabled for Management accounts.")
    state.save(update_fields=["student_domains", "management_domains"])
    for key, staff in (("student_domains", False), ("management_domains", True)):
        removed = set(before[key]) - set(getattr(state, key))
        if removed:
            people = User.objects.filter(student__isnull=staff)
            access.sign_out_everywhere(
                *(u for u in people if u.email.strip().casefold().rpartition("@")[2] in removed)
            )
    access.audit(
        actor,
        "accounts.domains",
        "portal",
        data["reason"],
        {
            "before": before,
            "after": {
                "student_domains": state.student_domains,
                "management_domains": state.management_domains,
            },
        },
    )
    return state
