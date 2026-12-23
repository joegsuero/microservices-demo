from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('customers', '0001_initial')]
    operations = [
        migrations.RenameField('customer', 'password_hash', 'password'),
        # As wide as the contract says, which is what Django's own users have.
        migrations.AlterField('customer', 'password',
                              models.CharField(default='', max_length=128)),
    ]
