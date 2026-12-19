from tortoise import migrations
from tortoise.migrations import operations as ops
import datetime
from miyu_bot.bot.servers import Server
from tortoise import fields

class Migration(migrations.Migration):
    initial = True

    operations = [
        ops.CreateModel(
            name='Channel',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('timezone', fields.CharField(null=True, max_length=31)),
                ('language', fields.CharField(null=True, max_length=15)),
                ('loop', fields.IntField(null=True)),
                ('leaks', fields.BooleanField(null=True)),
                ('server', fields.IntEnumField(null=True, description='JP: 0\nEN: 1', enum_type=Server, generated=False)),
            ],
            options={'table': 'channel', 'app': 'models', 'pk_attr': 'id'},
            bases=['PreferenceScope'],
        ),
        ops.CreateModel(
            name='CollectionEntry',
            fields=[
                ('id', fields.IntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('user_id', fields.BigIntField(db_index=True)),
                ('server_id', fields.IntField()),
                ('gacha_id', fields.IntField()),
                ('table_rate_id', fields.IntField()),
                ('card_id', fields.IntField()),
                ('first_pulled', fields.IntField(default=0, db_default=0)),
                ('first_pulled_roll', fields.IntField(default=0, db_default=0)),
                ('counter', fields.IntField(default=0, db_default=0)),
            ],
            options={'table': 'collectionentry', 'app': 'models', 'unique_together': (('user_id', 'server_id', 'gacha_id', 'table_rate_id', 'card_id'),), 'pk_attr': 'id'},
            bases=['Model'],
        ),
        ops.CreateModel(
            name='CommandUsageCount',
            fields=[
                ('id', fields.IntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('guild_id', fields.BigIntField()),
                ('name', fields.CharField(max_length=31)),
                ('counter', fields.IntField(default=0, db_default=0)),
                ('date', fields.DateField(default=datetime.date.fromisoformat('2021-01-01'), db_default=datetime.date.fromisoformat('2021-01-01'))),
            ],
            options={'table': 'commandusagecount', 'app': 'models', 'unique_together': (('guild_id', 'name', 'date'),), 'pk_attr': 'id'},
            bases=['Model'],
        ),
        ops.CreateModel(
            name='GachaState',
            fields=[
                ('id', fields.IntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('user_id', fields.BigIntField()),
                ('server_id', fields.IntField()),
                ('gacha_id', fields.IntField()),
                ('pity_counter', fields.IntField(default=0, db_default=0)),
                ('total_counter', fields.IntField(default=0, db_default=0)),
                ('total_roll_counter', fields.IntField(default=0, db_default=0)),
            ],
            options={'table': 'gachastate', 'app': 'models', 'unique_together': (('user_id', 'server_id', 'gacha_id'),), 'pk_attr': 'id'},
            bases=['Model'],
        ),
        ops.CreateModel(
            name='GeneralUsageCount',
            fields=[
                ('id', fields.IntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('name', fields.TextField(unique=False)),
                ('date', fields.DateField()),
                ('counter', fields.IntField(default=0, db_default=0)),
            ],
            options={'table': 'generalusagecount', 'app': 'models', 'unique_together': (('name', 'date'),), 'pk_attr': 'id'},
            bases=['Model'],
        ),
        ops.CreateModel(
            name='Guild',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('timezone', fields.CharField(null=True, max_length=31)),
                ('language', fields.CharField(null=True, max_length=15)),
                ('prefix', fields.CharField(null=True, max_length=63)),
                ('server', fields.IntEnumField(null=True, description='JP: 0\nEN: 1', enum_type=Server, generated=False)),
            ],
            options={'table': 'guild', 'app': 'models', 'pk_attr': 'id'},
            bases=['PreferenceScope'],
        ),
        ops.CreateModel(
            name='User',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('timezone', fields.CharField(null=True, max_length=31)),
                ('language', fields.CharField(null=True, max_length=15)),
                ('prefix', fields.CharField(null=True, max_length=63)),
                ('leaks', fields.BooleanField(null=True)),
                ('server', fields.IntEnumField(null=True, description='JP: 0\nEN: 1', enum_type=Server, generated=False)),
            ],
            options={'table': 'user', 'app': 'models', 'pk_attr': 'id'},
            bases=['PreferenceScope'],
        ),
    ]
