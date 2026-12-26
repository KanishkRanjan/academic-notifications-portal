"""Questions, choices and answers of forms and polls."""

import json
import uuid
from datetime import timedelta

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from portal.models import FormVersion, Poll, SubmissionRevision
from test_reports import ReportData


@override_settings(DEBUG=True)
class FormTests(ReportData, TestCase):
    def send(self, user, route, data):
        client = Client()
        client.force_login(user)
        response = client.post(f"/api/{route}", data, content_type="application/json")
        return response.status_code, response.json()

    def save(self, fields, **extra):
        return self.send(
            self.owner,
            "forms",
            {
                "title": "Choices",
                "schema": {"fields": fields},
                "audience": [f"batch:{self.a.pk}"],
                "deadline": (timezone.now() + timedelta(days=5)).isoformat(),
                **extra,
            },
        )

    def publish(self, fields):
        status, saved = self.save(fields)
        self.assertEqual(status, 201, saved)
        self.assertEqual(self.send(self.owner, f"forms/{saved['version_id']}/publish", {})[0], 200)
        return FormVersion.objects.get(pk=saved["version_id"])

    def test_choices_are_saved_the_way_a_browser_sends_them(self):
        options = ["CSE ", "", "Mechanical  Engineering", " IT", "  "]
        version = self.publish(
            [{"id": "d", "type": "select", "label": " Branch ", "required": True, "options": options}]
        )
        field = version.schema["fields"][0]
        self.assertEqual(field["label"], "Branch")
        self.assertEqual(field["options"], ["CSE", "Mechanical Engineering", "IT"])
        for name, choice in zip(("a1", "a2", "a3"), field["options"], strict=True):
            status, body = self.send(
                self.people[name], f"forms/{version.pk}/submit", {"answers": {"d": choice}}
            )
            self.assertEqual(status, 200, body)

    def test_a_refusal_names_the_question_and_what_is_wrong(self):
        one = {"id": "a", "type": "text", "label": "Name"}
        pick = {"id": "b", "type": "radio", "label": "Coming?"}
        for fields, extra, words in [
            ([one, {**pick, "label": " "}], {}, "Question 2 has no name."),
            ([{**one, "label": "x" * 201}], {}, "The name of question 1 is longer than 200 characters."),
            ([{**pick, "options": ["Yes", "x" * 201]}], {}, "An option of “Coming?” is longer than 200"),
            ([{**pick, "options": ["Yes", " "]}], {}, "“Coming?” needs 2 to 30 different options."),
            ([{**pick, "options": ["Yes", 5]}], {}, "“Coming?” needs 2 to 30 different options."),
            ([one], {"description": "x" * 501}, "in 500 characters at most"),
            ([one], {"description": 5}, "in 500 characters at most"),
        ]:
            with self.subTest(words):
                status, body = self.save(fields, **extra)
                self.assertEqual(status, 400)
                self.assertIn(words, json.dumps(body, ensure_ascii=False))
        status, saved = self.save([one], description="   ")
        self.assertEqual(status, 201)
        self.assertEqual(FormVersion.objects.get(pk=saved["version_id"]).description, "")

        version = self.publish(
            [{"id": "t", "type": "textarea", "label": "Essay"}, {"id": "n", "type": "number", "label": "Fee"}]
        )
        for answers, words in [
            ({"t": "x" * 10001}, "Essay: write 10,000 characters at most."),
            ({"n": 10**16}, "Fee: this number is too large."),
            ({"n": True}, "Invalid answer for Fee."),
            ({"t": 5}, "Invalid answer for Essay."),
        ]:
            with self.subTest(words):
                status, body = self.send(
                    self.people["a1"], f"forms/{version.pk}/submit", {"answers": answers}
                )
                self.assertEqual(status, 400)
                self.assertIn(words, json.dumps(body, ensure_ascii=False))

    def test_the_same_answers_sent_again_give_the_receipt_and_others_are_refused(self):
        version = self.publish([{"id": "t", "type": "text", "label": "Name"}])
        route, student = f"forms/{version.pk}/submit", self.people["a1"]

        def send(words):
            return self.send(student, route, {"answers": {"t": words}, "seen": ""})

        first = send("Asha")
        self.assertEqual(first[0], 200)
        self.assertEqual(send("Asha"), first)
        status, body = send("Ravi")
        self.assertEqual(status, 400)
        self.assertIn("does not allow changes", str(body))
        # What is saved stays saved, also when the form closed before the second try.
        FormVersion.objects.filter(pk=version.pk).update(deadline=timezone.now())
        self.assertEqual(send("Asha"), first)
        self.assertEqual(send("Ravi")[0], 400)
        self.assertEqual(self.send(self.people["a2"], route, {"answers": {"t": "Asha"}})[0], 400)
        self.assertEqual(SubmissionRevision.objects.filter(submission__version=version).count(), 1)

    def open_poll(self, options):
        return self.send(
            self.owner,
            "polls",
            {
                "title": "Trip",
                "options": options,
                "mode": "anonymous",
                "audience": [f"batch:{self.a.pk}"],
                "deadline": (timezone.now() + timedelta(days=5)).isoformat(),
                "operation": str(uuid.uuid4()),
            },
        )

    def test_an_option_of_a_poll_can_be_too_long(self):
        status, body = self.open_poll(["Goa", "x" * 201])
        self.assertEqual(status, 400)
        self.assertIn("An option is longer than 200 characters.", json.dumps(body))

    def test_a_poll_says_whether_it_was_over_when_it_was_read(self):
        pk = self.open_poll(["Goa", "Manali"])[1]["id"]
        client = Client()
        client.force_login(self.people["a1"])
        for over in (False, True):
            if over:
                Poll.objects.filter(pk=pk).update(deadline=timezone.now())
            row = next(p for p in client.get("/api/polls").json() if p["id"] == pk)
            self.assertIs(row["closed"], over)
