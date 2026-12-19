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
    market = CharField(default="BR", index=True)      # 'BR' | 'US'
    asset = CharField(null=True, index=True)
    segment = CharField(null=True)
    company = CharField(null=True)
    news_type = CharField(null=True)
    category = CharField(null=True, index=True)
    instrument = CharField(null=True)
    is_correction = BooleanField(default=False)
    form_type = CharField(null=True, index=True)      # e.g. '8-K', '10-Q', '4'
    items = CharField(null=True)                      # e.g. '2.02,9.01'
    cik = CharField(null=True, index=True)
    accession = CharField(null=True, index=True)
    tz = CharField(default="America/Sao_Paulo")

    class Meta:
        indexes = (
            (('asset', 'published_at'), False),
            (('market', 'published_at'), False),
        )


class SecCompany(BaseModel):
    cik = CharField(primary_key=True)                 # 10-digit zero-padded CIK
    ticker = CharField(index=True)                    # Uppercase ticker e.g. 'AAPL'
    name = CharField()
    exchange = CharField(null=True)
    updated_at = DateTimeField(default=datetime.datetime.now)


class InsiderTrade(BaseModel):
    accession = CharField(index=True)
    cik = CharField(index=True)
    ticker = CharField(index=True)
    insider_name = CharField()
    insider_role = CharField(null=True)
    transaction_code = CharField()                    # 'P', 'S', 'A', 'M', 'F', etc.
    shares = FloatField()
    price = FloatField(null=True)
    value_usd = FloatField(null=True)
    trade_date = CharField(null=True, index=True)     # 'YYYY-MM-DD'
    is_10b5_1 = BooleanField(default=False)
    fetched_at = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = (
            (('accession', 'insider_name', 'transaction_code', 'trade_date', 'shares'), True),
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

class Provento(BaseModel):
    ticker = CharField(index=True)          # e.g. 'PETR4.SA', 'HGLG11.SA'
    asset_root = CharField(index=True)      # 4-char root e.g. 'PETR', 'HGLG'
    kind = CharField()                      # 'DIVIDENDO' | 'JCP' | 'RENDIMENTO' | 'OTHER'
    value_gross = FloatField()
    value_net = FloatField()                # 0.85 * gross for JCP, else gross
    data_com = CharField(index=True)        # 'YYYY-MM-DD'
    pay_date = CharField(null=True)         # 'YYYY-MM-DD'
    source = CharField(default="fundamentus")
    fetched_at = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = (
            (('ticker', 'kind', 'data_com', 'value_gross'), True),
        )
