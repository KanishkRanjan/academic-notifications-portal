"""Create data for the isolated deployment rehearsal."""

import json
from datetime import timedelta
from django.contrib.auth.models import User
from django.utils import timezone
from portal import forms, publishing
from portal.models import Area, Form, FormVersion

owner = User.objects.get(username="owner")
# Students sign in with Google only, so the gateway login check uses a management account.
owner.set_password("rehearsal-owner-only-password")
owner.save(update_fields=["password"])
student = User.objects.get(username="student")
area = Area.objects.get(name="General", scope_id=1)
post = publishing.write_revision(
    owner,
    dict(area=area, kind="general", title="Restore rehearsal", body="Synthetic content", summary="Test"),
)
form = Form.objects.create(
    title="Restore rehearsal",
    area=area,
    author=owner,
    audience_keys=["college"],
    audience_label="All students",
)
version = FormVersion.objects.create(
    form=form,
    number=1,
    title=form.title,
    deadline=timezone.now() + timedelta(days=1),
    published=True,
    schema={"fields": [{"id": "response", "label": "Response", "type": "text", "required": True}]},
)
version.audience.add(student)
publishing.transition(owner, post, "publish")
receipt = forms.submit(student, version, {"response": "Synthetic rehearsal response"})
print(json.dumps({"receipt": str(receipt.pk), "version": version.pk}))
