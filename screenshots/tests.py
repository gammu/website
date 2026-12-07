"""Tests for screenshot uploads and listings."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image

from screenshots.models import Category, Screenshot


class ScreenshotTest(TestCase):
    def test_upload_and_thumbnail_are_listed(self):
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            content = BytesIO()
            Image.new("RGB", (360, 240), "blue").save(content, format="PNG")
            screenshot = Screenshot.objects.create(
                title="Wammu Inbox",
                description="The inbox in **Wammu**.",
                image=SimpleUploadedFile(
                    "inbox.png", content.getvalue(), content_type="image/png"
                ),
            )
            screenshot.categories.add(
                Category.objects.create(title="Wammu", slug="wammu")
            )

            with Image.open(Path(media, "screenshots/inbox.png")) as original:
                self.assertEqual(original.size, (360, 240))
            with Image.open(Path(media, "screenshots/inbox.180x120.png")) as thumbnail:
                self.assertEqual(thumbnail.size, (180, 120))

            for url in ("/screenshots/", "/screenshots/wammu/"):
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertContains(response, 'href="/media/screenshots/inbox.png"')
                    self.assertContains(
                        response, 'src="/media/screenshots/inbox.180x120.png"'
                    )
            self.assertEqual(self.client.get("/screenshots/unknown/").status_code, 404)
