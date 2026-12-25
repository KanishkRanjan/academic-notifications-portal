"""Discord-style roles: permission catalogue, owner-only Administrator, delegated controls and the faster resolver."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import access
from portal.models import Area, Assignment, Audit, Overwrite, Role, Scope


def reference_resolve(user, area):
    """The resolver as written before batching: one query set per call. Used to prove equal results."""
    if not user.is_active or access.is_student(user):
        return set()
    assignments = list(access.active_assignments(user))
    if access.is_owner(user) or access.is_administrator(assignments):
        return set(access.CAPABILITIES)
    assignments = [a for a in assignments if access.contains(a.scope, area.scope)]
    permissions = set()
    for assignment in assignments:
        allowed = set(assignment.role.capabilities)
        permissions |= allowed if access.global_scope(assignment.scope) else allowed - access.GLOBAL_ONLY
    now = timezone.now()
    query = (
        Overwrite.objects.filter(category=area.category, area=None)
        if area.synced
        else Overwrite.objects.filter(area=area, category=None)
    )
    overwrites = [
        o for o in query if (o.expires is None or o.expires > now) and access.contains(o.scope, area.scope)
    ]
    role_ids = {a.role_id for a in assignments}
    for group in (
        [o for o in overwrites if o.role_id is None and o.member_id is None],
        [o for o in overwrites if o.role_id in role_ids],
        [o for o in overwrites if o.member_id == user.pk],
    ):
        denies = set().union(*(set(o.denies) for o in group)) - access.GLOBAL_ONLY
        allows = set().union(*(set(o.allows) for o in group)) - access.GLOBAL_ONLY
        permissions = (permissions - denies) | allows
    return permissions


@override_settings(DEBUG=True)
class RoleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", no_credentials=True, verbosity=0)

    def setUp(self):
        self.owner = User.objects.get(username="owner")
        self.publisher = User.objects.get(username="publisher")
        self.college = Scope.objects.get(pk=1)
        self.area = Area.objects.select_related("scope", "category").filter(scope=self.college).first()
        self.batch_scope = Scope.objects.filter(batch__isnull=False).first()

    def person(self, username, capabilities, scope=None, rank=1):
        user = User.objects.create_user(username=username, email=f"{username}@example.invalid")
        role = Role.objects.create(name=f"{username} role", rank=rank, capabilities=capabilities)
        Assignment.objects.create(
            user=user, role=role, scope=scope or self.college, assigned_by=self.owner, reason="Synthetic"
        )
        return user, role

    def client_for(self, user):
        client = Client()
        client.force_login(user)
        return client

    def post(self, user, route, data):
        return self.client_for(user).post("/api/" + route, data, content_type="application/json")

    def test_catalogue_covers_every_checked_permission_with_labels(self):
        keys = [entry["key"] for entry in access.CATALOGUE]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(entry["label"] and entry["description"] for entry in access.CATALOGUE))
        for key in ("categories.manage", "audit.read", "accounts.domains", "overwrites.sync"):
            self.assertIn(key, access.GLOBAL_ONLY)
        self.assertNotIn("announcement.topics.manage", access.CAPABILITIES)
        self.assertEqual(access.OWNER_ONLY, {"administrator"})

    def test_batched_resolver_matches_reference_for_every_area(self):
        manager, role = self.person("area.manager", ["content.write", "content.publish", "poll.manage"])
        scoped, _ = self.person("batch.manager", ["content.write", "roles.manage"], self.batch_scope)
        category = self.area.category
        Overwrite.objects.create(category=category, scope=self.college, denies=["content.publish"])
        Overwrite.objects.create(category=category, scope=self.college, role=role, allows=["content.publish"])
        Overwrite.objects.create(
            category=category, scope=self.college, member=manager, denies=["poll.manage"]
        )
        Overwrite.objects.create(
            category=category,
            scope=self.college,
            member=manager,
            allows=["form.manage"],
            expires=timezone.now() - timedelta(days=1),
        )
        independent = Area.objects.create(
            name="Independent", scope=self.batch_scope, category=category, synced=False
        )
        Overwrite.objects.create(
            area=independent, scope=independent.scope, role=role, denies=["content.write"]
        )
        areas = list(Area.objects.select_related("scope__batch", "category"))
        for user in (manager, scoped, self.publisher, self.owner, User.objects.get(username="student")):
            batched = access.resolve_areas(user, areas)
            for area in areas:
                self.assertEqual(
                    set(batched[area.pk]["permissions"]), reference_resolve(user, area), (user, area)
                )

    def test_role_save_cost_does_not_grow_with_every_area(self):
        manager, _ = self.person("rank.manager", sorted(access.CAPABILITIES - access.OWNER_ONLY), rank=50)
        low = Role.objects.create(name="Low", rank=5, capabilities=["content.write"])
        for index in range(5):
            holder = User.objects.create_user(username=f"holder{index}", email=f"h{index}@example.invalid")
            Assignment.objects.create(
                user=holder, role=low, scope=self.college, assigned_by=self.owner, reason="Synthetic"
            )
        data = {
            "name": "Low",
            "rank": 5,
            "capabilities": ["content.write", "content.publish"],
            "reason": "Grow",
        }
        with CaptureQueriesContext(connection) as queries:
            access.save_role(manager, data, low.pk)
        self.assertLess(len(queries), 60, "Role save should share one resolver across areas and holders")

    def test_new_college_wide_permissions_unlock_only_their_feature(self):
        auditor, _ = self.person("auditor", ["audit.read"])
        batch_auditor, _ = self.person("batch.auditor", ["audit.read", "accounts.domains"], self.batch_scope)
        self.assertEqual(self.client_for(auditor).get("/api/audit").status_code, 200)
        self.assertEqual(self.client_for(auditor).get("/api/account-domains").status_code, 403)
        self.assertEqual(self.client_for(batch_auditor).get("/api/audit").status_code, 403)
        self.assertEqual(self.client_for(batch_auditor).get("/api/account-domains").status_code, 403)

        domains, _ = self.person("domains.manager", ["accounts.domains"])
        current = self.client_for(domains).get("/api/account-domains").json()
        response = self.post(
            domains,
            "account-domains",
            {**current, "management_domains": ["newtonschool.co"], "reason": "Drop owner's domain"},
        )
        self.assertEqual(response.status_code, 400)
        response = self.post(
            domains,
            "account-domains",
            {**current, "student_domains": ["example.edu", "example.invalid"], "reason": "Narrow students"},
        )
        self.assertEqual(response.status_code, 200)
        entry = Audit.objects.filter(action="accounts.domains").latest("pk")
        self.assertIn("adypu.edu.in", entry.details["before"]["student_domains"])

    def test_the_activity_log_goes_back_to_its_first_entry(self):
        auditor, _ = self.person("log.reader", ["audit.read"])
        Audit.objects.bulk_create(
            Audit(actor=self.owner, action="synthetic", target=str(n)) for n in range(450)
        )
        client, seen, route = self.client_for(auditor), [], "/api/audit"
        while True:
            page = client.get(route).json()
            seen += [row["id"] for row in page["rows"]]
            if not page["more"]:
                break
            self.assertEqual(len(page["rows"]), 200)
            route = f"/api/audit?before={seen[-1]}"
        self.assertEqual(seen, list(Audit.objects.order_by("-pk").values_list("pk", flat=True)))
        for bad in ("", "x", "-1", "1.5", "²", "9" * 30):
            self.assertEqual(client.get("/api/audit", {"before": bad}).status_code, 400, bad)

    def test_baseline_and_sync_permissions_replace_owner_only_checks(self):
        manager, _ = self.person("override.manager", ["overwrites.manage", "content.write"])
        baseline = {"area_id": self.area.pk, "allows": [], "denies": ["content.write"], "reason": "Baseline"}
        self.assertEqual(self.post(manager, "overwrites", baseline).status_code, 403)
        sync = {"area_id": self.area.pk, "synced": False, "reason": "Independent"}
        self.assertEqual(self.post(manager, "area-sync", sync).status_code, 403)

        trusted, _ = self.person(
            "baseline.manager",
            ["overwrites.manage", "overwrites.baseline", "overwrites.sync", "content.write"],
        )
        self.assertEqual(self.post(trusted, "overwrites", baseline).status_code, 200)
        self.assertEqual(self.post(trusted, "area-sync", sync).status_code, 200)
        self.area.refresh_from_db()
        self.assertFalse(self.area.synced)

    def test_sync_change_cannot_widen_the_managers_own_permissions(self):
        manager, _ = self.person("sync.manager", ["overwrites.manage", "overwrites.sync", "content.write"])
        self.area.synced = False
        self.area.save()
        Overwrite.objects.create(
            area=self.area, scope=self.area.scope, member=manager, denies=["content.write"]
        )
        self.assertFalse(access.content_allowed(manager, "write", self.area, "general"))
        response = self.post(
            manager, "area-sync", {"area_id": self.area.pk, "synced": True, "reason": "Escape"}
        )
        self.assertEqual(response.status_code, 403)
        self.area.refresh_from_db()
        self.assertFalse(self.area.synced)

    def test_administrator_bypasses_overrides_but_only_college_wide_and_only_from_the_owner(self):
        admin_role = access.save_role(
            self.owner,
            {
                "name": "Administrators",
                "rank": 90,
                "capabilities": ["administrator"],
                "reason": "Owner grants",
            },
        )
        admin = User.objects.create_user(username="college.admin", email="admin@example.invalid")
        access.assign_role(
            self.owner,
            {
                "scope_id": 1,
                "role_id": admin_role.pk,
                "user_id": admin.pk,
                "starts": timezone.now(),
                "reason": "Admin",
            },
        )
        Overwrite.objects.create(
            category=self.area.category, scope=self.college, member=admin, denies=["content.write"]
        )
        result = access.resolve(admin, self.area)
        self.assertTrue(result["bypass"])
        self.assertEqual(result["stages"][0]["reason"], "administrator")
        self.assertTrue(access.has_global(admin, "audit.read"))

        batch_admin = User.objects.create_user(username="batch.admin", email="batch@example.invalid")
        Assignment.objects.create(
            user=batch_admin, role=admin_role, scope=self.batch_scope, assigned_by=self.owner, reason="Scoped"
        )
        self.assertFalse(access.resolve(batch_admin, self.area)["bypass"])
        self.assertEqual(access.resolve(batch_admin, scope=self.batch_scope)["permissions"], [])

        target = User.objects.create_user(username="next.admin", email="next@example.invalid")
        with self.assertRaises(PermissionDenied):
            access.assign_role(
                admin,
                {
                    "scope_id": 1,
                    "role_id": admin_role.pk,
                    "user_id": target.pk,
                    "starts": timezone.now(),
                    "reason": "x",
                },
            )
        with self.assertRaises(PermissionDenied):
            access.save_role(
                admin,
                {"name": "Second admins", "rank": 1, "capabilities": ["administrator"], "reason": "Escalate"},
            )
        overwrite = {"area_id": self.area.pk, "allows": ["administrator"], "denies": [], "reason": "No"}
        self.assertEqual(self.post(self.owner, "overwrites", overwrite).status_code, 400)

    def test_role_delete_requires_no_holders_and_archives_history(self):
        empty = access.save_role(
            self.owner, {"name": "Unused", "rank": 2, "capabilities": ["content.write"], "reason": "Try"}
        )
        Overwrite.objects.create(
            category=self.area.category, scope=self.college, role=empty, allows=["poll.manage"]
        )
        self.assertEqual(
            self.post(self.owner, f"roles/{empty.pk}/delete", {"reason": "Unused"}).status_code, 200
        )
        self.assertFalse(Role.objects.filter(pk=empty.pk).exists())
        self.assertFalse(Overwrite.objects.filter(role_id=empty.pk).exists())

        held = Role.objects.get(name="Publishing team")
        response = self.post(self.owner, f"roles/{held.pk}/delete", {"reason": "Still held"})
        self.assertEqual(response.status_code, 400)
        for assignment in Assignment.objects.filter(role=held, revoked_at=None):
            access.revoke_assignment(self.owner, assignment, "Retire role")
        self.assertEqual(
            self.post(self.owner, f"roles/{held.pk}/delete", {"reason": "Retire"}).status_code, 200
        )
        held.refresh_from_db()
        self.assertIsNotNone(held.archived_at)
        roles = self.client_for(self.owner).get("/api/roles").json()
        self.assertNotIn(held.pk, [r["id"] for r in roles["roles"]])
        self.assertIn("Publishing team", [a["role"] for a in roles["assignments"]])

    def test_a_role_deleted_a_moment_ago_cannot_move(self):
        role = Role.objects.create(name="Gone", rank=8, capabilities=[])
        Role.objects.filter(pk=role.pk).update(archived_at=timezone.now())
        with self.assertRaisesMessage(ValidationError, "a moment ago"):
            access.move_role(self.owner, role, "up", "Order")

    def test_move_swaps_neighbours_within_the_managers_rank(self):
        manager, _ = self.person("order.manager", ["roles.manage", "content.write"], rank=20)
        upper = Role.objects.create(name="Upper", rank=10, capabilities=["content.write"])
        lower = Role.objects.create(name="Lower", rank=8, capabilities=["content.write"])
        Role.objects.filter(name="Publishing team").update(rank=3)
        self.assertEqual(
            self.post(
                manager, f"roles/{lower.pk}/move", {"direction": "up", "reason": "Reorder"}
            ).status_code,
            200,
        )
        upper.refresh_from_db()
        lower.refresh_from_db()
        self.assertEqual((lower.rank, upper.rank), (10, 8))
        own = Role.objects.get(name="order.manager role")
        self.assertEqual(
            self.post(
                manager, f"roles/{lower.pk}/move", {"direction": "up", "reason": "Above me"}
            ).status_code,
            403,
        )
        own.refresh_from_db()
        self.assertEqual(own.rank, 20)

    def test_moving_among_equal_ranks_takes_one_step(self):
        Role.objects.exclude(assignment__isnull=False).delete()
        Role.objects.filter(name="Publishing team").update(rank=1)
        for name, rank in (("Zoe", 50), ("Aide", 49), ("Dean", 49), ("Editor", 49)):
            Role.objects.create(name=name, rank=rank, capabilities=["content.write"])

        def order():
            kept = Role.objects.filter(archived_at=None).exclude(name="Publishing team")
            return [r.name for r in kept.order_by("-rank", "name", "pk")]

        def move(name, direction, user=self.owner, status=200):
            role = Role.objects.get(name=name)
            result = self.post(user, f"roles/{role.pk}/move", {"direction": direction, "reason": "Order"})
            self.assertEqual(result.status_code, status, result.content)
            return order()

        self.assertEqual(move("Editor", "up"), ["Zoe", "Aide", "Editor", "Dean"])
        self.assertEqual(move("Aide", "up"), ["Aide", "Zoe", "Editor", "Dean"])
        self.assertEqual(move("Zoe", "down"), ["Aide", "Editor", "Zoe", "Dean"])
        # The lowest ranks have nothing below them, so the ones above go up.
        Role.objects.filter(name__in=["Editor", "Zoe", "Dean"]).update(rank=1)
        Role.objects.filter(name="Publishing team").update(archived_at=timezone.now())
        self.assertEqual(order(), ["Aide", "Dean", "Editor", "Zoe"])
        move("Zoe", "up")
        self.assertEqual(order(), ["Aide", "Dean", "Zoe", "Editor"])
        self.assertGreaterEqual(min(Role.objects.values_list("rank", flat=True)), 1)

    def test_a_role_as_high_as_the_managers_own_does_not_move(self):
        manager, own = self.person("z.manager", ["roles.manage", "content.write"], rank=20)
        equal = Role.objects.create(name="A equal", rank=20, capabilities=["content.write"])
        below = Role.objects.create(name="Below", rank=20, capabilities=["content.write"])
        for role, direction in ((equal, "down"), (below, "up")):
            result = self.post(manager, f"roles/{role.pk}/move", {"direction": direction, "reason": "x"})
            self.assertEqual(result.status_code, 403)
        self.assertEqual(
            set(Role.objects.filter(pk__in=[own.pk, equal.pk, below.pk]).values_list("rank", flat=True)), {20}
        )

    def test_impact_preview_and_audit_record_before_and_after(self):
        role = Role.objects.get(name="Publishing team")
        preview = self.post(
            self.owner, f"roles/{role.pk}/impact", {"capabilities": ["content.write", "audit.read"]}
        ).json()
        self.assertIn("audit.read", preview["added"])
        self.assertIn("content.publish", preview["removed"])
        self.assertIn(self.publisher.get_full_name() or self.publisher.username, preview["people"])
        self.assertEqual(
            preview["assignments"], Assignment.objects.filter(role=role, revoked_at=None).count()
        )
        access.save_role(
            self.owner,
            {"name": role.name, "rank": role.rank, "capabilities": ["content.write"], "reason": "Narrow"},
            role.pk,
        )
        entry = Audit.objects.filter(action="role.save").latest("pk")
        self.assertIn("content.publish", entry.details["before"]["capabilities"])
        self.assertEqual(entry.details["after"]["capabilities"], ["content.write"])
        self.assertEqual(entry.reason, "Narrow")

    def test_reasons_are_required(self):
        role = Role.objects.get(name="Publishing team")
        target = User.objects.create_user(username="new.staff", email="new.staff@example.invalid")
        response = self.post(
            self.owner,
            "assignments",
            {"scope_id": 1, "role_id": role.pk, "user_id": target.pk, "reason": " "},
        )
        self.assertEqual(response.status_code, 400)
        with self.assertRaises(ValidationError):
            access.save_role(self.owner, {"name": "No reason", "rank": 1, "capabilities": []})

    def test_assigner_without_role_editing_sees_the_screen_with_locks(self):
        assigner, own_role = self.person(
            "assigner", ["roles.assign", "content.write", "content.publish"], rank=5
        )
        data = self.client_for(assigner).get("/api/roles").json()
        self.assertTrue(data["can_assign"])
        self.assertFalse(data["can_manage"])
        rows = {r["name"]: r for r in data["roles"]}
        self.assertFalse(rows[own_role.name]["can_assign"])
        self.assertTrue(all(not r["can_edit"] for r in data["roles"]))
        self.assertNotIn("administrator", data["delegatable"])
        student = User.objects.get(username="student")
        self.assertEqual(self.client_for(student).get("/api/roles").status_code, 403)

    def test_checker_explains_stages_for_another_person(self):
        response = self.client_for(self.owner).get(
            f"/api/permissions?scope={self.area.scope_id}&section={self.area.category.name}&user={self.publisher.pk}"
        )
        data = response.json()
        self.assertEqual((data["scope"], data["section"]), ("College-wide", self.area.category.name))
        self.assertEqual([s["stage"] for s in data["stages"]], ["base", "baseline", "roles", "member"])
        self.assertIn("Publishing team", data["stages"][0]["roles"])
        outsider, _ = self.person("outsider", ["content.write"])
        denied = self.client_for(outsider).get(
            f"/api/permissions?scope={self.area.scope_id}&section={self.area.category.name}&user={self.publisher.pk}"
        )
        self.assertEqual(denied.status_code, 403)

    def test_checker_sections_follow_the_scope(self):
        client = self.client_for(self.owner)
        rows = []

        def walk(nodes):
            for node in nodes:
                rows.append(node)
                walk(node["children"])

        walk(client.get("/api/roles").json()["scope_tree"])
        sections = {n["id"]: n["sections"] for n in rows if n["id"]}
        batch = Scope.objects.filter(batch__isnull=False).first()
        self.assertEqual(set(sections), set(Scope.objects.values_list("pk", flat=True)))
        self.assertIn("Timetable", sections[batch.pk])
        self.assertNotIn("Timetable", sections[1])
        url = "/api/permissions?user={}&scope={}&section={}"
        person = self.publisher.pk
        checked = client.get(url.format(person, batch.pk, "Timetable")).json()
        self.assertEqual(checked["section"], "Timetable")
        self.assertEqual(
            checked["permissions"],
            access.resolve(self.publisher, Area.objects.get(scope=batch, category__name="Timetable"))[
                "permissions"
            ],
        )
        for scope, section in [
            (1, "Timetable"),
            (batch.pk, "Nonsense"),
            ("", "General"),
            (999999, "General"),
        ]:
            with self.subTest(scope=scope, section=section):
                self.assertEqual(client.get(url.format(person, scope, section)).status_code, 400)

    def test_timed_assignments_use_college_time_and_grant_only_while_active(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        role = Role.objects.create(name="Exam cell", rank=1, capabilities=["content.write"])
        person = User.objects.create_user(username="exam.cell", email="exam.cell@example.invalid")
        local = (timezone.now() + timedelta(days=2)).astimezone(ZoneInfo("Asia/Kolkata"))
        starts = local.replace(second=0, microsecond=0, tzinfo=None).isoformat(timespec="minutes")
        response = self.post(
            self.owner,
            "assignments",
            {
                "user_id": person.pk,
                "role_id": role.pk,
                "scope_id": 1,
                "starts": starts,
                "reason": "Exam week",
            },
        )
        self.assertEqual(response.status_code, 200)
        assignment = Assignment.objects.get(pk=response.json()["id"])
        self.assertEqual(
            assignment.starts, datetime.fromisoformat(starts).replace(tzinfo=ZoneInfo("Asia/Kolkata"))
        )
        self.assertNotIn("content.write", access.resolve(person, self.area)["permissions"])
        roles = self.client_for(self.owner).get("/api/roles").json()
        self.assertEqual(roles["time_zone"], "Asia/Kolkata")
        row = next(a for a in roles["assignments"] if a["id"] == assignment.pk)
        self.assertEqual(row["status"], "scheduled")
        checker = (
            self.client_for(self.owner)
            .get(
                f"/api/permissions?scope={self.area.scope_id}&section={self.area.category.name}&user={person.pk}"
            )
            .json()
        )
        self.assertNotIn("content.write", checker["permissions"])
        self.assertEqual(
            [(a["role"], a["status"]) for a in checker["not_counted"]], [("Exam cell", "scheduled")]
        )

        Assignment.objects.filter(pk=assignment.pk).update(starts=timezone.now() - timedelta(hours=1))
        self.assertIn("content.write", access.resolve(person, self.area)["permissions"])
        checker = (
            self.client_for(self.owner)
            .get(
                f"/api/permissions?scope={self.area.scope_id}&section={self.area.category.name}&user={person.pk}"
            )
            .json()
        )
        self.assertEqual(checker["not_counted"], [])

        Assignment.objects.filter(pk=assignment.pk).update(ends=timezone.now() - timedelta(minutes=1))
        self.assertNotIn("content.write", access.resolve(person, self.area)["permissions"])
        row = next(
            a
            for a in self.client_for(self.owner).get("/api/roles").json()["assignments"]
            if a["id"] == assignment.pk
        )
        self.assertEqual(row["status"], "ended")
        checker = (
            self.client_for(self.owner)
            .get(
                f"/api/permissions?scope={self.area.scope_id}&section={self.area.category.name}&user={person.pk}"
            )
            .json()
        )
        self.assertEqual([a["status"] for a in checker["not_counted"]], ["ended"])

    def test_invalid_assignment_ranges_return_field_errors(self):
        role = Role.objects.create(name="Coordinator", rank=1, capabilities=["content.write"])
        person = User.objects.create_user(username="coordinator", email="coordinator@example.invalid")
        base = {"user_id": person.pk, "role_id": role.pk, "scope_id": 1, "reason": "Semester"}
        future = timezone.now() + timedelta(days=5)
        cases = [
            (
                {"starts": future.isoformat(), "ends": (future - timedelta(hours=1)).isoformat()},
                "ends",
                "after",
            ),
            ({"starts": future.isoformat(), "ends": future.isoformat()}, "ends", "after"),
            ({"ends": (timezone.now() - timedelta(days=1)).isoformat()}, "ends", "future"),
            ({"starts": "next Tuesday"}, "starts", "valid date"),
            ({"starts": (timezone.now() - timedelta(days=1)).isoformat()}, "starts", "past"),
            ({"ends": "2027-13-40T25:00"}, "ends", "valid date"),
        ]
        for values, field, words in cases:
            with self.subTest(values=values):
                response = self.post(self.owner, "assignments", {**base, **values})
                self.assertEqual(response.status_code, 400)
                body = response.json()
                self.assertEqual(list(body["fields"]), [field])
                self.assertIn(words, body["fields"][field][0])
        self.assertFalse(Assignment.objects.filter(user=person).exists())

    def test_a_role_is_given_once_and_only_to_an_active_account(self):
        role = Role.objects.create(name="Warden", rank=1, capabilities=["content.write"])
        person = User.objects.create_user(username="warden", email="warden@example.invalid")
        base = {"user_id": person.pk, "role_id": role.pk, "scope_id": 1, "reason": "Hostel"}
        now = timezone.now()

        def give(status=200, **values):
            values = {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in values.items()}
            response = self.post(self.owner, "assignments", {**base, **values})
            self.assertEqual(response.status_code, status, response.content)
            return response.json()

        give(ends=now + timedelta(days=5))
        self.assertIn("already has this role", str(give(400)))
        give(400, starts=now + timedelta(days=4))
        # After it, or in another place, is something else. The person still counts once.
        give(starts=now + timedelta(days=6), ends=now + timedelta(days=8))
        give(400, starts=now + timedelta(days=5, hours=1), ends=now + timedelta(days=7))
        give(scope_id=self.batch_scope.pk)
        self.assertEqual(Assignment.objects.filter(user=person).count(), 3)
        rows = self.client_for(self.owner).get("/api/roles").json()["roles"]
        self.assertEqual(next(r["members"] for r in rows if r["id"] == role.pk), 1)
        with self.assertRaisesMessage(ValidationError, "from 1 person before"):
            access.delete_role(self.owner, role, "Test")
        off = User.objects.create_user(username="gone", email="gone@example.invalid", is_active=False)
        self.assertIn("deactivated", str(give(400, user_id=off.pk)))

    def test_scheduled_assignments_can_be_revoked_and_guards_still_apply(self):
        role = Role.objects.create(name="Semester lead", rank=1, capabilities=["content.write"])
        person = User.objects.create_user(username="semester.lead", email="lead@example.invalid")
        starts = (timezone.now() + timedelta(days=7)).isoformat()
        created = self.post(
            self.owner,
            "assignments",
            {
                "user_id": person.pk,
                "role_id": role.pk,
                "scope_id": 1,
                "starts": starts,
                "reason": "Next term",
            },
        )
        self.assertEqual(created.status_code, 200)
        revoked = self.post(
            self.owner, "assignments/revoke", {"id": created.json()["id"], "reason": "Plans changed"}
        )
        self.assertEqual(revoked.status_code, 200)
        assignment = Assignment.objects.get(pk=created.json()["id"])
        self.assertIsNotNone(assignment.revoked_at)
        self.assertEqual(access.assignment_status(assignment), "removed")
        self.assertTrue(Audit.objects.filter(action="role.revoke", target=str(assignment.pk)).exists())

        assigner, _ = self.person("assigner", ["roles.assign"], rank=5)
        own = self.post(
            assigner,
            "assignments",
            {"user_id": assigner.pk, "role_id": role.pk, "scope_id": 1, "starts": starts, "reason": "Self"},
        )
        self.assertEqual(own.status_code, 403)
        higher = Role.objects.create(name="Above assigner", rank=50, capabilities=["content.write"])
        above = self.post(
            assigner,
            "assignments",
            {
                "user_id": person.pk,
                "role_id": higher.pk,
                "scope_id": 1,
                "starts": starts,
                "reason": "Escalate",
            },
        )
        self.assertEqual(above.status_code, 403)
