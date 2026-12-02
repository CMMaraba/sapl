import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('norma', '0046_modern_system_runtime')]

    operations = [
        migrations.CreateModel(
            name='PublicacaoOficialAnexada',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('provedor', models.CharField(max_length=16)),
                ('codigo', models.CharField(max_length=8)),
                ('registrada_em', models.DateTimeField(auto_now_add=True)),
                ('norma', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name='+', to='norma.normajuridica')),
            ],
            options={
                'default_permissions': (),
                'constraints': [models.UniqueConstraint(fields=('norma', 'provedor', 'codigo'),
                                                        name='norma_publicacao_oficial_unica')],
            },
        ),
    ]
