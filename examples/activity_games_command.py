"""
The MIT License (MIT)

Copyright (c) 2015-2021 Rapptz
Copyright (c) 2021-2026 Pycord Development
Copyright (c) 2026-present The rum team

Permission is hereby granted, free of charge, to any person obtaining a
copy of this software and associated documentation files (the "Software"),
to deal in the Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, sublicense,
and/or sell copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.
"""

# Set the BOT_TOKEN environment variable before running this example:
#     export BOT_TOKEN=your-token
# It can also be set in the .env file in the repository root.
#
# activity_games_command.py
# Launches an embedded Activity from a /games slash command.
#
# Setup:
# 1. Enable Activities for your app and set its Activity URL in the
#    Developer Portal.
# 2. The Activity itself is a web app served over HTTPS. That web app is
#    where the actual game (chess, checkers, ...) lives; the bot only
#    launches it with InteractionResponse.launch_activity.
#
# OAuth2: the Activity authenticates the user inside Discord through the
# Embedded App SDK, so the bot does not need a user OAuth2 token here -
# the bot token used to register the command is enough.

import logging
import os

import rum

logging.basicConfig(level=logging.INFO)

bot = rum.Bot()


@bot.slash_command(description="Play a game inside Discord")
async def games(ctx: rum.ApplicationContext) -> None:
    """Launch this application's Activity."""
    interaction = await ctx.interaction.response.launch_activity()
    logging.info(
        "Launched Activity instance %s",
        interaction.callback.activity_instance_id,
    )


if __name__ == "__main__":
    bot.run(os.environ.get("BOT_TOKEN", "TOKEN"))
