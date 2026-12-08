"""Tests for sitemaps."""

import os
from runpy import run_module
from unittest.mock import patch
from xml.etree import ElementTree as ET

from django.contrib.auth.models import User
from django.contrib.sites.models import Site
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils.translation import override

from news.models import Category


class ContainerSettingsTest(SimpleTestCase):
    def test_requires_a_runtime_secret(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            self.assertRaisesMessage(ImproperlyConfigured, "Set DJANGO_SECRET_KEY."),
        ):
            run_module("container_settings")

    def test_sqlite_and_plain_http_defaults(self):
        with patch.dict(
            os.environ, {"DJANGO_SECRET_KEY": "container-test-key"}, clear=True
        ):
            settings = run_module("container_settings")

        self.assertFalse(settings["DEBUG"])
        self.assertFalse(settings["SESSION_COOKIE_SECURE"])
        self.assertIsNone(settings["SECURE_PROXY_SSL_HEADER"])
        self.assertNotIn("debug_toolbar", settings["INSTALLED_APPS"])
        self.assertEqual(settings["DATABASES"]["default"]["NAME"], "/data/db/wammu.db")

    def test_postgresql_and_https_proxy_settings(self):
        environment = {
            "DJANGO_SECRET_KEY": "container-test-key",
            "DJANGO_ALLOWED_HOSTS": "wammu.eu cs.wammu.eu",
            "DJANGO_CSRF_TRUSTED_ORIGINS": "https://wammu.eu",
            "WAMMU_HTTPS": "1",
            "WAMMU_DB_ENGINE": "postgresql",
            "WAMMU_DB_HOST": "database",
            "WAMMU_DB_NAME": "wammu",
            "WAMMU_DB_USER": "django",
            "WAMMU_DB_PASSWORD": "test-password",
        }
        with patch.dict(os.environ, environment, clear=True):
            settings = run_module("container_settings")

        self.assertEqual(
            settings["ALLOWED_HOSTS"],
            ["localhost", "127.0.0.1", "wammu.eu", "cs.wammu.eu"],
        )
        self.assertEqual(settings["CSRF_TRUSTED_ORIGINS"], ["https://wammu.eu"])
        self.assertTrue(settings["SESSION_COOKIE_SECURE"])
        self.assertTrue(settings["CSRF_COOKIE_SECURE"])
        self.assertEqual(
            settings["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https")
        )
        self.assertEqual(
            settings["DATABASES"]["default"],
            {
                "ENGINE": "django.db.backends.postgresql",
                "PORT": "5432",
                "HOST": "database",
                "NAME": "wammu",
                "USER": "django",
                "PASSWORD": "test-password",
            },
        )

    def test_postgresql_requires_connection_settings(self):
        environment = {
            "DJANGO_SECRET_KEY": "container-test-key",
            "WAMMU_DB_ENGINE": "postgresql",
        }
        with (
            patch.dict(os.environ, environment, clear=True),
            self.assertRaisesMessage(
                ImproperlyConfigured,
                "Set WAMMU_DB_NAME, WAMMU_DB_USER, WAMMU_DB_PASSWORD, WAMMU_DB_HOST.",
            ),
        ):
            run_module("container_settings")

    def test_health_endpoint_checks_host_without_accessing_the_database(self):
        with self.settings(ALLOWED_HOSTS=["127.0.0.1"]):
            response = self.client.get("/healthz", headers={"host": "127.0.0.1"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Content-Type"], "text/plain")
            self.assertEqual(response.content, b"ok\n")
            rejected = self.client.get("/healthz", headers={"host": "example.org"})
            self.assertEqual(rejected.status_code, 400)


class BootstrapSiteTest(TestCase):
    def test_creates_missing_records_and_preserves_existing_records(self):
        Category.objects.create(slug="gammu", title="Existing title")
        Site.objects.create(domain="wammu.eu", name="Existing site")

        with self.settings(
            ALLOWED_HOSTS=["wammu.eu", "CS.WAMMU.EU", ".example.org", "*"]
        ):
            call_command("bootstrap_site")
            call_command("bootstrap_site")

        self.assertEqual(Category.objects.get(slug="gammu").title, "Existing title")
        self.assertEqual(Category.objects.get(slug="wammu").title, "Wammu")
        self.assertEqual(
            Category.objects.get(slug="python-gammu").title, "python-gammu"
        )
        self.assertEqual(Site.objects.get(domain="wammu.eu").name, "Existing site")
        self.assertTrue(Site.objects.filter(domain="cs.wammu.eu").exists())
        self.assertFalse(Site.objects.filter(domain__in=[".example.org", "*"]).exists())

    def test_product_pages_work_before_the_first_release_is_imported(self):
        call_command("bootstrap_site")
        for url in (
            "/gammu/",
            "/wammu/?version=1.0",
            "/python-gammu/",
            "/libgammu/",
            "/smsd/",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

        self.assertContains(
            self.client.get("/wammu/?version=1.0"), "Thank you for using Wammu"
        )
        self.assertEqual(self.client.get("/api/pad/gammu.xml").status_code, 404)
        self.assertEqual(self.client.get("/api/pad/python-gammu.xml").status_code, 404)
        self.assertEqual(self.client.get("/api/doap/python-gammu.xml").status_code, 404)


class LegacyRedirectTest(TestCase):
    def test_retired_search_url_redirects_to_home(self):
        self.assertRedirects(self.client.get("/search/"), "/", status_code=301)

    def test_image_redirects_are_permanent_and_cacheable(self):
        for source, destination in (
            ("/favicon.ico", "/media/favicon.ico"),
            ("/wammu-32x32.png?v=2", "/static/images/wammu-32x32.png?v=2"),
            ("/screenshots/wammu.png", "/media/screenshots/wammu.png"),
            (
                "/screenshots/archive/image%3F%23.jpg?a=1&a=2",
                "/media/screenshots/archive/image%3F%23.jpg?a=1&a=2",
            ),
        ):
            with self.subTest(source=source):
                response = self.client.get(source)
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response.headers["Location"], destination)
                self.assertEqual(
                    response.headers["Cache-Control"], "public, max-age=2592000"
                )

    def test_only_legacy_screenshot_image_extensions_redirect(self):
        self.assertEqual(self.client.get("/screenshots/").status_code, 200)
        for source in ("/screenshots/wammu.jpeg", "/screenshots/wammu.PNG"):
            with self.subTest(source=source):
                response = self.client.get(source)
                self.assertEqual(response.headers["Location"], f"{source}/")
                self.assertNotIn("Cache-Control", response.headers)

    def test_documentation_redirects_go_directly_to_the_final_destination(self):
        for source, destination, status in (
            ("/docs/devel/docs/", "", 301),
            ("/docs/devel/docs/smsd/mysql.html", "smsd/mysql.html", 301),
            ("/docs/devel/python", "python/", 302),
            ("/docs/devel/python/old.html", "python/", 302),
            ("/docs/manual", "", 302),
            ("/docs/manual/", "", 302),
            ("/docs/manual/example/a%3F%23.html", "example/a%3F%23.html", 302),
            ("/docs/pdf/gammu.pdf", "gammu.pdf", 302),
            ("/docs/devel/api/", "c/api.html", 301),
            ("/docs/devel/api/group__Gammu.html", "c/api.html", 301),
            ("/docs/devel/internals", "internal/", 301),
            ("/docs/devel/internals/files.html", "internal/", 301),
        ):
            with self.subTest(source=source):
                response = self.client.get(f"{source}?lang=en&lang=cs")
                self.assertEqual(response.status_code, status)
                self.assertEqual(
                    response.headers["Location"],
                    f"https://docs.gammu.org/{destination}?lang=en&lang=cs",
                )


class SiteLocaleTest(TestCase):
    def test_site_domains_select_the_language(self):
        Site.objects.create(name="Wammu Czech", domain="cs.wammu.eu")
        with override("en"):
            localized = self.client.get("/", headers={"host": "cs.wammu.eu"})
            self.assertContains(localized, '<html lang="cs">')
            self.assertContains(localized, 'href="https://wammu.eu/"')

            fallback = self.client.get("/", headers={"host": "wammu.eu"})
            self.assertContains(fallback, '<html lang="en">')
            self.assertContains(fallback, 'href="https://cs.wammu.eu/"')


class SitemapTest(TestCase):
    def setUp(self):
        Site.objects.create(domain="testserver")

    def test_sitemaps(self):
        # Get root sitemap
        response = self.client.get("/sitemap.xml")
        self.assertContains(response, "<sitemapindex")

        # Parse it
        tree = ET.fromstring(response.content)
        sitemaps = tree.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}sitemap")
        for sitemap in sitemaps:
            location = sitemap.find("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
            response = self.client.get(location.text)
            self.assertContains(response, "<urlset")
            # Try if it's a valid XML
            ET.fromstring(response.content)

    def test_support_sitemap_uses_community_page(self):
        response = self.client.get("/sitemap-pages.xml")

        self.assertContains(response, "/support/community/")
        self.assertNotContains(response, "/support/lists/")
        self.assertNotContains(response, "/support/online/")

    def test_download_sitemap_uses_canonical_product_urls(self):
        response = self.client.get("/sitemap-pages.xml")
        self.assertEqual(response.status_code, 200)
        sitemap = ET.fromstring(response.content)
        locations = sitemap.findall(
            ".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
        )
        self.assertEqual(
            {location.text for location in locations if "/download" in location.text},
            {
                "http://testserver/download/gammu/",
                "http://testserver/download/python-gammu/",
                "http://testserver/download/wammu/",
            },
        )


class NavigationTest(TestCase):
    def test_retired_search_is_absent_from_footer_and_error_pages(self):
        Site.objects.create(domain="wammu.eu")
        Site.objects.create(domain="cs.wammu.eu")
        self.client.force_login(
            User.objects.create_user(username="staff", is_staff=True)
        )
        for host, forbidden, missing in (
            (
                "wammu.eu",
                "You do not have permission to view this page.",
                "The page you are looking for was not found.",
            ),
            (
                "cs.wammu.eu",
                "K zobrazení této stránky nemáte oprávnění.",
                "Požadovaná stránka nebyla nalezena.",
            ),
        ):
            with self.subTest(host=host):
                home = self.client.get("/", headers={"host": host})
                self.assertNotContains(home, 'href="/search/"')
                denied = self.client.get("/admin/auth/user/", headers={"host": host})
                self.assertContains(denied, forbidden, status_code=403)
                self.assertNotContains(denied, 'href="/search/"', status_code=403)
                not_found = self.client.get("/missing-page/", headers={"host": host})
                self.assertContains(not_found, missing, status_code=404)
                self.assertNotContains(not_found, 'href="/search/"', status_code=404)


class SupportPagesTest(TestCase):
    def test_documentation_and_contribution_pages_link_directly(self):
        call_command("bootstrap_site")
        links = {
            "/docs/": (
                'href="https://docs.gammu.org/">The Gammu Manual',
                'href="https://docs.gammu.org/faq/"><strong>Frequently Asked Questions',
            ),
            "/libgammu/": (
                'href="https://docs.gammu.org/c/api.html">API documentation',
                'href="https://docs.gammu.org/internal/">internal documentation',
            ),
            "/python-gammu/": (
                'href="https://docs.gammu.org/python/">API documentation',
                'href="https://docs.gammu.org/c/api.html">libGammu documentation',
            ),
            "/contribute/code/": (
                'href="https://docs.gammu.org/project/roadmap.html">roadmap',
                'href="https://github.com/gammu/gammu/actions">GitHub Actions',
            ),
            "/contribute/translate/": (
                'href="https://www.po4a.org/">po4a',
                'href="https://docs.weblate.org/en/latest/user/glossary.html">glossary',
            ),
        }
        for page, targets in links.items():
            with self.subTest(page=page):
                response = self.client.get(page)
                for target in targets:
                    self.assertContains(response, target)
                self.assertNotContains(response, 'href="/docs/devel/')
                self.assertNotContains(response, 'href="/docs/roadmap/"')
                self.assertNotContains(response, "https://docs.gammu.org//")

    def test_community_page(self):
        response = self.client.get("/support/community/")

        self.assertContains(
            response,
            "https://github.com/gammu/gammu/discussions",
        )
        self.assertContains(response, "/support/bugs/")
        self.assertContains(response, "/support/buy/")

    def test_pages_do_not_advertise_retired_channels(self):
        for page_url in (
            "/support/",
            "/support/community/",
            "/support/buy/",
            "/docs/",
            "/contribute/code/",
            "/contribute/wanted/",
            "/tools/",
        ):
            with self.subTest(page_url=page_url):
                rendered = self.client.get(page_url).content.decode().lower()
                for retired_channel in (
                    "mailing list",
                    "irc",
                    "jabber",
                    "freenode",
                    "sourceforge",
                    "stack overflow",
                    "/support/lists/",
                    "/support/online/",
                ):
                    self.assertNotIn(retired_channel, rendered)

    def test_legacy_community_urls_redirect_permanently(self):
        for legacy_url in ("/support/lists/", "/support/online/"):
            with self.subTest(legacy_url=legacy_url):
                self.assertRedirects(
                    self.client.get(legacy_url),
                    "/support/community/",
                    status_code=301,
                    fetch_redirect_response=False,
                )

    def test_private_vulnerability_reporting(self):
        response = self.client.get("/support/bugs/")

        self.assertContains(
            response,
            "https://github.com/gammu/gammu/security/advisories/new",
        )
        self.assertContains(
            response,
            "https://github.com/gammu/python-gammu/security/advisories/new",
        )
        self.assertContains(
            response,
            "Do not disclose security vulnerabilities in a public issue",
        )


class FrontendTest(TestCase):
    def test_first_party_frontend(self):
        response = self.client.get("/")

        self.assertContains(response, "/static/css/own.css")
        self.assertContains(response, "/static/js/init.js")
        self.assertContains(response, "/static/images/icons.svg")
        self.assertContains(response, "data-lightbox-dialog")
        self.assertContains(response, "data-menu", count=9)
        self.assertContains(response, '<article class="product-card', count=5)
        self.assertNotContains(response, "Not currently maintained")
        self.assertNotContains(response, "View details")

        for removed_integration in (
            "bootstrap",
            "crispy",
            "jquery",
            "colorbox",
            "font-awesome",
            "piwik",
            "piwik_download",
            "_paq",
            "stats.cihar.com",
        ):
            self.assertNotContains(response, removed_integration)

    def test_wammu_maintenance_status(self):
        Category.objects.create(
            title="Wammu",
            slug="wammu",
            description="Wammu news",
        )
        response = self.client.get("/wammu/")

        self.assertContains(response, "Wammu is not currently maintained.")
        self.assertContains(response, "current Python versions")
        self.assertContains(response, "current python-gammu")
        self.assertContains(response, "News archive")
        self.assertContains(response, "issues are not actively triaged")
