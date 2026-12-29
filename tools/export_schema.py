"""Use in-memory metadata only. Never connect to an existing installation."""
from pathlib import Path
import sys
import inspect
from sqlalchemy.dialects import mysql

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root / "backend"))
from app import create_app
from app.config import Config
from app.extensions import db


class Docs(Config):
    APP_ENV = "testing"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    MIGRATION_ONLY = True
    AUTO_CREATE_TABLES = SEED_DEMO = PERSIST_DEMO_STATE = False
    RATELIMIT_STORAGE_URI = "memory://"


app = create_app(Docs)
routes = []
for rule in app.url_map.iter_rules():
    if rule.rule.startswith("/api/v1/"):
        resource = app.view_functions[rule.endpoint].view_class
        for method in rule.methods - {"HEAD","OPTIONS"}:
            location = Path(inspect.getfile(resource)).relative_to(root).as_posix()
            target = resource.__name__+"."+method.lower()
            routes.append((rule.rule,method,location,target))
report = ["# V2.1 接口与后端代码索引","",f"依据 Flask 已注册的 {len(routes)} 个方法与路径组合生成。省略自动处理的 HEAD 和 OPTIONS。示例请求见 [全流程契约测试](../backend/integration_tests/test_all_api_contracts.py)。","",
    "|请求方法|路径|处理函数|","|---|---|---|"]
for url,method,file,target in sorted(routes):
    report.append(f"|{method}|{url.replace('<','{').replace('>','}')}|[{target}](../{file})|")
(root/"docs/接口路由清单.md").write_text("\n".join(report)+"\n","utf8")
tables = db.metadata.sorted_tables
report = ["# V2.1 数据表与字段索引","",f"根据 SQLAlchemy 元数据生成，共 {len(tables)} 张表。物理建库和升级以 [迁移链](../backend/migrations/versions) 为准，索引与约束应随迁移核查。",""]
for table in tables:
    report.extend([f"## {table.name}","","|字段|MySQL 类型|可空|主键或外键|","|---|---|---|---|"])
    for f in table.columns:
        keys = [fk.target_fullname for fk in f.foreign_keys]
        if f.primary_key:
            keys.append("PK")
        report.append(f"|{f.name}|{f.type.compile(dialect=mysql.dialect())}|{'是' if f.nullable else '否'}|{', '.join(keys)}|")
    report.append("")
(root/"docs/数据表清单.md").write_text("\n".join(report).rstrip()+"\n","utf8")
print(len(routes),"routes",len(tables),"tables")
