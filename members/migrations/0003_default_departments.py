from django.db import migrations

DEFAULTS = [
    ('Sabbath School', 'Weekly Sabbath School classes'),
    ("Youth Ministry", 'Adventist Youth (AY)'),
    ("Women's Ministry", 'Ministry for the women of the church'),
    ("Men's Ministry", 'Ministry for the men of the church'),
    ("Children's Ministry", 'Ministry for children'),
    ('Pathfinders', 'Pathfinder club'),
    ('Deacons and Deaconesses', 'Church service and order'),
    ('Music Ministry', 'Choirs and singing groups'),
    ('Personal Ministries', 'Outreach and evangelism'),
]


def add_defaults(apps, schema_editor):
    Department = apps.get_model('members', 'Department')
    for name, description in DEFAULTS:
        Department.objects.get_or_create(name=name, defaults={'description': description})


class Migration(migrations.Migration):

    dependencies = [
        ('members', '0002_departments_and_transfers'),
    ]

    operations = [
        migrations.RunPython(add_defaults, migrations.RunPython.noop),
    ]
