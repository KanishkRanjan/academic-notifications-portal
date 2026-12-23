import hashlib
import json
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify
from . import audiences, phones, post_requests
from .access import audit, has_global, lock_portal, require, require_content
from .models import (
    AnnouncementTopic,
    Approval,
    ContentItem,
    Enrolment,
    Membership,
    Outbox,
    Preference,
    Recipient,
    Revision,
    ScanOverrideAlert,
    Scope,
)


NOTICE_KINDS = ("policy", "exam")
KIND_ICONS = {
    "general": Revision.Icon.ANNOUNCEMENT,
    "subject": Revision.Icon.SUBJECT,
    "exam": Revision.Icon.EXAM,
    "policy": Revision.Icon.POLICY,
    "timetable": Revision.Icon.CALENDAR,
}


def icon(revision):
    return revision.icon or KIND_ICONS[revision.item.kind]


# Staff choose the icon of these posts. Every other post uses the icon of its kind.
CHOSEN_ICON_KINDS = {"general", "subject", "exam"}


def audience(scope, at=None):
    at = at or timezone.now()
    memberships = (
        Membership.objects.filter(
            cancelled_at=None, starts__lte=at, status__in=["active", "repeat"], student__user__is_active=True
        )
        .filter(Q(ends__isnull=True) | Q(ends__gt=at))
        .select_related("student", "batch")
    )
    if scope.batch_id:
        memberships = memberships.filter(batch_id=scope.batch_id)
    if scope.year_id:
        memberships = memberships.filter(batch__year_id=scope.year_id)
    if scope.period_id:
        memberships = memberships.filter(batch__period_id=scope.period_id)
    if scope.offering_id:
        ids = (
            Enrolment.objects.filter(offering_id=scope.offering_id, starts__lte=at, cancelled_at=None)
            .filter(Q(ends__isnull=True) | Q(ends__gt=at))
            .values_list("student_id", flat=True)
        )
        memberships = memberships.filter(scope.offering.membership_filter(), student_id__in=ids)
    return {m.student.user_id: m.batch_id for m in memberships}


def operative(item, at=None):
    return (
        item.revisions.filter(state="published", effective_at__lte=at or timezone.now())
        .order_by("-effective_at", "-number")
        .first()
    )


def operative_revisions(items, at=None):
    """The operative revision of each item in a queryset, by item, in one query."""
    return {
        revision.item_id: revision
        for revision in Revision.objects.filter(
            item__in=items, state="published", effective_at__lte=at or timezone.now()
        )
        .select_related(
            "item__area__scope__batch",
            "item__area__scope__offering",
            "item__area__category",
            "author",
            "reminder_of",
        )
        .order_by("item_id", "-effective_at", "-number")
        .distinct("item_id")
    }


def fingerprint(revision):
    value = {
        k: str(getattr(revision, k))
        for k in [
            "title",
            "body",
            "summary",
            "effective_at",
            "deadline",
            "acknowledgement",
            "mandatory",
            "mandatory_reason",
        ]
    }
    if revision.description:
        value["description"] = revision.description
    if revision.icon:
        value["icon"] = revision.icon
    if revision.topics:
        value["topics"] = revision.topics
    if revision.action_url:
        value["action"] = [revision.action_label, revision.action_url]
    if revision.reminder_of_id:
        value["reminder_of"] = revision.reminder_of_id
    value.update(post_requests.fingerprint(revision))
    value["links"] = revision.links
    value["area"] = revision.item.area_id
    value["files"] = sorted(revision.attachments.values_list("digest", flat=True))
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def notification_rule(category):
    seen = set()
    while category:
        if category.pk in seen:
            raise ValidationError("Category inheritance contains a cycle.")
        seen.add(category.pk)
        if category.notification_rule != "inherit":
            return category.notification_rule
        category = category.parent
    return "choice"


def validate_links(links):
    if not isinstance(links, list) or len(links) > 20:
        raise ValidationError("Use at most 20 links.")
    for link in links:
        if (
            not isinstance(link, str)
            or len(link) > 2000
            or urlparse(link).scheme not in {"https", "http"}
            or not urlparse(link).hostname
        ):
            raise ValidationError("Links must be complete HTTP or HTTPS URLs.")


@transaction.atomic
def create_announcement_topic(actor, label, usage=AnnouncementTopic.Usage.ANNOUNCEMENTS):
    require(actor, "categories.manage", scope=Scope())
    lock_portal()
    validate_topic_usage(usage)
    slug = slugify(label, allow_unicode=True)
    if not slug:
        raise ValidationError("Enter a category name containing letters or numbers.")
    if AnnouncementTopic.objects.filter(Q(slug=slug) | Q(label__iexact=label)).exists():
        raise ValidationError("A category with this name already exists.")
    topic = AnnouncementTopic.objects.create(slug=slug, label=label, usage=usage)
    audit(actor, "announcement.topic.create", topic.pk, label, {"usage": usage})
    return topic


def validate_topic_usage(usage):
    if usage not in AnnouncementTopic.Usage.values:
        raise ValidationError("Choose Announcements, Policies, or both.")


@transaction.atomic
def change_topic_usage(actor, topic, usage):
    require(actor, "categories.manage", scope=Scope())
    validate_topic_usage(usage)
    lock_portal()
    topic.refresh_from_db()
    if topic.usage == usage:
        return topic
    before, topic.usage = topic.usage, usage
    topic.save(update_fields=["usage"])
    audit(actor, "announcement.topic.usage", topic.pk, topic.label, {"from": before, "to": usage})
    return topic


@transaction.atomic
def write_revision(actor, data, item=None):
    lock_portal()
    kind = item.kind if item else data["kind"]
    if item:
        area, keys, label = item.area, item.audience_keys, item.audience_label
        if data.get("audience") not in (None, item.audience_keys):
            raise ValidationError(
                "A revision cannot change the original post type or audience. Create a new post instead."
            )
    elif "audience" in data:
        chosen = audiences.plan(actor, kind, data["audience"])
        area, keys, label = chosen.area, chosen.keys, chosen.label
    else:
        # Internal publishers (document imports, the demo seed) address one fixed area.
        area = data["area"]
        keys = data.get("audience_keys") or [audiences.key_for_scope(area.scope)]
        label = data.get("audience_label") or audiences.label_for_scope(area.scope)
    require_content(actor, "write", area, kind)
    action_label = data.get("action_label", "")
    action_url = data.get("action_url", "")
    if not isinstance(action_label, str) or not isinstance(action_url, str):
        raise ValidationError("Enter a label and a complete URL for the primary action.")
    action_label, action_url = action_label.strip(), action_url.strip()
    if bool(action_label) != bool(action_url) or (kind != "general" and action_url):
        raise ValidationError("An announcement action requires both a label and a URL.")
    if action_url:
        validate_links([action_url])
    icon = data.get("icon") or ""
    if icon and (kind not in CHOSEN_ICON_KINDS or icon not in Revision.Icon.values):
        raise ValidationError(
            "Choose an icon from the list. Policies and timetables always use their own icon."
        )
    description = data.get("description") or ""
    if not isinstance(description, str) or (description and kind != "policy"):
        raise ValidationError("Only policies have a short description.")
    description = " ".join(description.split())
    if len(description) > 140:
        raise ValidationError("Keep the short description within 140 characters.")
    reminder = data.get("reminder_of")
    if reminder and (
        kind != "general"
        or reminder.kind != "general"
        or reminder.withdrawn
        or sorted(reminder.audience_keys) != sorted(keys)
        or not operative(reminder)
        or (item and item.pk == reminder.pk)
    ):
        raise ValidationError("Choose a published announcement for the same audience as the reminder.")
    topics = data.get("topics", [])
    if not isinstance(topics, list) or any(not isinstance(topic, str) for topic in topics):
        raise ValidationError("Choose categories from the list.")
    if topics and kind not in {"general", "policy"}:
        raise ValidationError("Categories are available for announcements and policies.")
    if topics:
        known = [
            topic.slug for topic in AnnouncementTopic.objects.filter(slug__in=topics) if topic.supports(kind)
        ]
        if set(known) != set(topics):
            raise ValidationError("Choose categories available for this type of post.")
        topics = known
    if kind == "timetable" and not area.scope.batch_id:
        raise ValidationError("A timetable notice goes to one batch.")
    if item:
        item = ContentItem.objects.select_for_update().get(pk=item.pk)
        if data.get("kind", item.kind) != item.kind or (data.get("area") and data["area"].pk != item.area_id):
            raise ValidationError(
                "A revision cannot change the original post type or audience. Create a new post instead."
            )
    else:
        item = ContentItem.objects.create(
            title=data["title"], kind=data["kind"], area=area, audience_keys=keys, audience_label=label
        )
    links = data.get("links", [])
    validate_links(links)
    asks = post_requests.clean(actor, data, keys, bool(action_url or links))
    revision = Revision(
        item=item,
        number=(item.revisions.order_by("-number").values_list("number", flat=True).first() or 0) + 1,
        author=actor,
        **{
            k: data[k]
            for k in [
                "title",
                "body",
                "summary",
                "effective_at",
                "deadline",
                "mandatory",
                "mandatory_reason",
            ]
            if k in data
        },
        **asks,
        links=list(dict.fromkeys(links)),
        topics=topics,
        description=description,
        icon=icon,
        action_label=action_label,
        action_url=action_url,
        reminder_of=reminder,
    )
    revision.full_clean(exclude=["fingerprint", "resolved_rule"])
    revision.save()
    audit(actor, "revision.create", revision.pk, revision.summary)
    return revision


@transaction.atomic
def transition(actor, revision, action, targets=None):
    """Move a revision through review and publication.

    `targets` maps user ids to batch ids. It replaces the area audience for publications that reach
    named students only, such as an exam seating plan; the area still decides who may publish.
    """
    lock_portal()
    revision = Revision.objects.select_for_update().select_related("item__area__category").get(pk=revision.pk)
    require_content(actor, action, revision.item.area, revision.item.kind)
    if action == "publish" and revision.state == "published":
        return revision
    if action == "review":
        if revision.state != "draft":
            raise ValidationError("Only a draft can enter review.")
        post_requests.check_ready(revision)
        revision.state = "review"
    elif action == "approve":
        if revision.state != "review":
            raise ValidationError("Review the revision before approval.")
        if revision.author_id == actor.pk:
            raise ValidationError("Authors cannot approve their own revision, including administrators.")
        if revision.attachments.exclude(scan="clean").exists():
            raise ValidationError("All attachments must pass the configured scanner before approval.")
        revision.fingerprint = fingerprint(revision)
        Approval.objects.create(revision=revision, approver=actor, fingerprint=revision.fingerprint)
        revision.state = "approved"
    else:
        from .files import publish_files, RELEASABLE_SCANS

        if revision.item.kind == "policy" and (
            revision.state != "approved"
            or not revision.approval_set.filter(fingerprint=fingerprint(revision)).exists()
        ):
            raise ValidationError("Publish only an approved exact policy revision.")
        accepted_scans = RELEASABLE_SCANS if revision.item.kind == "general" else ("clean",)
        if revision.attachments.exclude(scan__in=accepted_scans).exists():
            raise ValidationError(
                "Attachments must pass scanning or have an authorized announcement override."
            )
        post_requests.check_ready(revision)
        rule = notification_rule(revision.item.area.category)
        if revision.mandatory and rule != "forced":
            require(actor, "notification.mandatory", revision.item.area)
            if not revision.mandatory_reason.strip():
                raise ValidationError("A mandatory override needs a reason.")
        mandatory_delivery = revision.mandatory or rule == "forced"
        revision.resolved_rule = rule
        revision.state, revision.published_at = "published", timezone.now()
        revision.announce = revision.item.kind in ("general", *NOTICE_KINDS)
        revision.fingerprint = fingerprint(revision)
        targets = audiences.recipients(revision.item.audience_keys) if targets is None else targets
        recipients = []
        for user_id, batch_id in targets.items():
            preference = Preference.objects.filter(
                user_id=user_id, category=revision.item.area.category
            ).first()
            recipient = Recipient.objects.create(
                revision=revision,
                user_id=user_id,
                batch_id=batch_id,
                inbox=mandatory_delivery or preference is None or preference.inbox,
            )
            if mandatory_delivery or preference is None or preference.email:
                Outbox.objects.create(recipient=recipient)
            recipients.append(recipient)
        phones.queue(recipients, "publication")
        publish_files(revision)
        if revision.item.kind == "general":
            queue_scan_alerts(revision, actor)
    revision.save()
    audit(actor, f"revision.{action}", revision.pk)
    return revision


SCAN_ALERT = "files.scan.alerts"


def overridden_attachments(revision):
    return (
        revision.attachments.filter(scan="bypassed", removed_at=None).select_related("owner").order_by("pk")
    )


def queue_scan_alerts(revision, actor):
    """Queue one alert per holder of files.scan.alerts when an announcement goes out unscanned."""
    if not overridden_attachments(revision).exists():
        return
    from django.contrib.auth.models import User

    for user in User.objects.filter(is_active=True, student__isnull=True).order_by("pk"):
        if has_global(user, SCAN_ALERT):
            ScanOverrideAlert.objects.get_or_create(
                revision=revision, user=user, defaults={"published_by": actor}
            )


def scan_alert_message(alert):
    """Subject and body for a scan override alert. Names files and reasons; never includes file bytes or links."""
    from .models import Audit

    revision, item = alert.revision, alert.revision.item
    zone = ZoneInfo(settings.ACADEMIC_TIME_ZONE)

    def person(user):
        return f"{user.get_full_name() or user.username} ({user.username})"

    def when(moment):
        return timezone.localtime(moment, zone).strftime("%d %b %Y, %H:%M %Z")

    lines = [
        "An announcement was published with an attachment that skipped the malware scan.",
        "",
        f"Announcement: {revision.title}",
        f"Published by: {person(alert.published_by)} on {when(revision.published_at)}",
        f"Audience: {item.area.name} · {item.area.scope.name}",
        f"Link: {settings.ACCOUNT_PUBLIC_ORIGIN.rstrip('/')}/announcements?post={item.pk}",
    ]
    if revision.effective_at and revision.effective_at > revision.published_at:
        lines.append(f"Visible from: {when(revision.effective_at)}")
    lines += ["", "Attachments published without a completed scan:"]
    for upload in overridden_attachments(revision):
        record = (
            Audit.objects.filter(action="upload.scan_bypassed", target=str(upload.pk)).order_by("pk").first()
        )
        lines.append(f"- {upload.filename}, uploaded by {person(upload.owner)}")
        lines.append(f"  Reason recorded: {record.reason if record else 'not recorded'}")
    lines += [
        "",
        "The file is not attached to this message. Open the announcement in the portal to review it.",
        "You receive this because one of your roles includes Receive scan override alerts.",
    ]
    return f"Scan override published: {revision.title}", "\n".join(lines)
