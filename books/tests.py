from django.test import TestCase


class SmokeTests(TestCase):
    def test_healthz(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")

    def test_index(self):
        self.assertEqual(self.client.get("/").status_code, 200)
