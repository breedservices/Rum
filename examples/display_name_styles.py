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
# display_name_styles.py
# Display name styles require premium; the guild-level endpoint is undocumented.
import os

import rum
from rum.enums import DisplayNameEffect, DisplayNameFont

bot = rum.Bot()


@bot.slash_command(description="Set or reset the bot's display name style")
async def namestyle(
    ctx: rum.ApplicationContext,
    font: rum.Option(DisplayNameFont, "Font", required=False) = DisplayNameFont.default,
    effect: rum.Option(DisplayNameEffect, "Effect", required=False) = (
        DisplayNameEffect.gradient
    ),
    colors: rum.Option(
        str, "Up to two hex colours, e.g. 5865F2,EB459E", required=False
    ) = "5865F2,EB459E",
    reset: rum.Option(bool, "Reset to the default style", required=False) = False,
    scope: rum.Option(
        str,
        "Apply in this guild or globally",
        choices=["guild", "global"],
        required=False,
    ) = "guild",
):
    """Set or reset the bot's display name style; defaults to a gradient."""
    if scope == "guild" and ctx.guild is None:
        return await ctx.respond("Guild scope needs a server.", ephemeral=True)

    if reset:
        style = {
            "display_name_font": None,
            "display_name_effect": None,
            "display_name_colors": None,
        }
    else:
        try:
            parsed = [
                int(part.strip().removeprefix("#"), 16) for part in colors.split(",")
            ]
        except ValueError:
            return await ctx.respond(
                "Colours must be comma-separated hex codes.", ephemeral=True
            )
        if len(parsed) > 2 or any(colour > 0xFFFFFF for colour in parsed):
            return await ctx.respond(
                "Use at most two hex colours in the range 000000-FFFFFF.",
                ephemeral=True,
            )
        style = {
            "display_name_font": int(font),
            "display_name_effect": int(effect),
            "display_name_colors": parsed,
        }

    await ctx.defer()
    if scope == "global":
        await ctx.bot.user.edit(**style)
    else:
        await ctx.guild.me.edit(**style)
    await ctx.respond(f"Updated {scope} display name style.")


bot.run(os.environ.get("BOT_TOKEN", "TOKEN"))
