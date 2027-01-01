import hashlib
import json
from collections import Counter
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.text import slugify
from . import audiences, phones, post_requests
from .access import audit, clean_reason, content_allowed, has_global, lock_portal, require, require_content
from .models import (
    AcademicPeriod,
    AnnouncementTopic,
    Approval,
    Audit,
    ContentItem,
    Enrolment,
    GuestViewDaily,
    Holiday,
    Membership,
    Outbox,
    Preference,
    Recipient,
    Revision,
    ScanOverrideAlert,
    Scope,
    Seat,
    Student,
)


NOTICE_KINDS = ("policy", "exam")
KIND_ICONS = {
    "general": Revision.Icon.ANNOUNCEMENT,
    "subject": Revision.Icon.SUBJECT,
    "exam": Revision.Icon.EXAM,
    "policy": Revision.Icon.POLICY,
    "timetable": Revision.Icon.CALENDAR,
    "meeting": Revision.Icon.CALENDAR,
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


# --- which version counts -------------------------------------------------------------------------
# Of the published versions that have started, the one that started last counts. When two start at the
# same time, the higher number does. A version that was dropped before it started never counts.
UNPUBLISHED = ("draft", "review", "approved")


def posted_at(revision):
    """The time a post is listed under: when students could first read it.

    The notice about a planned policy or exam reaches them before it starts.
    """
    published = revision.published_at or revision.effective_at
    return published if revision.item.kind in NOTICE_KINDS else max(published, revision.effective_at)


def place(revision):
    """Sorts the versions of one post: of those that have started, the last one counts."""
    return revision.effective_at, revision.number


def after(revision, starts=None, prefix=""):
    """The versions that count instead of this one, once they have started."""
    starts = starts or revision.effective_at
    return Q(**{f"{prefix}effective_at__gt": starts}) | Q(
        **{f"{prefix}effective_at": starts, f"{prefix}number__gt": revision.number}
    )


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


# Anybody may read the old versions of a policy. A timetable's notice is never public.
KEEPS_OLD = ("policy", "timetable")


def told_newer(recipient):
    """Whether this person also has a later version of the post, whose message says what counts now."""
    revision = recipient.revision
    return (
        Recipient.objects.filter(
            user=recipient.user_id,
            revision__item=revision.item_id,
            revision__state="published",
            revision__effective_at__lte=timezone.now(),
        )
        .filter(after(revision, prefix="revision__"))
        .exists()
    )


def replaced(revision, at=None):
    """Whether another version has taken the place of this one, so that the public no longer reads it."""
    if revision.item.kind in KEEPS_OLD or revision.state != "published":
        return False
    at = at or timezone.now()
    return revision.effective_at <= at and operative(revision.item, at).pk != revision.pk


def reads_old(user, item):
    """Staff who work with a post, or read its reports, may still read the versions that were replaced."""
    return any(
        content_allowed(user, action, item.area, item.kind)
        for action in ("write", "review", "approve", "publish", "reports")
    )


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
    value["files"] = sorted(upload.digest for upload in revision.attachments.all())
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def version(revision):
    """Names what a person approves or publishes: all that an approval covers, and who receives it."""
    shown = json.dumps([fingerprint(revision), sorted(revision.item.audience_keys)])
    return hashlib.sha256(shown.encode()).hexdigest()[:16]


def contributors(revisions):
    """Everybody who wrote a version or changed its files, by version. None of them may approve it."""
    found = {revision.pk: {revision.author_id} for revision in revisions}
    changes = Audit.objects.filter(
        action__in=("revision.create", "revision.edit", "revision.file.add", "revision.file.remove"),
        target__in=[str(pk) for pk in found],
    )
    for target, actor in changes.values_list("target", "actor_id"):
        found[int(target)].add(actor)
    return found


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
    if AnnouncementTopic.objects.filter(label__iexact=label).exists():
        raise ValidationError("A category with this name already exists.")
    slug = _new_slug(label)
    topic = AnnouncementTopic.objects.create(slug=slug, label=label, usage=usage)
    audit(actor, "announcement.topic.create", topic.pk, label, {"usage": usage})
    return topic


def _new_slug(label):
    """An internal name that no category has, and no post still carries from a deleted one."""
    base = slugify(label, allow_unicode=True)[:70]
    if not base:
        raise ValidationError("Enter a category name containing letters or numbers.")
    slug, number = base, 1
    while (
        AnnouncementTopic.objects.filter(slug=slug).exists()
        or Revision.objects.filter(topics__contains=[slug]).exists()
    ):
        number += 1
        slug = f"{base}-{number}"
    return slug


def validate_topic_usage(usage):
    if usage not in AnnouncementTopic.Usage.values:
        raise ValidationError("Choose Announcements, Policies, or both.")


def topic_counts(actor):
    """How many posts have each category, in the version saved last."""
    require(actor, "categories.manage", scope=Scope())
    latest = Revision.objects.order_by("item_id", "-number").distinct("item_id")
    return Counter(slug for topics in latest.values_list("topics", flat=True) for slug in set(topics))


@transaction.atomic
def change_topic(actor, topic, label, usage):
    """Rename a category or change where it is used. Its internal name stays, so posts keep it."""
    require(actor, "categories.manage", scope=Scope())
    validate_topic_usage(usage)
    lock_portal()
    topic = AnnouncementTopic.objects.get(pk=topic.pk)
    if not slugify(label, allow_unicode=True):
        raise ValidationError("Enter a category name containing letters or numbers.")
    if AnnouncementTopic.objects.filter(label__iexact=label).exclude(pk=topic.pk).exists():
        raise ValidationError("A category with this name already exists.")
    before = {"label": topic.label, "usage": topic.usage}
    if before == {"label": label, "usage": usage}:
        return topic
    topic.label, topic.usage = label, usage
    topic.save(update_fields=["label", "usage"])
    audit(actor, "announcement.topic.change", topic.pk, label, {"before": before, "usage": usage})
    return topic


@transaction.atomic
def delete_topic(actor, topic):
    """Delete a category. Posts keep everything else, and an approved policy stays approved."""
    require(actor, "categories.manage", scope=Scope())
    lock_portal()
    topic = AnnouncementTopic.objects.get(pk=topic.pk)
    target = topic.pk
    topic.delete()
    audit(actor, "announcement.topic.delete", target, topic.label)


def usable_topics(slugs, kind):
    """Those of these categories that still exist and that this kind of post may have."""
    return [t.slug for t in AnnouncementTopic.objects.filter(slug__in=slugs) if t.supports(kind)]


FIXED_AUDIENCE = "A revision cannot change the original post type or audience. Create a new post instead."


def _checked(actor, data, kind, area, keys, kept=None):
    """The checked fields of one version. A form or poll that `kept` already asks for stays allowed."""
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
    reason = data.get("mandatory_reason") or ""
    if data.get("mandatory") and (not isinstance(reason, str) or not reason.strip()):
        raise ValidationError("Say why this notification is mandatory.")
    description = data.get("description") or ""
    if not isinstance(description, str) or (description and kind != "policy"):
        raise ValidationError("Only policies have a short description.")
    description = " ".join(description.split())
    if len(description) > 140:
        raise ValidationError("Keep the short description within 140 characters.")
    topics = data.get("topics", [])
    if not isinstance(topics, list) or any(not isinstance(topic, str) for topic in topics):
        raise ValidationError("Choose categories from the list.")
    if topics and kind not in {"general", "policy"}:
        raise ValidationError("Categories are available for announcements and policies.")
    if topics:
        known = usable_topics(topics, kind)
        if set(known) != set(topics):
            raise ValidationError("Choose categories available for this type of post.")
        topics = known
    if kind == "timetable" and not area.scope.batch_id:
        raise ValidationError("A timetable notice goes to one batch.")
    links = data.get("links", [])
    validate_links(links)
    return {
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
        **post_requests.clean(actor, data, keys, bool(action_url or links), kept),
        "links": list(dict.fromkeys(links)),
        "topics": topics,
        "description": description,
        "icon": icon,
        "action_label": action_label,
        "action_url": action_url,
    }


@transaction.atomic
def write_revision(actor, data, item=None, base=None):
    """Save a new version: the first one of a new post, or the next one of `item`, which starts from `base`."""
    lock_portal()
    if item:
        item = ContentItem.objects.select_for_update().get(pk=item.pk)
        area, keys, label = item.area, item.audience_keys, item.audience_label
        if (
            data.get("audience") not in (None, keys)
            or data.get("kind", item.kind) != item.kind
            or (data.get("area") and data["area"].pk != item.area_id)
        ):
            raise ValidationError(FIXED_AUDIENCE)
    elif "audience" in data:
        chosen = audiences.plan(actor, data["kind"], data["audience"])
        area, keys, label = chosen.area, chosen.keys, chosen.label
    else:
        # Internal publishers (document imports, the demo seed) address one fixed area.
        area = data["area"]
        keys = data.get("audience_keys") or [audiences.key_for_scope(area.scope)]
        label = data.get("audience_label") or audiences.label_for_scope(area.scope)
    kind = item.kind if item else data["kind"]
    require_content(actor, "write", area, kind)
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
    if item and not base:
        base = latest_published([item.pk]).get(item.pk)
    values = _checked(actor, data, kind, area, keys, base)
    if not item:
        item = ContentItem.objects.create(
            title=data["title"], kind=kind, area=area, audience_keys=keys, audience_label=label
        )
    revision = Revision(
        item=item,
        number=(item.revisions.order_by("-number").values_list("number", flat=True).first() or 0) + 1,
        author=actor,
        base=base,
        reminder_of=reminder,
        **values,
    )
    revision.full_clean(exclude=["fingerprint", "resolved_rule"])
    revision.save()
    audit(actor, "revision.create", revision.pk, revision.summary)
    return revision


# --- correcting what is saved or published --------------------------------------------------------


def _unpublished(actor, revision):
    """A saved version nobody has received yet, locked, for someone who may write it."""
    lock_portal()
    revision = Revision.objects.select_for_update().select_related("item__area__scope").get(pk=revision.pk)
    require_content(actor, "write", revision.item.area, revision.item.kind)
    if revision.state not in UNPUBLISHED:
        raise ValidationError("This version is already published. Create a new version to change it.")
    if revision.item.kind == "timetable":
        raise ValidationError("Change the timetable in Workspace instead.")
    return revision


def new_version(actor, data, item, remove_files=(), base=None):
    """Start a correction of a published version: `base`, or the one that starts last.

    It keeps the files of that version, except the ones left out here.
    """
    from . import files

    if data.get("kind", item.kind) != item.kind:
        raise ValidationError(FIXED_AUDIENCE)
    require_content(actor, "write", item.area, item.kind)
    _not_taken_down(item)
    if base and _outdated(base):
        raise ValidationError(NEWER_BASE)
    base = base or latest_published([item.pk]).get(item.pk)
    # A published version never changes, so its files can be copied before the lock.
    copies = files.copy_files(files.kept_files(base, remove_files)) if base else []
    try:
        with transaction.atomic():
            lock_portal()
            _not_taken_down(item)
            if base and _outdated(base):
                raise ValidationError(NEWER_BASE)
            revision = write_revision(actor, data, item, base)
            files.attach_copies(actor, copies, revision)
            if base:
                # The notice of a seating plan still shows every student their own seat.
                revision.documents.set(base.documents.all())
    except Exception:
        files.discard(copies)
        raise
    return revision


NEWER_BASE = (
    "A newer version of this post was published after you opened it. Copy your text, open the post "
    "again and start from the newer version."
)


def _outdated(base):
    """Whether this version is dropped, or another one has taken its place already."""
    base.refresh_from_db(fields=["state"])
    if base.state != "published":
        return True
    now = timezone.now()
    return base.effective_at <= now and operative(base.item, now).pk != base.pk


def _not_taken_down(item):
    item.refresh_from_db(fields=["withdrawn"])
    if item.withdrawn:
        raise ValidationError("This post is taken down. Put it back before you change it.")


CHANGED = "Somebody changed this after you opened it. Load the page again and check it."


@transaction.atomic
def edit_draft(actor, revision, data, remove_files=(), seen=None):
    """Change a saved draft. A policy that was reviewed or approved has to go through both again.

    Whoever changed it last becomes its author, so that person cannot approve their own text.
    `seen` is the draft that the text was written over, which somebody may have changed since.
    """
    from . import files

    revision = _unpublished(actor, revision)
    if seen is not None and seen != version(revision):
        raise ValidationError(
            "Somebody else changed this draft after you opened it. Copy your text, open the draft again "
            "and add your changes there."
        )
    item, before = revision.item, revision.state
    if data.get("kind", item.kind) != item.kind:
        raise ValidationError(FIXED_AUDIENCE)
    first = not item.revisions.exclude(pk=revision.pk).exists()
    area, keys, label = item.area, item.audience_keys, item.audience_label
    wanted = data.get("audience")
    if wanted is not None and (not isinstance(wanted, list) or wanted != keys):
        chosen = audiences.plan(actor, item.kind, wanted)
        if sorted(chosen.keys) != sorted(keys):
            if revision.reminder_of_id:
                raise ValidationError("A reminder goes to the same students as the post it is about.")
            if not first:
                raise ValidationError(FIXED_AUDIENCE)
            area, keys, label = chosen.area, chosen.keys, chosen.label
            require_content(actor, "write", area, item.kind)
    kept = revision if keys == item.audience_keys else None
    for field, value in _checked(actor, data, item.kind, area, keys, kept).items():
        setattr(revision, field, value)
    if first:
        item.title, item.area, item.audience_keys, item.audience_label = revision.title, area, keys, label
        item.save()
    author, revision.author, revision.state = revision.author_id, actor, "draft"
    revision.full_clean(exclude=["fingerprint", "resolved_rule"])
    revision.save()
    attached = {str(upload.pk): upload for upload in revision.attachments.all()}
    for pk in remove_files:
        if pk in attached:
            files.remove(actor, attached[pk])
    audit(actor, "revision.edit", revision.pk, revision.summary, {"state": before, "author": author})
    return revision


@transaction.atomic
def delete_draft(actor, revision):
    """Delete a version that was never published, and the post itself if it has no other version."""
    from . import files

    revision = _unpublished(actor, revision)
    item, target = revision.item, revision.pk
    details = {"item": item.pk, "number": revision.number, "title": revision.title}
    for upload in revision.attachments.all():
        files.detach(actor, upload)
    revision.approval_set.all().delete()
    revision.delete()
    if not item.revisions.exists():
        item.delete()
    audit(actor, "revision.delete", target, "", details)


def from_document(items):
    """The posts among these that a seating plan or timetable wrote which still counts."""
    return set(
        ContentItem.objects.filter(pk__in=items, revisions__documents__status="published").values_list(
            "pk", flat=True
        )
    )


def _published_item(actor, item):
    lock_portal()
    item = ContentItem.objects.select_for_update().select_related("area__scope").get(pk=item.pk)
    require_content(actor, "publish", item.area, item.kind)
    if item.kind == "timetable":
        raise ValidationError("Take down the timetable in Workspace instead.")
    if not item.revisions.filter(state="published").exists():
        raise ValidationError("This post was never published. Delete the draft instead.")
    return item


@transaction.atomic
def take_down(actor, item, reason):
    """Hide a published post from everyone. Nobody is told, and what is not sent yet waits."""
    item = _published_item(actor, item)
    if from_document([item.pk]):
        raise ValidationError(
            "This notice belongs to a seating plan, and its seats would stay. Take down the plan instead."
        )
    if item.withdrawn:
        raise ValidationError("This post is already taken down.")
    reason = clean_reason(reason)
    item.withdrawn = True
    item.save(update_fields=["withdrawn"])
    audit(actor, "post.take_down", item.pk, reason)


@transaction.atomic
def put_back(actor, item):
    """Show a post again to the students who had it. Only messages that never went out are sent."""
    item = _published_item(actor, item)
    if not item.withdrawn:
        raise ValidationError("This post is not taken down.")
    current = operative(item)
    if current and current.documents.filter(status="withdrawn").exists():
        raise ValidationError("The seating plan of this notice is taken down. Upload the plan again instead.")
    if current and current.documents.filter(kind="seating", replacements__status="published").exists():
        raise ValidationError("A newer version of this seating plan has a notice of its own.")
    if item.holiday:
        holiday = Holiday.objects.filter(post=item).first()
        if holiday is None:
            raise ValidationError(
                "The holiday this announcement is about was removed. Write a new announcement instead."
            )
        if holiday.facts != item.holiday:
            raise ValidationError(
                "The holiday this announcement is about has another name or other days now. "
                "Write a new announcement instead."
            )
    item.withdrawn = False
    item.save(update_fields=["withdrawn"])
    audit(actor, "post.put_back", item.pk)


def latest_published(items):
    """The published version of each post that starts last, also when it has not started yet."""
    return {
        revision.item_id: revision
        for revision in Revision.objects.filter(item__in=items, state="published")
        .order_by("item_id", "-effective_at", "-number")
        .distinct("item_id")
        .select_related("item")
        .prefetch_related("attachments")
    }


def saved_at(revisions):
    """When each version was last saved, from the activity log."""
    saves = Audit.objects.filter(
        action__in=["revision.create", "revision.edit"], target__in=[str(r.pk) for r in revisions]
    )
    return {int(target): at for target, at in saves.order_by("at").values_list("target", "at")}


def _asked_of_students(revision):
    return (
        revision.acknowledgement,
        revision.question,
        revision.options,
        revision.form_id,
        revision.poll_id,
        revision.open_link,
        revision.open_file,
    )


def _digests(revision):
    return sorted(upload.digest for upload in revision.attachments.all())


def _not_included(drafts, versions, now):
    """For each draft the published version that counts last among those whose changes it may lack.

    Those are the versions published after the draft was started, and those that were planned then and
    take the place of the version it started from before the draft starts itself.
    """
    by_id = {r.pk: r for r in versions}
    made = Audit.objects.filter(action="revision.create", target__in=[str(r.pk) for r in drafts])
    started = {int(target): at for target, at in made.values_list("target", "at")}
    sent = Audit.objects.filter(action="revision.publish", target__in=[str(r.pk) for r in versions])
    published = {int(target): at for target, at in sent.values_list("target", "at")}
    found = {}
    for draft in drafts:
        base, starts = by_id.get(draft.base_id), max(now, draft.effective_at or now)

        def lacks(r):
            if draft.pk in started and r.pk in published and published[r.pk] > started[draft.pk]:
                return True
            return base is not None and place(r) > place(base) and r.effective_at <= starts

        if later := [r for r in versions if r.item_id == draft.item_id and lacks(r)]:
            found[draft.pk] = max(later, key=place)
    return found


def _why_not_quietly(revision, last, current, now):
    """Why this version cannot take the place of the published one unnoticed. Empty when it can."""
    if revision.item.kind == "policy":
        return "students are always told about a changed policy"
    if revision.number < last.number:
        return "a newer version is already published"
    if last.effective_at > now and current:
        return "another version is already published and starts later"
    if revision.deadline != last.deadline:
        return "the deadline changed"
    if max(revision.effective_at or now, now) != max(last.effective_at, now):
        return "the start time changed"
    if revision.mandatory != last.mandatory:
        return "the mandatory setting changed"
    if _asked_of_students(revision) != _asked_of_students(last):
        return "students are asked to do something else"
    if revision.open_link and post_requests.link(revision) != post_requests.link(last):
        return "the link that students open changed"
    if revision.open_file and _digests(revision) != _digests(last):
        return "the file that students open changed"
    return ""


def corrections(revisions):
    """What publishing each unpublished version of an already published post would mean.

    `students` is how many have the version that counts now, or that starts later while `begun` is false.
    For the notice of a seating plan it is everybody who would be told.
    `problem` says why it cannot be replaced without telling them. `waiting` are the versions that would
    start after this one and take its place, and `newer` has changes that this draft may lack.
    """
    now, drafts = timezone.now(), [r for r in revisions if r.state in UNPUBLISHED]
    last = latest_published({r.item_id for r in drafts})
    current = operative_revisions(list(last), now)
    students = dict(
        Recipient.objects.filter(revision__in=[*{**last, **current}.values()])
        .values_list("revision")
        .annotate(count=Count("pk"))
        .order_by()
    )
    versions = list(
        Revision.objects.filter(item__in=last, state="published").defer("body").order_by("effective_at")
    )
    newer = _not_included(drafts, versions, now)
    plans = ContentItem.objects.filter(pk__in=last, revisions__documents__kind="seating").distinct()
    seated = {item.pk: len(_plan_students(item)) for item in plans}
    return {
        r.pk: {
            "students": seated.get(r.item_id, students.get(current.get(r.item_id, last[r.item_id]).pk, 0)),
            "begun": r.item_id in current,
            "problem": _why_not_quietly(r, last[r.item_id], r.item_id in current, now),
            "waiting": [v for v in versions if v.item_id == r.item_id and _starts_later(v, r, now)],
            "newer": newer.get(r.pk),
        }
        for r in drafts
        if r.item_id in last
    }


def _starts_later(version, draft, now):
    """Whether this published version waits, and would take the place of the draft when it starts."""
    return version.effective_at > max(now, draft.effective_at or now)


def _never_shown(revision, now):
    """Whether students would keep seeing another version, however long they wait for this one."""
    others = revision.item.revisions.filter(
        state="published", effective_at__lte=max(now, revision.effective_at)
    )
    return others.filter(after(revision)).exists()


def _drop(revision):
    """Take back a published version that has not started. Nobody has seen it, so nobody keeps it."""
    Outbox.objects.filter(recipient__revision=revision).delete()
    revision.recipients.all().delete()
    revision.state = "dropped"
    revision.save(update_fields=["state"])


def _settle(revision, choice, now):
    """Decide what happens to the published versions that have not started. Returns those dropped.

    One with the same start can never count any more. One that starts later would take the place of
    this version, so staff have to choose between dropping it and keeping it planned.
    """
    waiting = list(revision.item.revisions.filter(state="published", effective_at__gt=now))
    dropped = [r for r in waiting if r.effective_at == revision.effective_at]
    later = [r for r in waiting if _starts_later(r, revision, now)]
    if later and choice not in ("drop", "keep"):
        raise ValidationError(
            "Another version of this post is planned to start later and would then take the place of this "
            "one. Load the page again and choose whether it stays planned."
        )
    if choice == "drop":
        dropped += later
    for old in dropped:
        _drop(old)
    return [old.pk for old in dropped]


def _take_over(revision, last):
    """Put a corrected version in the place of the published one.

    The students move to it with everything they did: what they opened, confirmed and answered, their
    reminders, and the messages that are still waiting to go out. Its dates stay the same too.
    """
    revision.published_at, revision.effective_at = last.published_at, last.effective_at
    revision.resolved_rule = last.resolved_rule
    last.recipients.update(revision=revision)
    last.reminders.update(revision=revision)
    GuestViewDaily.objects.filter(revision=last).update(revision=revision)


def show_again(actor, earlier, last):
    """Put the words of an earlier version back in the place of the last one, without telling anybody."""
    revision = Revision(
        item=earlier.item,
        number=last.item.revisions.order_by("-number").values_list("number", flat=True).first() + 1,
        author=actor,
        title=earlier.title,
        body=earlier.body,
        summary=earlier.summary,
        announce=earlier.announce,
        state="published",
    )
    revision.save()
    _take_over(revision, last)
    revision.fingerprint = fingerprint(revision)
    revision.save()
    waiting = Outbox.objects.filter(status__in=["queued", "retry"])
    # Who never got a message about the earlier version still gets this one.
    untold = waiting.filter(recipient__revision__item=revision.item).exclude(recipient__revision=revision)
    waiting.filter(recipient__revision=revision).exclude(
        recipient__user__in=untold.values("recipient__user")
    ).update(status="skipped", error="The timetable was taken down before this was sent.")
    audit(actor, "revision.publish", revision.pk, details={"quiet": True, "replaces": last.pk})
    return revision


@transaction.atomic
def transition(actor, revision, action, targets=None, tell=True, seen=None, waiting=None, overwrite=False):
    """Move a revision through review and publication.

    `targets` maps user ids to batch ids. It replaces the area audience for publications that reach
    named students only, such as an exam seating plan; the area still decides who may publish.
    Without `tell`, a corrected version replaces the published one without a message.
    `seen` is the version on the actor's screen, which somebody may have changed since.
    `waiting` is what happens to versions that are planned to start after this one: "drop" or "keep".
    `overwrite` publishes a draft although another version was published after it was started.
    """
    lock_portal()
    revision = Revision.objects.select_for_update().select_related("item__area__category").get(pk=revision.pk)
    require_content(actor, action, revision.item.area, revision.item.kind)
    if action == "publish" and revision.state == "published":
        return revision
    if seen is not None and seen != version(revision):
        raise ValidationError(CHANGED)
    if revision.item.withdrawn and revision.item.kind != "timetable":
        raise ValidationError("This post is taken down. Put it back before you publish a new version.")
    details = {}
    if action == "review":
        if revision.state != "draft":
            raise ValidationError("Only a draft can enter review.")
        post_requests.check_ready(revision)
        revision.state = "review"
    elif action == "approve":
        if revision.state != "review":
            raise ValidationError("Review the revision before approval.")
        if actor.pk in contributors([revision])[revision.pk]:
            raise ValidationError(
                "Authors cannot approve their own revision, including administrators. "
                "Whoever changed its text or files is an author too."
            )
        if revision.attachments.exclude(scan="clean").exists():
            raise ValidationError("All attachments must pass the configured scanner before approval.")
        revision.fingerprint = fingerprint(revision)
        Approval.objects.create(revision=revision, approver=actor, fingerprint=revision.fingerprint)
        revision.state = "approved"
    else:
        from .files import publish_files, RELEASABLE_SCANS

        if revision.state not in UNPUBLISHED:
            raise ValidationError("Another version took the place of this one before it started.")
        if revision.item.kind == "policy" and (
            revision.state != "approved"
            or not revision.approval_set.filter(fingerprint=fingerprint(revision)).exists()
        ):
            raise ValidationError("Publish only an approved exact policy revision.")
        if revision.reminder_of_id and revision.reminder_of.withdrawn:
            raise ValidationError(
                "The post this reminder is about is taken down. Put it back first, or delete the reminder."
            )
        published, now = revision.item.revisions.filter(state="published"), timezone.now()
        if not overwrite and _not_included([revision], published, now):
            raise ValidationError(
                "This draft was not started from the newest version of this post, so it may lack its "
                "changes. Load the page again and compare them."
            )
        # Nobody chose a start, so it starts now and not when the draft was saved.
        revision.effective_at = revision.effective_at or now
        accepted_scans = RELEASABLE_SCANS if revision.item.kind == "general" else ("clean",)
        if revision.attachments.exclude(scan__in=accepted_scans).exists():
            raise ValidationError(
                "Attachments must pass scanning or have an authorized announcement override."
            )
        rule = notification_rule(revision.item.area.category)
        if revision.mandatory and rule != "forced":
            require(actor, "notification.mandatory", revision.item.area)
            if not revision.mandatory_reason.strip():
                raise ValidationError("A mandatory override needs a reason.")
        revision.announce = revision.item.kind in ("general", *NOTICE_KINDS)
        if tell:
            post_requests.check_ready(revision)
            if targets is None and revision.item.kind != "timetable":
                alone = not revision.item.revisions.exclude(pk=revision.pk).exists()
                audiences.check_current(revision.item.audience_keys, changeable=alone)
            if _never_shown(revision, now):
                raise ValidationError(
                    "Students would keep seeing another version of this post, which started later. "
                    "Start a new version from that one, and delete this draft."
                )
            # A new seating plan or timetable makes every planned text about the old one wrong.
            dropped = _settle(revision, "drop" if targets is not None else waiting, now)
            if dropped:
                details = {"dropped": dropped}
            revision.resolved_rule, revision.published_at = rule, now
            send_out(revision, _plan_students(revision.item) if targets is None else targets)
        else:
            correction = corrections([revision]).get(revision.pk)
            if not correction:
                raise ValidationError("Nobody has this post yet, so students are told about it.")
            if correction["problem"]:
                raise ValidationError(f"This cannot be fixed quietly, because {correction['problem']}.")
            last = latest_published([revision.item_id])[revision.item_id]
            _take_over(revision, last)
            if last.effective_at > now:
                _drop(last)
            details = {"quiet": True, "replaces": last.pk}
        revision.state, revision.fingerprint = "published", fingerprint(revision)
        publish_files(revision)
        if revision.item.kind == "general":
            queue_scan_alerts(revision, actor)
    revision.save()
    audit(actor, f"revision.{action}", revision.pk, details=details)
    return revision


def _plan_students(item):
    """Whom the notice of a seating plan reaches, by account with their batch. None for any other post.

    These are the students with a seat in the plan that counts now, and those who got the notice before.
    """
    from . import documents

    plan = documents.plan_of(item) if item.kind == "exam" else None
    if plan is None:
        return None
    seated = Seat.objects.filter(document=plan, document__status="published").values("student")
    told = Recipient.objects.filter(revision__item=item).values("user")
    students = dict(
        Student.objects.filter(Q(pk__in=seated) | Q(user__in=told), user__is_active=True).values_list(
            "pk", "user"
        )
    )
    batches = documents.current_batches(list(students), timezone.now())
    return {user: batches.get(pk) for pk, user in students.items()}


def send_out(revision, targets):
    """Give a version its students, and queue the emails and device notifications."""
    category = revision.item.area.category
    mandatory_delivery = revision.mandatory or revision.resolved_rule == "forced"
    targets = audiences.recipients(revision.item.audience_keys) if targets is None else targets
    chosen = (
        {}
        if mandatory_delivery
        else {p.user_id: p for p in Preference.objects.filter(category=category, user__in=targets)}
    )
    recipients = Recipient.objects.bulk_create(
        [
            Recipient(
                revision=revision,
                user_id=user_id,
                batch_id=batch_id,
                inbox=user_id not in chosen or chosen[user_id].inbox,
            )
            for user_id, batch_id in targets.items()
        ],
        batch_size=1000,
    )
    Outbox.objects.bulk_create(
        [Outbox(recipient=r) for r in recipients if r.user_id not in chosen or chosen[r.user_id].email],
        batch_size=1000,
    )
    phones.queue(recipients, "publication")


def unreached(revision):
    """Whether a post that shows now went to no inbox because no academic year covers today."""
    today = audiences.today()
    return (
        Revision.objects.filter(pk=revision.pk, state="published", effective_at__lte=timezone.now()).exists()
        and not revision.recipients.exists()
        and not AcademicPeriod.objects.filter(starts__lte=today, ends__gte=today).exists()
    )


def follow_choices(user):
    """Give the posts planned for later what this person chose since those were published.

    A post that has started stays as it was sent. The delivery command leaves out what they turned off.
    """
    waiting = Recipient.objects.filter(
        user=user, revision__state="published", revision__effective_at__gt=timezone.now()
    ).select_related("revision__item__area")
    chosen = {p.category_id: p for p in Preference.objects.filter(user=user)}
    changed, emails = [], []
    for recipient in waiting:
        revision = recipient.revision
        choice = chosen.get(revision.item.area.category_id)
        if choice and not (revision.mandatory or revision.resolved_rule == "forced"):
            if recipient.inbox != choice.inbox:
                recipient.inbox = choice.inbox
                changed.append(recipient)
            if choice.email:
                emails.append(Outbox(recipient=recipient))
    Recipient.objects.bulk_update(changed, ["inbox"])
    Outbox.objects.bulk_create(emails, ignore_conflicts=True)
    phones.queue(list(waiting), "publication", again=True)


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
        f"Published by: {person(alert.published_by)} on {when(alert.queued_at)}",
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
