import asyncio
from http import HTTPStatus

import pytest
import pytest_check as check
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from msgspec import json
from sqlalchemy import func, select

from cappuccino.db.models.ircdb import Channel, User
from cappuccino.plugins.ircdb import IrcDB

PLUGINS = ["cappuccino.plugins.ircdb"]


@pytest.fixture
def bot(make_bot):
    return make_bot(PLUGINS)


def test_set_user_value(bot):
    bot.ircdb.set_user_value("dbuser", "lastfm", "testaccount")
    assert bot.ircdb.get_user_value("dbuser", "lastfm") == "testaccount"


def test_set_user_value_upsert(bot):
    bot.ircdb.set_user_value("upsertuser", "lastfm", "original")
    bot.ircdb.set_user_value("upsertuser", "lastfm", "updated")
    assert bot.ircdb.get_user_value("upsertuser", "lastfm") == "updated"


def test_set_user_value_case_insensitive_upsert(bot, db_session):
    bot.ircdb.set_user_value("Foo", "lastfm", "a")
    bot.ircdb.set_user_value("foo", "lastfm", "b")

    assert bot.ircdb.get_user_value("FOO", "lastfm") == "b"

    rows = db_session.scalars(select(User).where(func.lower(User.nick) == "foo")).all()
    assert len(rows) == 1
    assert rows[0].nick == "Foo"


def test_set_channel_value_case_insensitive_upsert(bot, db_session):
    bot.ircdb.set_channel_value("#CapsChannel", "ai_enabled", value=True)
    bot.ircdb.set_channel_value("#capschannel", "ai_enabled", value=False)

    assert bot.ircdb.get_channel_value("#CAPSCHANNEL", "ai_enabled") is False

    rows = db_session.scalars(
        select(Channel).where(func.lower(Channel.name) == "#capschannel")
    ).all()
    assert len(rows) == 1
    assert rows[0].name == "#CapsChannel"


def test_del_user_value(bot):
    bot.ircdb.set_user_value("deluser", "lastfm", "todelete")
    bot.ircdb.del_user_value("deluser", "lastfm")
    assert bot.ircdb.get_user_value("deluser", "lastfm") is None


def test_get_user_value_missing(bot):
    assert bot.ircdb.get_user_value("nosuchuser", "lastfm") is None


def test_json_dump_includes_set_values(bot):
    bot.ircdb.set_user_value("jsonuser", "lastfm", "scrobbler")
    bot.ircdb.set_user_value("jsonuser", "dtops", ["http://dt.local/screenshot"])

    data = json.decode(bot.get_plugin(IrcDB)._build_json())  # noqa: SLF001
    user = next(user for user in data if user["nick"] == "jsonuser")

    check.equal(user["lastfm"], "scrobbler")
    check.equal(user["dtops"], ["http://dt.local/screenshot"])


def test_json_dump_excludes_null_fields(bot):
    bot.ircdb.set_user_value("nulluser", "lastfm", "scrobbler")

    data = json.decode(bot.get_plugin(IrcDB)._build_json())  # noqa: SLF001
    user = next(user for user in data if user["nick"] == "nulluser")

    assert "dtops" not in user


def test_json_dump_last_seen_is_timestamp(bot):
    bot.ircdb.set_user_value("tsuser", "lastfm", "scrobbler")

    data = json.decode(bot.get_plugin(IrcDB)._build_json())  # noqa: SLF001
    user = next(user for user in data if user["nick"] == "tsuser")

    assert isinstance(user["last_seen"], float)


def test_http_server(bot):
    bot.ircdb.set_user_value("serveruser", "lastfm", "scrobbler")
    plugin = bot.get_plugin(IrcDB)

    async def _run():
        app = web.Application()
        app.router.add_get("/", plugin._json_handler)  # noqa: SLF001
        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/")
            assert resp.status == HTTPStatus.OK
            assert resp.content_type == "application/json"
            data = await resp.json()
            user = next(user for user in data if user["nick"] == "serveruser")
            assert user["lastfm"] == "scrobbler"

    asyncio.run(_run())
