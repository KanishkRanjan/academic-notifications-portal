"""Discord-style roles: permission catalogue, owner-only Administrator, delegated controls and the faster resolver."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from portal import access, management_views, onboarding
from portal.models import Area, Assignment, Audit, Overwrite, Role, Scope


def reference_resolve(user, area):
    """The resolver as written before batching: one query set per call. Used to prove equal results."""
    if not user.is_active or access.is_student(user):
        return set()
    assignments = list(access.active_assignments(user))
    if access.is_owner(user) or access.is_administrator(assignments):
        return set(access.CAPABILITIES)
    assignments = [a for a in assignments if access.contains(a.scope, area.scope)]
    # “Any type” is worked out at the end, from the permissions of every type.
    keys = access.CAPABILITIES - set(access.ANY_TYPE)
    wide = {key: any_type for any_type, types in access.ANY_TYPE.items() for key in types}

    def says(listed, other):
        return {k for k in keys if k in listed or (wide.get(k) in listed and k not in other)}

    permissions = set()
    for assignment in assignments:
        allowed = says(assignment.role.capabilities, [])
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
        denies = set().union(*(says(o.denies, o.allows) for o in group)) - access.GLOBAL_ONLY
        allows = set().union(*(says(o.allows, o.denies) for o in group)) - access.GLOBAL_ONLY
        permissions = (permissions - denies) | allows
    return permissions | {k for k, types in access.ANY_TYPE.items() if types <= permissions}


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

    def override(self, user, area, allows=(), denies=(), status=200, **who):
        data = {"area_id": area.pk, "allows": list(allows), "denies": list(denies), "reason": "Synthetic"}
        response = self.post(user, "overwrites", {**data, **who})
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_a_deny_counts_for_one_type_and_for_any_type(self):
        any_type, _ = self.person("any.type", ["content.write", "content.publish"])
        one_type, _ = self.person("one.type", ["content.general.publish"])
        post = {"audience": ["college"], "kind": "general", "title": "T", "body": "B", "summary": "S"}

        def may(user, kind="general"):
            return access.content_allowed(user, "publish", self.area, kind)

        self.assertEqual(self.post(any_type, "posts", post).status_code, 201)
        one_kind = ["content.general.publish", "content.general.write"]
        self.override(self.owner, self.area, denies=one_kind, member_id=any_type.pk)
        self.assertEqual((may(any_type), may(any_type, "subject")), (False, True))
        self.assertEqual(self.post(any_type, "posts", post).status_code, 403)
        self.override(self.owner, self.area, denies=["content.publish"], member_id=one_type.pk)
        self.assertFalse(may(one_type))
        # In one override, the rule for one type goes before the rule for any type.
        self.override(
            self.owner, self.area, ["content.general.publish"], ["content.publish"], member_id=any_type.pk
        )
        self.assertEqual((may(any_type), may(any_type, "subject")), (True, False))
        self.override(
            self.owner, self.area, ["content.publish"], ["content.general.publish"], member_id=one_type.pk
        )
        self.assertEqual((may(one_type), may(one_type, "subject")), (False, True))

    def test_the_checker_agrees_with_what_happens_for_every_type(self):
        for action in access.CONTENT_ACTIONS:
            for kind in access.CONTENT_KINDS:
                one, every = f"content.{kind}.{action}", f"content.{action}"
                user, _ = self.person(f"{kind}.{action}", [every])
                for denies, allowed in (([], True), ([one], False), ([every], False)):
                    Overwrite.objects.filter(member=user).delete()
                    if denies:
                        Overwrite.objects.create(
                            category=self.area.category, scope=self.college, member=user, denies=denies
                        )
                    shown = management_views.explain(self.owner, user, self.area)["permissions"]
                    self.assertEqual((one in shown, every in shown), (allowed, allowed), (one, denies))
                    self.assertEqual(access.content_allowed(user, action, self.area, kind), allowed)

    def test_any_type_can_be_split_when_given_on_but_never_widened(self):
        def give(user, name, capability):
            data = {"name": name, "rank": 1, "capabilities": [capability], "reason": "Synthetic"}
            return self.post(user, "roles", data).status_code

        whole, _ = self.person("whole", ["roles.manage", "content.write"], rank=9)
        part, _ = self.person("part", ["roles.manage", "content.general.write"], rank=9)
        self.assertEqual(give(whole, "One type", "content.exam.write"), 200)
        self.assertEqual(give(part, "Every type", "content.write"), 403)
        self.assertEqual(give(part, "Another type", "content.exam.write"), 403)
        # Somebody who may not write one type in one place cannot hand out any type everywhere.
        Overwrite.objects.create(
            category=self.area.category, scope=self.college, member=whole, denies=["content.exam.write"]
        )
        self.assertEqual(give(whole, "Every type", "content.write"), 403)
        self.assertEqual(give(whole, "Exams", "content.exam.write"), 403)
        self.assertEqual(give(whole, "News", "content.general.write"), 200)

    def test_overrides_can_be_managed_for_one_batch_and_no_further(self):
        batches = Scope.objects.filter(batch__isnull=False, offering=None).order_by("pk")
        mine, other = (Area.objects.get(scope=s, category=self.area.category) for s in batches[:2])
        self.assertTrue(mine.synced)
        manager, own = self.person("head", ["overwrites.manage", "content.write"], mine.scope, rank=5)
        low, low_role = self.person("low", ["content.write"], rank=1)
        peer, _ = self.person("peer", ["content.write"], mine.scope, rank=5)
        student = User.objects.get(username="student")
        deny = {"denies": ["content.write"]}
        self.override(manager, mine, **deny, member_id=low.pk)
        self.override(manager, mine, **deny, role_id=low_role.pk)
        self.assertFalse(access.content_allowed(low, "write", mine, "general"))
        for area in (other, self.area):
            self.assertTrue(access.content_allowed(low, "write", area, "general"))
            self.override(manager, area, **deny, member_id=low.pk, status=403)
        self.override(manager, mine, **deny, status=403)  # everybody signed in
        for who in ({"member_id": peer.pk}, {"member_id": manager.pk}, {"role_id": own.pk}):
            self.override(manager, mine, **deny, **who, status=403)
        self.override(manager, mine, **deny, member_id=student.pk, status=400)
        self.override(manager, mine, ["content.publish"], member_id=low.pk, status=403)

    def test_an_override_ends_later_and_goes_when_it_does_nothing(self):
        user, _ = self.person("limited", ["content.write"])
        manager, _ = self.person("keeper", ["overwrites.manage"], rank=9)
        who = {"member_id": user.pk}
        past = (timezone.now() - timedelta(days=1)).isoformat()
        answer = self.override(
            self.owner, self.area, denies=["content.write"], expires=past, status=400, **who
        )
        self.assertEqual(list(answer["fields"]), ["expires"])
        self.override(self.owner, self.area, status=400, **who)
        self.override(self.owner, self.area, denies=["content.write"], **who)
        # Taking a Deny away gives a right back, so it needs that right.
        self.override(manager, self.area, status=403, **who)
        self.override(self.owner, self.area, **who)
        self.assertFalse(Overwrite.objects.filter(member=user).exists())
        self.assertEqual(
            Audit.objects.filter(action="overwrite.save").latest("pk").details["after"],
            {"allows": [], "denies": []},
        )

    def test_role_names_are_clean_unique_and_free_again_after_deleting(self):
        def create(name):
            data = {"name": name, "rank": 1, "capabilities": [], "reason": "Synthetic"}
            return self.post(self.owner, "roles", data)

        made = create("  Class   teacher ").json()["id"]
        self.assertEqual(Role.objects.get(pk=made).name, "Class teacher")
        for name in ("class TEACHER", "Class teacher ", "   ", "", None, 5):
            self.assertEqual(create(name).status_code, 400, name)
        self.assertIn("already a role", str(create("Class teacher").json()))
        Role.objects.filter(pk=made).update(archived_at=timezone.now())
        self.assertEqual(create("Class teacher").status_code, 200)

    def test_a_role_is_not_saved_over_a_change_nobody_saw(self):
        role = Role.objects.create(name="Clerk", rank=3, capabilities=["content.publish", "content.write"])

        def shown():
            rows = self.client_for(self.owner).get("/api/roles").json()["roles"]
            row = next(r for r in rows if r["id"] == role.pk)
            return {k: row[k] for k in ("id", "name", "rank", "capabilities", "version")}

        def save(**values):
            return self.post(self.owner, "roles", {**values, "reason": "Synthetic"})

        old = shown()
        self.assertEqual(save(**{**old, "capabilities": ["content.write"]}).status_code, 200)
        stale = save(**old, description="Clerks")
        self.assertEqual(stale.status_code, 400)
        self.assertIn("Somebody changed this role", str(stale.json()))
        self.assertEqual(save(**{k: v for k, v in old.items() if k != "version"}).status_code, 400)
        role.refresh_from_db()
        self.assertEqual(role.capabilities, ["content.write"])
        self.assertEqual(save(**shown(), description="Clerks").status_code, 200)

    def test_one_permission_alone_opens_its_page_and_nothing_else(self):
        log_reader, _ = self.person("log.reader", ["audit.read"])
        data = self.client_for(log_reader).get("/api/roles").json()
        self.assertEqual((data["can_manage"], data["can_assign"], data["can_audit"]), (False, False, True))
        self.assertFalse(data["users"] or data["roles"] or data["assignments"] or data["scope_tree"])
        self.assertEqual(self.client_for(log_reader).get("/api/academic").status_code, 403)
        domains, _ = self.person("domains", ["accounts.domains"])
        data = self.client_for(domains).get("/api/academic")
        self.assertEqual((data.status_code, data.json()["students"]), (200, []))
        for route in ("roles", "audit", "onboarding"):
            self.assertEqual(self.client_for(domains).get("/api/" + route).status_code, 403)
        nobody = User.objects.create_user("no.role", "no.role@example.invalid")
        # The same permission for one batch only is not enough either.
        narrow, _ = self.person("narrow", ["audit.read", "accounts.domains"], self.batch_scope)
        for user in (nobody, narrow, User.objects.get(username="student")):
            for route in ("roles", "academic", "account-domains", "audit"):
                self.assertEqual(self.client_for(user).get("/api/" + route).status_code, 403)

    @override_settings(
        GOOGLE_SIGNIN_CLIENT_ID="a",
        GOOGLE_SIGNIN_CLIENT_SECRET="b",
        GOOGLE_SIGNIN_REDIRECT_URI="http://127.0.0.1:3100/api/student-google/callback",
    )
    def test_a_deactivated_holder_keeps_a_name_and_does_not_block_google(self):
        gone, role = self.person("gone", ["content.write"])
        Overwrite.objects.create(
            category=self.area.category, scope=self.college, member=gone, denies=["content.write"]
        )
        User.objects.filter(pk=gone.pk).update(is_active=False, first_name="Noor", last_name="Shah")
        client = self.client_for(self.owner)
        row = next(a for a in client.get("/api/roles").json()["assignments"] if a["user_id"] == gone.pk)
        self.assertEqual((row["person"], row["username"], row["active"]), ("Noor Shah", "gone", False))
        controls = client.get(f"/api/management/areas?scope=1&section={self.area.category.name}").json()
        self.assertIn("Noor Shah", [o["name"] for o in controls["overwrites"]])
        data = {"name": role.name, "rank": 1, "capabilities": role.capabilities, "google_required": True}
        access.save_role(self.owner, {**data, "reason": "Synthetic"}, role.pk)
        Role.objects.filter(pk=role.pk).update(google_required=False)
        User.objects.filter(pk=gone.pk).update(is_active=True)
        with self.assertRaisesMessage(ValidationError, "Noor Shah must sign in with Google once"):
            access.save_role(self.owner, {**data, "reason": "Synthetic"}, role.pk)

    def test_the_reason_for_a_role_may_be_as_long_as_the_field(self):
        role = Role.objects.create(name="Warden", rank=1)
        data = {"user_id": self.publisher.pk, "role_id": role.pk, "scope_id": 1}
        self.assertEqual(self.post(self.owner, "assignments", {**data, "reason": "x" * 501}).status_code, 400)
        self.assertEqual(self.post(self.owner, "assignments", {**data, "reason": "x" * 500}).status_code, 200)

    def test_only_the_owner_changes_the_account_of_an_administrator(self):
        high, _ = self.person("high.admin", ["administrator"], rank=90)
        low, _ = self.person("low.admin", ["administrator"], rank=10)
        clerk, _ = self.person("clerk", ["accounts.provision"])
        teacher, _ = self.person("teacher", ["content.write"])

        def turn(actor, target, active=False):
            data = {"user_id": target.pk, "active": active, "reason": "Synthetic"}
            return self.post(actor, "onboarding/staff-status", data).status_code

        def protected(actor):
            staff = self.client_for(actor).get("/api/onboarding").json()["staff"]
            return {s["username"] for s in staff if s["protected"]}

        for actor in (low, clerk):
            self.assertEqual(turn(actor, high), 403)
            self.assertLessEqual({"high.admin", "low.admin", "owner"}, protected(actor))
        self.assertEqual((turn(clerk, teacher), turn(low, teacher)), (403, 200))
        entry = Audit.objects.filter(action="accounts.staff.status").latest("pk")
        self.assertEqual(entry.details, {"person": "teacher", "active": False})
        self.assertEqual(protected(self.owner), {"owner"})
        self.assertEqual(turn(self.owner, high), 200)
        self.assertEqual(turn(low, high, active=True), 403)

    def test_people_are_offered_only_where_the_server_accepts_them(self):
        """What the lists offer and what `require_management_target` answers are the same."""
        actor, _ = self.person("mid", ["roles.assign", "overwrites.manage", "accounts.provision"], rank=20)
        admin, _ = self.person("admin", ["administrator"], rank=1)
        self.person("above", [], rank=50)
        self.person("below", [], rank=2)
        self.person("equal.in.batch", [], scope=self.batch_scope, rank=20)
        later, _ = self.person("later", [], rank=60)
        Assignment.objects.filter(user=later).update(starts=timezone.now() + timedelta(days=2))
        past, _ = self.person("past", [], rank=60)
        Assignment.objects.filter(user=past).update(ends=timezone.now() - timedelta(seconds=1))
        User.objects.create_user("nobody")
        low = Role.objects.create(name="Low", rank=1, capabilities=[])
        for user in User.objects.filter(student=None):
            Assignment.objects.create(
                user=user, role=low, scope=self.college, assigned_by=self.owner, reason="Synthetic"
            )
        # A higher role in one batch reaches further, but only there.
        high_there = Role.objects.create(name="High there", rank=55, capabilities=[])
        reach_in_batch, _ = self.person("mid.high", ["roles.assign", "overwrites.manage"], rank=20)
        Assignment.objects.create(
            user=reach_in_batch,
            role=high_there,
            scope=self.batch_scope,
            assigned_by=self.owner,
            reason="Synthetic",
        )
        staff = list(User.objects.filter(student=None))
        batch_area = Area.objects.select_related("scope").filter(scope=self.batch_scope).first()

        def accepted(who, target, scope):
            try:
                access.require_management_target(who, target, scope)
            except PermissionDenied:
                return False
            return target != who or who == self.owner

        for who in (self.owner, admin, actor, reach_in_batch):
            data = management_views.role_overview(who)
            offered = {u["id"]: u["can_assign"] for u in data["users"]}
            for target in staff:
                with self.subTest(who=who.username, target=target.username):
                    self.assertEqual(
                        offered[target.pk],
                        any(accepted(who, target, scope) for scope in (self.college, self.batch_scope)),
                    )
            by_pk = {a.pk: a for a in Assignment.objects.select_related("user", "scope")}
            for row in data["assignments"]:
                given = by_pk[row["id"]]
                self.assertEqual(row["can_remove"], accepted(who, given.user, given.scope))
            for area in (self.area, batch_area):
                listed = {u["id"] for u in management_views.area_controls(who, area)["users"]}
                self.assertEqual(listed, {u.pk for u in staff if accepted(who, u, area.scope)})
        roles = {r["name"] for r in management_views.area_controls(actor, self.area)["roles"]}
        self.assertIn("below role", roles)
        self.assertFalse({"Low", "mid role", "above role", "admin role"} & roles)

    def test_the_lists_cost_the_same_for_any_number_of_staff(self):
        actor, _ = self.person("mid", ["roles.assign", "overwrites.manage", "accounts.provision"], rank=20)

        def queries():
            counts = []
            for read in (
                lambda: management_views.role_overview(actor),
                lambda: management_views.area_controls(actor, self.area),
                lambda: onboarding.overview(actor),
            ):
                with CaptureQueriesContext(connection) as found:
                    read()
                counts.append(len(found))
            return counts

        self.person("one", [], rank=2)
        queries()  # what is kept in memory is read once
        before = queries()
        for number in range(8):
            self.person(f"more{number}", [], rank=2)
        self.assertEqual(queries(), before)

    def test_staff_with_a_role_are_protected_from_a_clerk(self):
        clerk, _ = self.person("clerk", ["accounts.provision"])
        admin, _ = self.person("admin", ["administrator"], rank=10)
        self.person("teacher", ["content.write"])
        later, _ = self.person("later", [])
        Assignment.objects.filter(user=later).update(starts=timezone.now() + timedelta(days=2))
        past, _ = self.person("past", [])
        Assignment.objects.filter(user=past).update(revoked_at=timezone.now())
        for actor in (clerk, admin, self.owner):
            for row in onboarding.overview(actor)["staff"]:
                with self.subTest(actor=actor.username, target=row["username"]):
                    data = {"user_id": row["id"], "active": True, "reason": "Synthetic"}
                    answer = self.post(actor, "onboarding/staff-status", data).status_code
                    self.assertEqual(row["protected"], answer == 403)

    def test_the_checker_names_no_student(self):
        student = User.objects.get(username="student")
        assigner, _ = self.person("assigner", ["roles.assign"])
        route = f"/api/permissions?scope=1&section={self.area.category.name}"
        for actor in (assigner, self.owner):
            answer = self.client_for(actor).get(f"{route}&user={student.pk}")
            self.assertContains(answer, "Students have no roles", status_code=400)
            self.assertNotContains(answer, student.get_full_name() or student.username, status_code=400)
        self.assertEqual(self.client_for(student).get(route).status_code, 200)
