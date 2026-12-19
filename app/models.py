from peewee import BooleanField, Model, CharField, DateTimeField, FloatField, TextField
from .database import db
import datetime

class BaseModel(Model):
    class Meta:
        database = db

class News(BaseModel):
    title = CharField()
    link = CharField(unique=True)
    published_at = DateTimeField(default=datetime.datetime.now)
    source = CharField()
    asset = CharField(null=True, index=True)
    segment = CharField(null=True)
    company = CharField(null=True)
    news_type = CharField(null=True)
    category = CharField(null=True, index=True)
    instrument = CharField(null=True)
    is_correction = BooleanField(default=False)

    class Meta:
        indexes = (
            (('asset', 'published_at'), False),
        )

class IndexComposition(BaseModel):
    index_name = CharField()  # e.g., 'IBOV', 'IFIX'
    ticker = CharField()
    weight = FloatField()
    last_updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = (
            (('index_name', 'ticker'), True),
        )

class ParsedMetricsCache(BaseModel):
    ticker = CharField(unique=True)
    data = TextField()
    last_updated = DateTimeField(default=datetime.datetime.now)

class NewsFetchLog(BaseModel):
    fetch_date = CharField(unique=True)  # 'YYYY-MM-DD'
    fetched_at = DateTimeField(default=datetime.datetime.now)
