import datetime

from django.core.management.base import BaseCommand
from django.utils import timezone

from attendance.models import AttendanceRecord, Session
from members.models import Member

NOTE = 'Sample data'

# The phone numbers that seed_members gives its sample members. Members you registered yourself are left alone.
SAMPLE_PHONES = [f'07{10000000 + i * 137:08d}' for i in range(24)]


class Command(BaseCommand):
    help = ('Create 8 sample Sabbath services with attendance, for testing. '
            'Uses only the sample members made by seed_members, never members you registered yourself.')

    def handle(self, *args, **options):
        if Session.objects.filter(notes=NOTE).exists():
            self.stdout.write('Sample attendance is already there. Nothing added.')
            return
        members = list(Member.objects.filter(status='active', phone__in=SAMPLE_PHONES).order_by('pk'))
        if not members:
            self.stdout.write(self.style.ERROR(
                'No active sample members found. Run "python manage.py seed_members" first '
                '(or you may have removed them with clear_sample_data).'))
            return

        today = timezone.localdate()
        last_sabbath = today - datetime.timedelta(days=(today.weekday() - 5) % 7)   # most recent Saturday
        first_date = last_sabbath - datetime.timedelta(weeks=7)
        for member in members:                    # sample members must have joined before the first service
            if member.joined_date > first_date:
                member.joined_date = first_date - datetime.timedelta(days=365)
                member.save(update_fields=['joined_date'])

        for week in range(8):                     # week 0 is the oldest
            date = last_sabbath - datetime.timedelta(weeks=7 - week)
            session = Session.objects.create(kind='service', date=date, visitors=(week * 3) % 7,
                                             notes=NOTE, finalised=True, finalised_at=timezone.now())
            for i, member in enumerate(members):
                if member.joined_date > date:
                    continue
                if i == 0 and week >= 3:          # the first member stops attending: appears on the follow-up list
                    continue
                if (i * 3 + week * 5) % 7 == 0:   # a few absences here and there
                    continue
                AttendanceRecord.objects.create(session=session, member=member)
        self.stdout.write(self.style.SUCCESS(
            '8 sample Sabbath services added. The first member has stopped attending, so they show on the follow-up list.'))
