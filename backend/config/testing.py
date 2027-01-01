from django.db import connections
from django.test.runner import DiscoverRunner
from django.test.utils import override_settings


class Runner(DiscoverRunner):
    """Tests send far more requests than a person does, and change posts without the activity log.
    test_limits.py and test_shared.py turn the limits and the shared lists on again.

    Their threads also end without giving a kept connection back, and the test database cannot be
    removed while one is open.
    """

    def setup_databases(self, **kwargs):
        for name in connections:
            connections[name].settings_dict["CONN_MAX_AGE"] = 0
            connections.settings[name]["CONN_MAX_AGE"] = 0
        return super().setup_databases(**kwargs)

    def run_tests(self, *args, **kwargs):
        with override_settings(REQUEST_LIMITS={}, SHARED_SECONDS=0):
            return super().run_tests(*args, **kwargs)
