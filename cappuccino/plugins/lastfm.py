#  This file is part of cappuccino.
#
#  cappuccino is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  cappuccino is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with cappuccino.  If not, see <https://www.gnu.org/licenses/>.

import irc3
from aiohttp import ClientError
from irc3.plugins.command import command

from cappuccino.plugins import Plugin
from cappuccino.util.formatting import style, truncate_with_ellipsis

_API_URL = "https://ws.audioscrobbler.com/2.0/"
_API_ERROR_USER_NOT_FOUND = 6
_DB_KEY = "lastfm"
_MAX_TRACK_ARTIST_LEN = 32
_MAX_TRACK_TITLE_LEN = 75


class LastFMAPIError(Exception):
    def __init__(self, code: int | None, message: str):
        super().__init__(message)
        self.code = code


class LastFMMalformedResponseError(Exception):
    pass


class LastFMNotConfiguredError(Exception):
    pass


def _add_lastfm_suffix(irc_username: str, lastfm_username: str) -> str:
    if irc_username.lower() != lastfm_username.lower():
        return f"{irc_username} ({lastfm_username})"
    return irc_username


@irc3.plugin
class LastFM(Plugin):
    requires = ["irc3.plugins.command", "cappuccino.plugins.ircdb"]

    async def _api_call(self, method: str, **params) -> dict:
        api_key = self.config.get("api_key")
        if not api_key:
            self.logger.error("Missing last.fm API key")
            raise LastFMNotConfiguredError("Last.fm is not configured.")

        query = {"method": method, "api_key": api_key, "format": "json", **params}
        async with self._http.get(_API_URL, params=query) as response:
            try:
                payload = await response.json(content_type=None)
            except ValueError as exc:
                raise LastFMMalformedResponseError(
                    f"Malformed response from Last.fm (HTTP {response.status})."
                ) from exc

        if not isinstance(payload, dict):
            raise LastFMMalformedResponseError("Malformed response from Last.fm.")

        if "error" in payload:
            raise LastFMAPIError(
                payload.get("error"), payload.get("message", "Unknown Last.fm error.")
            )

        return payload

    async def _get_username(self, lastfm_username: str) -> str:
        payload = await self._api_call("user.getInfo", user=lastfm_username)

        try:
            return payload["user"]["name"]
        except (KeyError, TypeError) as exc:
            raise LastFMMalformedResponseError(
                "Malformed response from Last.fm."
            ) from exc

    async def _get_now_playing(self, lastfm_username: str) -> tuple[str, str] | None:
        payload = await self._api_call(
            "user.getRecentTracks", user=lastfm_username, limit=1
        )

        try:
            tracks = payload["recenttracks"]["track"]
            # A single track is returned as an object rather than a list.
            if isinstance(tracks, dict):
                tracks = [tracks]

            for track in tracks:
                if track.get("@attr", {}).get("nowplaying") == "true":
                    return track["artist"]["#text"], track["name"]
        except (KeyError, TypeError, AttributeError) as exc:
            raise LastFMMalformedResponseError(
                "Malformed response from Last.fm."
            ) from exc

        return None

    async def _set_lastfm_username(
        self, irc_username: str, lastfm_username: str
    ) -> str:
        """Verify and set a user's last.fm username."""
        try:
            lastfm_username = await self._get_username(lastfm_username)
        except LastFMAPIError as exc:
            if exc.code != _API_ERROR_USER_NOT_FOUND:
                raise

            return "That user doesn't appear to exist. Are you trying to trick me? :^)"
        else:
            self.bot.ircdb.set_user_value(irc_username, _DB_KEY, lastfm_username)
            return "Last.fm account linked successfully."

    @command(name="np", permission="view", aliases=["lastfm"])
    async def now_playing(self, mask, target, args):
        """View currently playing track info.

        %%np [(-s | --set) <username> | <username>]
        """

        base_command = f"{self.bot.config.cmd}np"
        irc_target_username = args["<username>"] or mask.nick

        response = ""
        try:
            if args["--set"] or args["-s"]:
                return await self._set_lastfm_username(mask.nick, args["<username>"])

            lastfm_username = self.bot.ircdb.get_user_value(
                irc_target_username, _DB_KEY
            )

            if not lastfm_username:
                if irc_target_username == mask.nick:
                    response = (
                        f"You have not linked a Last.fm account."
                        f" Please do so with {base_command} --set <username>"
                    )
                else:
                    response = (
                        f"{irc_target_username} has not linked a Last.fm account."
                        f" Ask them to link one with {base_command} --set <username>"
                    )
            else:
                try:
                    lastfm_username = await self._get_username(lastfm_username)
                except LastFMAPIError as exc:
                    if exc.code != _API_ERROR_USER_NOT_FOUND:
                        raise

                    if irc_target_username == mask.nick:
                        response = (
                            f"Your Last.fm account appears to no longer exist."
                            f" Please link a new one with {base_command} --set <username>"
                        )
                    else:
                        possessive_nick = (
                            f"{irc_target_username}'"
                            if irc_target_username.endswith("s")
                            else f"{irc_target_username}'s"
                        )
                        response = (
                            f"{possessive_nick} last.fm account appears to no longer exist."
                            f" Ask them to link a new one with {base_command} --set <username>"
                        )
                else:
                    name_tag = _add_lastfm_suffix(irc_target_username, lastfm_username)
                    current_track = await self._get_now_playing(lastfm_username)

                    if not current_track:
                        response = f"{name_tag} is not listening to anything right now."
                    else:
                        artist, title = current_track
                        artist = truncate_with_ellipsis(
                            artist.strip(), _MAX_TRACK_ARTIST_LEN
                        )
                        title = truncate_with_ellipsis(
                            title.strip(), _MAX_TRACK_TITLE_LEN
                        )

                        artist = style(artist, bold=True)
                        title = style(title, bold=True)

                        track_info = f"{title} by {artist}"
                        response = f"{name_tag} is now playing {track_info}"
        except (
            ClientError,
            TimeoutError,
            LastFMAPIError,
            LastFMMalformedResponseError,
            LastFMNotConfiguredError,
        ) as exc:
            response = style(str(exc) or "Request to Last.fm timed out.", bold=True)

        return response
