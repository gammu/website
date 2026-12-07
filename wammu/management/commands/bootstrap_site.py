"""Initialize the site records needed by a fresh database."""

from django.conf import settings
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand
from django.db import transaction

from downloads.models import PROGRAM_CHOICES
from news.models import Category


class Command(BaseCommand):
    help = "Create missing product news categories and sites for allowed hostnames."

    @transaction.atomic
    def handle(self, *args, **options):
        for slug, title in PROGRAM_CHOICES:
            Category.objects.get_or_create(
                slug=slug,
                defaults={"title": title, "description": f"{title} news"},
            )

        for host in settings.ALLOWED_HOSTS:
            domain = host.lower().rstrip(".")
            if domain and not domain.startswith((".", "*")):
                Site.objects.get_or_create(domain=domain, defaults={"name": domain})
