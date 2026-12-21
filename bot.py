"""Discord guild-local song-score leaderboard powered by ChuniSupport.

Requires Python 3.11+ and the packages listed in requirements.txt.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote

import aiohttp
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from ranking_core import DIFFICULTIES, index_user, rank_players, resolve_song

load_dotenv(override=True)
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "")
CHUNI_API_TOKEN = os.environ.get("CHUNI_API_TOKEN", "")
TEST_GUILD_ID = os.environ.get("TEST_GUILD_ID", "")
DATABASE_PATH = os.environ.get("DATABASE_PATH", "registrations.sqlite3")
SONGS_URL = "https://static.chunisupport.net/v1/songs.json"
API_BASE = "https://api.chunisupport.net"
CACHE_SECONDS = 20 * 60
# Conservative local budget for a general ChuniSupport account (official: 150/15 min).
LOCAL_BUDGET = 120
BUDGET_WINDOW = 15 * 60

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("chuni-bot")


class ChuniAPIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class ChuniBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix=commands.when_mentioned, intents=discord.Intents.default())
        self.session: aiohttp.ClientSession | None = None
        self.db: aiosqlite.Connection | None = None
        self.songs: list[dict] = []
        self.cache: dict[str, tuple[float, dict]] = {}
        self.inflight: dict[str, asyncio.Task] = {}
        self.api_calls: deque[float] = deque()
        self.api_lock = asyncio.Lock()
        self.api_concurrency = asyncio.Semaphore(4)

    async def setup_hook(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40))
        self.db = await aiosqlite.connect(DATABASE_PATH)
        await self.db.execute("PRAGMA busy_timeout=3000")
        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS registrations (
                guild_id INTEGER NOT NULL,
                discord_id INTEGER NOT NULL,
                username TEXT NOT NULL COLLATE NOCASE,
                PRIMARY KEY (guild_id, discord_id),
                UNIQUE (guild_id, username)
            )
        """)
        await self.db.commit()
        try:
            await self.load_songs()
        except Exception:
            log.exception("Could not fetch song list; try /ranking later")
        if TEST_GUILD_ID:
            guild = discord.Object(id=int(TEST_GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("Synced slash commands to test guild %s", TEST_GUILD_ID)
        else:
            await self.tree.sync()
            log.info("Synced global slash commands")

    async def close(self):
        if self.db:
            await self.db.close()
        if self.session:
            await self.session.close()
        await super().close()

    async def load_songs(self):
        assert self.session
        async with self.session.get(SONGS_URL) as resp:
            resp.raise_for_status()
            data = await resp.json()
            self.songs = data["songs"]
        log.info("Loaded %d songs", len(self.songs))

    async def api_user(self, username: str) -> dict:
        """Fetch and compact a user's records, with deduplication and TTL cache."""
        key = username.casefold()
        cached = self.cache.get(key)
        if cached and (time.monotonic() - cached[0] < CACHE_SECONDS):
            return cached[1]
        task = self.inflight.get(key)
        if task is None:
            task = asyncio.create_task(self._api_user_uncached(username))
            self.inflight[key] = task
        try:
            return await task
        finally:
            if task.done() and self.inflight.get(key) is task:
                self.inflight.pop(key, None)

    async def _api_user_uncached(self, username: str) -> dict:
        async with self.api_lock:
            now = time.monotonic()
            while self.api_calls and now - self.api_calls[0] >= BUDGET_WINDOW:
                self.api_calls.popleft()
            if len(self.api_calls) >= LOCAL_BUDGET:
                raise ChuniAPIError(429, "Bot側のAPI使用枠に達しました。しばらく後に再試行してください。")
            self.api_calls.append(now)
        assert self.session
        url = f"{API_BASE}/v1/users/{quote(username, safe='')}"
        async with self.api_concurrency:
            try:
                async with self.session.get(url, headers={"Authorization": f"Bearer {CHUNI_API_TOKEN}"}) as resp:
                    if resp.status != 200:
                        if resp.status == 404:
                            raise ChuniAPIError(404, "ChuniSupportユーザーが見つからないか、非公開になっています。")
                        if resp.status == 429:
                            raise ChuniAPIError(429, "ChuniSupportのAPI使用制限に達しました。後ほど再試行してください。")
                        if resp.status == 503:
                            raise ChuniAPIError(503, "ChuniSupportは現在メンテナンス中です。")
                        if resp.status == 401:
                            data = await resp.json()
                            code = data.get("error", {}).get("code", "unknown")
                            raise ChuniAPIError(
                                401,
                                f"ChuniSupport認証エラー: {code}"
                            )
                        raise ChuniAPIError(resp.status, f"ChuniSupport APIエラー（HTTP {resp.status}）")
                    payload = await resp.json()
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                raise ChuniAPIError(0, "ChuniSupportへの接続に失敗しました。") from exc
        result = index_user(payload)
        self.cache[username.casefold()] = (time.monotonic(), result)
        return result

    async def registrations(self, guild_id: int) -> list[tuple[int, str]]:
        assert self.db
        async with self.db.execute(
            "SELECT discord_id, username FROM registrations WHERE guild_id = ? ORDER BY discord_id",
            (guild_id,),
        ) as cur:
            return [(int(x), str(y)) for x, y in await cur.fetchall()]


bot = ChuniBot()


async def require_guild(interaction: discord.Interaction) -> bool:
    if interaction.guild_id is None:
        await interaction.response.send_message("このコマンドはDiscordサーバー内で使ってください。", ephemeral=True)
        return False
    return True


def safe(text: str) -> str:
    return discord.utils.escape_markdown(text).replace("@", "＠")


def format_problem(exc: Exception) -> str:
    if isinstance(exc, ChuniAPIError):
        return str(exc)
    log.warning("Command failed: %r", exc)
    return "処理中にエラーが発生しました。Botのログを確認してください。"


async def song_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    text = current.strip().casefold()
    if not text:
        return []
    candidates = [
        song for song in bot.songs
        if text in song["title"].casefold() or text in (song.get("reading") or "").casefold()
    ]
    candidates.sort(key=lambda x: (not x["title"].casefold().startswith(text), len(x["title"])))
    return [
        app_commands.Choice(
            name=f"{song['title'][:80]} ({(song.get('artist') or '')[:13]})"[:100],
            value=song["id"],
        )
        for song in candidates[:25]
    ]


@bot.tree.command(name="register", description="自分のChuniSupportユーザーをこのサーバーに登録")
@app_commands.describe(username="ChuniSupportのユーザー名（CHUNITHMの表示名ではありません）")
async def register(interaction: discord.Interaction, username: str):
    if not await require_guild(interaction):
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    username = username.strip()
    if not 1 <= len(username) <= 100 or "/" in username:
        await interaction.followup.send("ユーザー名を確認してください。", ephemeral=True)
        return
    try:
        user = await bot.api_user(username)
        if not user["username"] or user["updated_at"] is None:
            await interaction.followup.send("アカウントにプレイ記録が連携されていません。", ephemeral=True)
            return
        assert bot.db
        await bot.db.execute(
            """INSERT INTO registrations (guild_id, discord_id, username) VALUES (?, ?, ?)
               ON CONFLICT(guild_id, discord_id) DO UPDATE SET username=excluded.username""",
            (interaction.guild_id, interaction.user.id, user["username"]),
        )
        await bot.db.commit()
    except aiosqlite.IntegrityError:
        await interaction.followup.send("そのChuniSupportユーザー名は、このサーバーですでに登録されています。", ephemeral=True)
        return
    except Exception as exc:
        await interaction.followup.send(format_problem(exc), ephemeral=True)
        return
    await interaction.followup.send(
        f"登録しました：**{safe(user['username'])}**（{safe(user['player_name'])}）\n"
        "このサーバーのランキングに自分のスコアが表示されるようになります。",
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


@bot.tree.command(name="unregister", description="このサーバーの登録を解除")
async def unregister(interaction: discord.Interaction):
    if not await require_guild(interaction):
        return
    assert bot.db
    await bot.db.execute(
        "DELETE FROM registrations WHERE guild_id=? AND discord_id=?",
        (interaction.guild_id, interaction.user.id),
    )
    await bot.db.commit()
    await interaction.response.send_message("このサーバーから登録を解除しました。", ephemeral=True)


@bot.tree.command(name="members", description="このサーバーの登録ユーザー一覧")
async def members(interaction: discord.Interaction):
    if not await require_guild(interaction):
        return
    rows = await bot.registrations(interaction.guild_id)
    if not rows:
        await interaction.response.send_message("登録ユーザーはいません。", ephemeral=True)
        return
    lines = [f"<@{user_id}>：`{safe(username)}`" for user_id, username in rows[:30]]
    if len(rows) > 30:
        lines.append(f"ほか {len(rows) - 30} 人")
    await interaction.response.send_message(
        "**このサーバーの登録ユーザー（計 {} 人）**\n".format(len(rows)) + "\n".join(lines),
        allowed_mentions=discord.AllowedMentions.none(),
    )


@bot.tree.command(name="profile", description="自分のChuniSupport登録を確認")
async def profile(interaction: discord.Interaction):
    if not await require_guild(interaction):
        return
    assert bot.db
    async with bot.db.execute(
        "SELECT username FROM registrations WHERE guild_id=? AND discord_id=?",
        (interaction.guild_id, interaction.user.id),
    ) as cur:
        row = await cur.fetchone()
    if row:
        await interaction.response.send_message(f"登録済み：`{safe(row[0])}`", ephemeral=True)
    else:
        await interaction.response.send_message("未登録です。`/register` で登録してください。", ephemeral=True)


@bot.tree.command(name="ranking", description="指定楽曲・難易度のサーバー内スコアランキング")
@app_commands.describe(song="楽曲名を入力して候補を選択", difficulty="譜面難易度（省略時 MASTER）")
@app_commands.autocomplete(song=song_autocomplete)
@app_commands.choices(difficulty=[app_commands.Choice(name=d, value=d) for d in DIFFICULTIES])
async def ranking(interaction: discord.Interaction, song: str, difficulty: str = "MASTER"):
    if not await require_guild(interaction):
        return
    await interaction.response.defer(thinking=True)
    if not bot.songs:
        try:
            await bot.load_songs()
        except Exception as exc:
            await interaction.followup.send(f"楽曲一覧を取得できませんでした：{format_problem(exc)}")
            return
    chosen, matches = resolve_song(song, bot.songs)
    if chosen is None:
        suggestion = "、".join(f"{safe(s['title'])} ({s['id']})" for s in matches)
        await interaction.followup.send(
            "楽曲を特定できませんでした。入力候補から選択してください。" + (f"\n候補：{suggestion}" if suggestion else ""),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return
    chart = (chosen.get("charts") or {}).get(difficulty)
    if not chart:
        await interaction.followup.send(f"**{safe(chosen['title'])}** には {difficulty} 譜面がありません。")
        return
    registered = await bot.registrations(interaction.guild_id)
    if not registered:
        await interaction.followup.send("登録済みユーザーがいません。`/register` で登録してください。")
        return
    responses = await asyncio.gather(
        *(bot.api_user(username) for _, username in registered), return_exceptions=True
    )
    scores = []
    errors = []
    no_play = 0
    for (discord_id, username), user in zip(registered, responses):
        if isinstance(user, BaseException):
            errors.append((username, user))
            continue
        record = user["charts"].get((chosen["id"], difficulty))
        if record is None:
            no_play += 1
            continue
        scores.append({
            "discord_id": discord_id, "username": username,
            "score": record["score"], "combo_lamp": record["combo_lamp"],
            "clear_lamp": record["clear_lamp"],
        })
    ranked = rank_players(scores)
    if ranked:
        lines = []
        for entry in ranked[:20]:
            lamp = entry["combo_lamp"] or entry["clear_lamp"] or ""
            lamp_text = f" · {safe(lamp)}" if lamp else ""
            lines.append(
                f"**{entry['rank']}位** <@{entry['discord_id']}> — "
                f"**{entry['score']:,}**{lamp_text}"
            )
        if len(ranked) > 20:
            lines.append(f"…ほか {len(ranked) - 20} 人")
        description = "\n".join(lines)
    else:
        description = "該当譜面をプレイ済みの登録ユーザーはいません。"
    const = chart.get("const")
    const_text = f" / 定数 {const}" if const is not None and not chart.get("is_const_unknown") else ""
    embed = discord.Embed(
        title=f"{chosen['title']} [{difficulty}]",
        description=description,
        color=discord.Color.blurple(),
    )
    if errors:
        status = " / 一部の記録を取得できず暫定順位"
    else:
        status = ""
    embed.set_footer(
        text=f"登録 {len(registered)} 人 / プレイ済み {len(ranked)} 人 / 未プレイ {no_play} 人"
             f"{const_text}{status} / データ：ChuniSupport"
    )
    await interaction.followup.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    if errors:
        reasons = ", ".join(sorted({format_problem(error) for _, error in errors})[:2])
        await interaction.followup.send(
            f"注：{len(errors)} 人分の取得に失敗しました（{reasons}）。",
            ephemeral=True,
        )


@bot.event
async def on_ready():
    log.info("Logged in as %s (%s)", bot.user, bot.user.id if bot.user else "unknown")


if __name__ == "__main__":
    if not DISCORD_TOKEN or not CHUNI_API_TOKEN:
        raise SystemExit(".env に DISCORD_TOKEN と CHUNI_API_TOKEN を設定してください。")
    bot.run(DISCORD_TOKEN)
