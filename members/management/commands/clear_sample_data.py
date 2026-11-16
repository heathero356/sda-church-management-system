from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from attendance.models import Session
from finance.models import Contribution, MpesaPayment
from members.models import Member

# The phone numbers that seed_members gives its 24 sample members
SAMPLE_PHONES = [f'07{10000000 + i * 137:08d}' for i in range(24)]


class Command(BaseCommand):
    help = ('Remove the sample members, giving records and M-Pesa payments created by the seed commands. '
            'Members you registered yourself, and all user accounts, are left alone.')

    def add_arguments(self, parser):
        parser.add_argument('--keep', type=int, default=0,
                            help='How many sample members to keep (the first ones, SDA-0001 onwards). Default 0.')
        parser.add_argument('--yes', action='store_true', help='Do not ask for confirmation.')

    def handle(self, *args, **options):
        sample = list(Member.objects.filter(phone__in=SAMPLE_PHONES).order_by('pk'))
        keep = max(options['keep'], 0)
        kept, removed = sample[:keep], sample[keep:]

        gifts = Contribution.objects.filter(
            Q(notes='Sample data') | Q(mpesa_code__startswith='SEED') | Q(member__in=removed))
        payments = MpesaPayment.objects.filter(
            Q(transaction_code__startswith='SEED') | Q(contribution__in=gifts))

        self.stdout.write(f'Sample members found: {len(sample)}')
        self.stdout.write(f'  keep:   {len(kept)}')
        self.stdout.write(f'  remove: {len(removed)}')
        sessions = Session.objects.filter(notes='Sample data')
        self.stdout.write(f'Giving records to remove:   {gifts.count()}')
        self.stdout.write(f'M-Pesa payments to remove:  {payments.count()}')
        self.stdout.write(f'Sample attendance sessions to remove: {sessions.count()}')
        if not (removed or gifts.exists() or payments.exists() or sessions.exists()):
            self.stdout.write('Nothing to remove.')
            return

        if not options['yes'] and input('Type yes to continue: ').strip().lower() != 'yes':
            self.stdout.write('Cancelled. Nothing was changed.')
            return

        with transaction.atomic():
            sessions.delete()          # their attendance records go with them
            payments.delete()
            gifts.delete()
            for member in removed:
                member.delete()
        self.stdout.write(self.style.SUCCESS('Done. Sample data removed.'))
