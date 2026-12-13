from django.test import TestCase

# Create your tests here.


class LimiteDeIntentosTest(TestCase):
    """OWASP A07: el inicio de sesión se limita por dirección."""

    def test_se_bloquean_los_intentos_excesivos_de_login(self):
        from unittest import mock
        from django.core.cache import cache
        from rest_framework.test import APIClient
        from rest_framework.throttling import ScopedRateThrottle
        cache.clear()
        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"login": "3/min"}):
            c = APIClient()
            codigos = [c.post("/api/auth/login/", {"nombre": "x", "password": "y"}, format="json").status_code
                       for _ in range(5)]
        cache.clear()
        self.assertEqual(codigos[:3], [400, 400, 400])
        self.assertEqual(codigos[3:], [429, 429])
