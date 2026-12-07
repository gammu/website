"""Tests for news rendering and feeds."""

from datetime import timedelta
from xml.etree import ElementTree as ET

from django.contrib.auth.models import User
from django.contrib.sites.models import Site
from django.test import TestCase
from django.utils import timezone

from news.models import Category, Entry
from wammu.helpers import render_markdown


class NewsTest(TestCase):
    def test_github_urls_are_linked_in_markdown(self):
        url = "https://github.com/gammu/python-gammu/pull/123"
        rendered = render_markdown(
            f"Bare {url}. Existing [{url}]({url}) and <{url}>.",
        )

        self.assertEqual(rendered.count(f'href="{url}"'), 3)
        self.assertIn(f'<a href="{url}">{url}</a>.', rendered)

    @classmethod
    def setUpTestData(cls):
        Site.objects.create(name="Wammu", domain="testserver")
        author = User.objects.create_user(username="news", email="news@example.com")
        category = Category.objects.create(title="Gammu", slug="gammu")
        now = timezone.now()
        cls.newest = Entry.objects.create(
            author=author,
            title="New release",
            slug="new-release",
            body="The **latest** news.",
            pub_date=now,
        )
        cls.newest.categories.add(category)
        Entry.objects.create(
            author=author,
            title="Older release",
            slug="older-release",
            body="An older announcement.",
            pub_date=now - timedelta(days=1),
        )

    def test_news_index_category_and_article(self):
        response = self.client.get("/news/")
        self.assertContains(response, "New release")
        self.assertContains(response, "Older release")
        self.assertLess(
            response.content.index(b"New release"),
            response.content.index(b"Older release"),
        )

        response = self.client.get("/news/gammu/")
        self.assertContains(response, "New release")
        self.assertNotContains(response, "Older release")

        response = self.client.get(self.newest.get_absolute_url())
        self.assertContains(response, "The <strong>latest</strong> news.")
        self.assertEqual(self.client.get("/news/unknown/").status_code, 404)

    def test_rss_and_atom_publish_newest_news_first(self):
        urls = (
            ("/news/rss/", "channel/item/title"),
            (
                "/news/atom/",
                "{http://www.w3.org/2005/Atom}entry/{http://www.w3.org/2005/Atom}title",
            ),
        )
        for url, title_path in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                root = ET.fromstring(response.content)
                self.assertEqual(
                    [(title.text or "").strip() for title in root.findall(title_path)],
                    ["New release", "Older release"],
                )
