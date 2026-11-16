import datetime
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from finance import services
from finance.models import Category, Contribution
from members.models import Member

SAMPLE_NOTE = 'Sample data'


class Command(BaseCommand):
    help = 'Create sample giving records and M-Pesa payments for testing. Run seed_members first.'

    def handle(self, *args, **options):
        if Contribution.objects.filter(notes=SAMPLE_NOTE).exists():
            self.stdout.write('Sample giving data is already there. Nothing added.')
            return
        members = list(Member.objects.filter(status='active')[:15])
        if not members:
            self.stdout.write(self.style.ERROR('No active members found. Run "python manage.py seed_members" first.'))
            return

        tithe = Category.objects.get(code='TITHE')
        offering = Category.objects.get(code='OFFERING')
        thanks = Category.objects.get(code='THANKS')
        today = timezone.localdate()

        count = 0
        for i, member in enumerate(members):
            for months_ago in range(3):
                day = (today.replace(day=1) - datetime.timedelta(days=30 * months_ago)).replace(day=5 + i % 20)
                if day > today:
                    day = today
                Contribution.objects.create(member=member, category=tithe, amount=Decimal(1000 + 250 * (i % 6)),
                                            date_given=day, notes=SAMPLE_NOTE)
                Contribution.objects.create(member=member, category=offering, amount=Decimal(100 + 50 * (i % 4)),
                                            date_given=day, notes=SAMPLE_NOTE)
                count += 2
            if i % 4 == 0:
                Contribution.objects.create(member=member, category=thanks, amount=Decimal(500),
                                            date_given=today, notes=SAMPLE_NOTE)
                count += 1

        # M-Pesa payments: three that match by themselves, four that need the Treasurer
        when = timezone.now() - datetime.timedelta(days=2)
        auto = [(members[0], 'TITHE', 1500), (members[1], 'OFFERING', 300), (members[2], 'TITHE', 2000)]
        for n, (member, ref, amount) in enumerate(auto):
            services.record_mpesa_payment(f'SEED000{n}AA', member.phone, Decimal(amount), when,
                                          payer_name=member.full_name, account_reference=ref)
        waiting = [('SEED0010BB', '0799000111', 700, 'TITHE', 'Unknown Sender'),     # phone not on file
                   ('SEED0011BB', members[3].phone, 400, '', members[3].full_name),  # no reference
                   ('SEED0012BB', members[4].phone, 250, 'HOLIDAY', members[4].full_name),  # bad reference
                   ('SEED0013BB', '', 1000, 'TITHE', 'Paid at the till')]            # no phone
        for code, phone, amount, ref, name in waiting:
            services.record_mpesa_payment(code, phone, Decimal(amount), when, payer_name=name, account_reference=ref)

        self.stdout.write(self.style.SUCCESS(
            f'{count} sample giving records and 7 M-Pesa payments added (4 need matching).'))
