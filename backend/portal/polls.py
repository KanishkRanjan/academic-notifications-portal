from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from .access import lock_portal
from .models import Participation, IdentifiedAnswer, AnonymousAnswer


@transaction.atomic
def vote(user, poll, choice):
    lock_portal()
    if not poll.opened or poll.deadline <= timezone.now() or not poll.audience.filter(pk=user.pk).exists():
        raise ValidationError("Poll closed or you are outside its audience.")
    if type(choice) is not int or not 0 <= choice < len(poll.options):
        raise ValidationError("Choose one available option.")
    if Participation.objects.filter(poll=poll, user=user).exists():
        raise ValidationError("You have already voted.")
    participation = Participation.objects.create(poll=poll, user=user)
    if poll.mode == "identified":
        IdentifiedAnswer.objects.create(participation=participation, choice=choice)
    else:
        AnonymousAnswer.objects.create(poll=poll, choice=choice)


def aggregate(poll):
    count = Participation.objects.filter(poll=poll).count()
    if poll.mode == "anonymous" and count < poll.threshold:
        return {"total": count, "suppressed": True, "counts": []}
    query = (
        AnonymousAnswer.objects.filter(poll=poll)
        if poll.mode == "anonymous"
        else IdentifiedAnswer.objects.filter(participation__poll=poll)
    )
    values = dict(query.values("choice").annotate(n=Count("pk")).values_list("choice", "n"))
    return {
        "total": count,
        "suppressed": False,
        "counts": [values.get(i, 0) for i in range(len(poll.options))],
    }
