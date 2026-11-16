from datetime import date

from django.core.management.base import BaseCommand

from members.models import Department, Member, Transfer

FIRST = ['Grace', 'John', 'Mary', 'Peter', 'Esther', 'David', 'Ruth', 'Samuel',
         'Faith', 'Joseph', 'Mercy', 'Daniel']
LAST = ['Mwangi', 'Otieno', 'Wanjiku', 'Kamau', 'Achieng', 'Kiptoo', 'Nyambura', 'Omondi']
AREAS = ['Kasarani', 'Embakasi', 'Kileleshwa', 'Rongai', 'Ruaka', 'Githurai', 'South B', 'Kahawa']
STATUSES = ['active'] * 7 + ['inactive', 'transferred']


class Command(BaseCommand):
    help = 'Create 24 sample church members for testing (safe to run more than once).'

    def handle(self, *args, **options):
        departments = list(Department.objects.all())
        created = 0
        for i in range(24):
            phone = f'07{10000000 + i * 137:08d}'
            member_obj, was_created = Member.objects.get_or_create(
                phone=phone,
                defaults={
                    'first_name': FIRST[i % len(FIRST)],
                    'last_name': LAST[(i * 3) % len(LAST)],
                    'gender': 'F' if FIRST[i % len(FIRST)] in
                              ('Grace', 'Mary', 'Esther', 'Ruth', 'Faith', 'Mercy') else 'M',
                    'date_of_birth': date(1960 + (i * 7) % 45, 1 + i % 12, 1 + (i * 5) % 28),
                    'marital_status': ['single', 'married', 'married', 'widowed'][i % 4],
                    'joined_date': date(2010 + i % 12, 1 + (i * 5) % 12, 1 + (i * 3) % 28),
                    'residence': AREAS[i % len(AREAS)],
                    'status': STATUSES[i % len(STATUSES)],
                },
            )
            if was_created:
                created += 1
                member = member_obj
                if departments:
                    member.departments.add(departments[i % len(departments)],
                                           departments[(i * 2 + 1) % len(departments)])
                if member.status == 'transferred':
                    Transfer.objects.create(member=member, direction='out', church='Sample SDA Church, Mombasa',
                                            transfer_date=date(2026, 3, 1 + i % 28), reason='Relocated for work')
        self.stdout.write(self.style.SUCCESS(f'{created} sample members added.'))
