"""Create data for the isolated deployment rehearsal."""

import json
from datetime import timedelta
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from portal import files, forms, publishing
from portal.models import Area, Form, FormVersion

owner = User.objects.get(username="owner")
# Students sign in with Google only, so the gateway login check uses a management account.
owner.set_password("rehearsal-owner-only-password")
owner.save(update_fields=["password"])
student = User.objects.get(username="student")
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
    schema={"fields": [{"id": "document", "label": "Document", "type": "upload", "required": True}]},
)
version.audience.add(student)
public = files.store(owner, SimpleUploadedFile("public.pdf", b"%PDF-1.4 public rehearsal"), revision=post)
private = files.store(
    student, SimpleUploadedFile("private.pdf", b"%PDF-1.4 private rehearsal"), form_version=version
)
# Restore and authorization fixture only. Real antivirus coverage runs separately.
for upload in (public, private):
    upload.scan = "clean"
    upload.save(update_fields=["scan"])
publishing.transition(owner, post, "publish")
receipt = forms.submit(student, version, {"document": str(private.pk)})
print(
    json.dumps(
        {
            "public": str(public.pk),
            "private": str(private.pk),
            "receipt": str(receipt.pk),
            "version": version.pk,
        }
    )
)
