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

import random

import irc3
from aiohttp import ClientError
from irc3.plugins.command import command

from cappuccino.plugins import Plugin


@irc3.plugin
class CatFacts(Plugin):
    requires = ["irc3.plugins.command"]

    def __init__(self, bot):
        super().__init__(bot)
        self._cache: list[str] = []

    def after_reload(self):
        self._cache.clear()

    async def _get_cat_fact(self) -> str:
        if not self._cache:
            self.logger.debug("Fetching cat facts.")
            limit = self.config.get("limit", 1000)
            max_length = self.config.get("max_length", 200)
            api_url = self.config.get("api_url", "https://catfact.ninja/facts")
            request_parameters = {"limit": limit}
            if max_length > 0:
                request_parameters.update({"max_length": max_length})

            async with self._http.get(api_url, params=request_parameters) as response:
                response.raise_for_status()
                response_data = await response.json()

            self._cache = [fact["fact"] for fact in response_data["data"]]
            random.shuffle(self._cache)
            self.logger.debug(f"Loaded {len(self._cache)} facts.")

        return self._cache.pop()

    @command(permission="view")
    async def catfact(self, mask, target, args):
        """Grab a random cat fact.

        %%catfact
        """

        try:
            return await self._get_cat_fact()
        except ClientError, TimeoutError:
            return "Something went horribly wrong while I was researching cat facts. :("
