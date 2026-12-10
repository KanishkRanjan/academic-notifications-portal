"""Create data for the isolated deployment rehearsal."""

import json
from datetime import timedelta
from django.contrib.auth.models import User
from django.utils import timezone
from portal import forms, publishing
from portal.models import Area, Form, FormVersion

owner = User.objects.get(username="owner")
student = User.objects.get(username="student")
student.set_password("rehearsal-student-only-password")
student.save(update_fields=["password"])
area = Area.objects.get(name="General")
post = publishing.write_revision(
    owner,
    dict(area=area, kind="general", title="Restore rehearsal", body="Synthetic content", summary="Test"),
)
form = Form.objects.create(title="Restore rehearsal", area=area, author=owner)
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
print(json.dumps({"receipt": str(receipt.pk)}))
