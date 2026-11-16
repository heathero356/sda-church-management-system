from django.db import migrations

DEFAULTS = [
    ('Tithe', 'TITHE'),
    ('Combined Offering', 'OFFERING'),
    ('Local Church Budget', 'BUDGET'),
    ('Sabbath School Offering', 'SS'),
    ('Thanksgiving Offering', 'THANKS'),
    ('Building Fund', 'BUILDING'),
    ('Other', 'OTHER'),
]


def add_defaults(apps, schema_editor):
    Category = apps.get_model('finance', 'Category')
    for name, code in DEFAULTS:
        Category.objects.get_or_create(code=code, defaults={'name': name})


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(add_defaults, migrations.RunPython.noop),
    ]
