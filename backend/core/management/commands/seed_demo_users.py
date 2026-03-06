from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from core.models import Agent, Tenant, UserProfile


class Command(BaseCommand):
    help = "Create or update demo users for local CRM testing."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            default="Admin123!",
            help="Password applied to all demo users (default: Admin123!)",
        )

    def handle(self, *args, **options):
        password = options["password"]
        tenant, _ = Tenant.objects.get_or_create(
            slug="default",
            defaults={"name": "Default Tenant", "country": "China", "active": True},
        )
        agent, _ = Agent.objects.get_or_create(
            tenant=tenant,
            name="Demo Agent",
            defaults={
                "status": "active",
                "country": "China",
                "region": "上海",
                "service_responsibility": "agent",
                "role_type": "full",
            },
        )

        users = [
            ("admin", "admin", True, True, None),
            ("xinnai", "xinnai", True, True, None),
            ("engineer", "engineer", False, False, None),
            ("cs", "cs", False, False, None),
            ("agent", "agent", False, False, agent),
        ]

        for username, role, is_staff, is_superuser, bound_agent in users:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"email": f"{username}@local.test"},
            )
            user.is_active = True
            user.is_staff = is_staff
            user.is_superuser = is_superuser
            user.set_password(password)
            user.save()

            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.tenant = tenant
            profile.role = role
            profile.agent = bound_agent
            profile.save()

            action = "created" if created else "updated"
            self.stdout.write(f"{action}: {username} ({role})")

        self.stdout.write(self.style.SUCCESS("demo users ready"))
