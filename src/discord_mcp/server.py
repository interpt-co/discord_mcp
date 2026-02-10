from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass

import discord
from mcp.server.fastmcp import Context, FastMCP

from discord_mcp.bot import DiscordBot
from discord_mcp.models import (
    AddReactionInput,
    CreateForumPostInput,
    CreateTextChannelInput,
    DeleteChannelInput,
    DeleteMessageInput,
    GetChannelInfoInput,
    GetGuildInfoInput,
    ListChannelsInput,
    ListForumChannelsInput,
    ReadMessagesInput,
    RemoveReactionInput,
    ReplyToForumInput,
    SendMessageInput,
    SetMonitoredChannelsInput,
)

logger = logging.getLogger(__name__)


@dataclass
class AppContext:
    bot: DiscordBot


@asynccontextmanager
async def lifespan(server: FastMCP):
    token = os.environ.get("DISCORD_BOT_TOKEN", "")
    if not token:
        raise RuntimeError("DISCORD_BOT_TOKEN environment variable is required")

    bot = DiscordBot(token=token)

    # Parse initial monitored channels from env
    monitored = os.environ.get("DISCORD_MONITORED_CHANNELS", "")
    if monitored:
        bot.monitored_channels = {int(ch.strip()) for ch in monitored.split(",") if ch.strip()}

    await bot.start()
    try:
        yield AppContext(bot=bot)
    finally:
        await bot.stop()


mcp = FastMCP("discord-mcp", lifespan=lifespan)


def _get_bot(ctx: Context) -> DiscordBot:
    return ctx.request_context.lifespan_context.bot


def _get_client(ctx: Context) -> discord.Client:
    return _get_bot(ctx).client


async def _resolve_channel(client: discord.Client, channel_id: str):
    """Get channel from cache, falling back to API fetch (needed for DM channels)."""
    channel = client.get_channel(int(channel_id))
    if channel is None:
        channel = await client.fetch_channel(int(channel_id))
    return channel


# ---------------------------------------------------------------------------
# Reactive tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def discord_get_pending_messages(ctx: Context) -> list[dict]:
    """Drain the queue of pending DMs and @mentions that the bot has received.

    Returns a list of message objects with fields: message_id, channel_id,
    guild_id, author_id, author_name, content, timestamp, is_dm, mentions_bot,
    reference_message_id.
    """
    bot = _get_bot(ctx)
    return [m.to_dict() for m in bot.drain_queue()]


@mcp.tool()
async def discord_set_monitored_channels(ctx: Context, channel_ids: list[str]) -> str:
    """Set the list of channel IDs to monitor for messages.

    Messages in these channels (including non-mentions) will be queued.
    DMs and @mentions are always captured regardless of this setting.
    Pass an empty list to clear monitored channels (only DMs and @mentions will be captured).
    """
    bot = _get_bot(ctx)
    bot.monitored_channels = {int(ch) for ch in channel_ids}
    return f"Now monitoring {len(bot.monitored_channels)} channel(s)"


@mcp.tool()
async def discord_get_monitored_channels(ctx: Context) -> list[str]:
    """List the channel IDs currently being monitored."""
    bot = _get_bot(ctx)
    return [str(ch) for ch in bot.monitored_channels]


# ---------------------------------------------------------------------------
# Read tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def discord_list_guilds(ctx: Context) -> list[dict]:
    """List all guilds (servers) the bot is a member of.

    Returns a list of objects with id, name, member_count, and icon_url.
    """
    client = _get_client(ctx)
    return [
        {
            "id": str(g.id),
            "name": g.name,
            "member_count": g.member_count,
            "icon_url": str(g.icon.url) if g.icon else None,
        }
        for g in client.guilds
    ]


@mcp.tool()
async def discord_get_guild_info(ctx: Context, guild_id: str) -> dict:
    """Get detailed information about a guild including channels, roles, and member count.

    Args:
        guild_id: The guild (server) ID.
    """
    client = _get_client(ctx)
    guild = client.get_guild(int(guild_id))
    if not guild:
        return {"error": f"Guild {guild_id} not found"}

    return {
        "id": str(guild.id),
        "name": guild.name,
        "member_count": guild.member_count,
        "owner_id": str(guild.owner_id),
        "description": guild.description,
        "channels": [
            {"id": str(c.id), "name": c.name, "type": str(c.type)}
            for c in guild.channels
        ],
        "roles": [
            {"id": str(r.id), "name": r.name, "color": str(r.color)}
            for r in guild.roles
        ],
    }


@mcp.tool()
async def discord_list_channels(ctx: Context, guild_id: str) -> list[dict]:
    """List all channels in a guild.

    Args:
        guild_id: The guild (server) ID.
    """
    client = _get_client(ctx)
    guild = client.get_guild(int(guild_id))
    if not guild:
        return [{"error": f"Guild {guild_id} not found"}]

    return [
        {
            "id": str(c.id),
            "name": c.name,
            "type": str(c.type),
            "category": str(c.category_id) if c.category_id else None,
            "position": c.position,
        }
        for c in guild.channels
    ]


@mcp.tool()
async def discord_get_channel_info(ctx: Context, channel_id: str) -> dict:
    """Get detailed information about a specific channel.

    Args:
        channel_id: The channel ID.
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel:
        return {"error": f"Channel {channel_id} not found"}

    result = {
        "id": str(channel.id),
        "name": getattr(channel, "name", None),
        "type": str(channel.type),
    }

    if isinstance(channel, discord.TextChannel):
        result.update({
            "topic": channel.topic,
            "guild_id": str(channel.guild.id),
            "category_id": str(channel.category_id) if channel.category_id else None,
            "nsfw": channel.nsfw,
            "slowmode_delay": channel.slowmode_delay,
        })

    return result


@mcp.tool()
async def discord_read_messages(ctx: Context, channel_id: str, limit: int = 50) -> list[dict]:
    """Read recent messages from a channel.

    Args:
        channel_id: The channel ID to read from.
        limit: Number of messages to retrieve (1-100, default 50).
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel:
        return [{"error": f"Channel {channel_id} not found"}]

    if not isinstance(channel, discord.abc.Messageable):
        return [{"error": f"Channel {channel_id} is not a messageable channel"}]

    limit = max(1, min(100, limit))
    messages = []
    async for msg in channel.history(limit=limit):
        messages.append({
            "id": str(msg.id),
            "author_id": str(msg.author.id),
            "author_name": str(msg.author),
            "content": msg.content,
            "timestamp": msg.created_at.isoformat(),
            "attachments": [
                {"filename": a.filename, "url": a.url} for a in msg.attachments
            ],
            "embeds": len(msg.embeds),
            "reference_message_id": str(msg.reference.message_id) if msg.reference else None,
        })

    return messages


# ---------------------------------------------------------------------------
# Write tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def discord_send_message(ctx: Context, channel_id: str, content: str, reply_to: str | None = None) -> dict:
    """Send a message to a channel. Optionally reply to a specific message.

    Args:
        channel_id: The channel ID to send to.
        content: The message content.
        reply_to: Optional message ID to reply to.
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel:
        return {"error": f"Channel {channel_id} not found"}

    if not isinstance(channel, discord.abc.Messageable):
        return {"error": f"Channel {channel_id} is not a messageable channel"}

    reference = None
    if reply_to:
        reference = discord.MessageReference(message_id=int(reply_to), channel_id=int(channel_id))

    msg = await channel.send(content=content, reference=reference)
    return {
        "id": str(msg.id),
        "channel_id": str(msg.channel.id),
        "content": msg.content,
        "timestamp": msg.created_at.isoformat(),
    }


@mcp.tool()
async def discord_add_reaction(ctx: Context, channel_id: str, message_id: str, emoji: str) -> str:
    """Add an emoji reaction to a message.

    Args:
        channel_id: The channel ID.
        message_id: The message ID.
        emoji: The emoji to react with (unicode emoji or custom format like <:name:id>).
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel or not isinstance(channel, discord.abc.Messageable):
        return f"Channel {channel_id} not found or not messageable"

    msg = await channel.fetch_message(int(message_id))
    await msg.add_reaction(emoji)
    return f"Added reaction {emoji} to message {message_id}"


@mcp.tool()
async def discord_remove_reaction(ctx: Context, channel_id: str, message_id: str, emoji: str) -> str:
    """Remove the bot's emoji reaction from a message.

    Args:
        channel_id: The channel ID.
        message_id: The message ID.
        emoji: The emoji to remove.
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel or not isinstance(channel, discord.abc.Messageable):
        return f"Channel {channel_id} not found or not messageable"

    msg = await channel.fetch_message(int(message_id))
    await msg.remove_reaction(emoji, client.user)
    return f"Removed reaction {emoji} from message {message_id}"


@mcp.tool()
async def discord_delete_message(ctx: Context, channel_id: str, message_id: str) -> str:
    """Delete a message.

    Args:
        channel_id: The channel ID.
        message_id: The message ID to delete.
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel or not isinstance(channel, discord.abc.Messageable):
        return f"Channel {channel_id} not found or not messageable"

    msg = await channel.fetch_message(int(message_id))
    await msg.delete()
    return f"Deleted message {message_id}"


# ---------------------------------------------------------------------------
# Channel management tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def discord_create_text_channel(
    ctx: Context,
    guild_id: str,
    name: str,
    category_id: str | None = None,
    topic: str | None = None,
) -> dict:
    """Create a new text channel in a guild.

    Args:
        guild_id: The guild ID.
        name: The channel name.
        category_id: Optional category ID to place the channel in.
        topic: Optional channel topic.
    """
    client = _get_client(ctx)
    guild = client.get_guild(int(guild_id))
    if not guild:
        return {"error": f"Guild {guild_id} not found"}

    category = None
    if category_id:
        category = guild.get_channel(int(category_id))
        if not isinstance(category, discord.CategoryChannel):
            return {"error": f"Category {category_id} not found"}

    channel = await guild.create_text_channel(name=name, category=category, topic=topic)
    return {
        "id": str(channel.id),
        "name": channel.name,
        "guild_id": str(channel.guild.id),
        "category_id": str(channel.category_id) if channel.category_id else None,
    }


@mcp.tool()
async def discord_delete_channel(ctx: Context, channel_id: str) -> str:
    """Delete a channel.

    Args:
        channel_id: The channel ID to delete.
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel:
        return f"Channel {channel_id} not found"

    name = getattr(channel, "name", channel_id)
    await channel.delete()
    return f"Deleted channel {name} ({channel_id})"


# ---------------------------------------------------------------------------
# Forum tools
# ---------------------------------------------------------------------------


@mcp.tool()
async def discord_list_forum_channels(ctx: Context, guild_id: str) -> list[dict]:
    """List all forum channels in a guild.

    Args:
        guild_id: The guild ID.
    """
    client = _get_client(ctx)
    guild = client.get_guild(int(guild_id))
    if not guild:
        return [{"error": f"Guild {guild_id} not found"}]

    return [
        {
            "id": str(c.id),
            "name": c.name,
            "topic": c.topic,
            "category_id": str(c.category_id) if c.category_id else None,
        }
        for c in guild.forum_channels
    ]


@mcp.tool()
async def discord_create_forum_post(ctx: Context, channel_id: str, title: str, content: str) -> dict:
    """Create a new forum post (thread) in a forum channel.

    Args:
        channel_id: The forum channel ID.
        title: The thread title.
        content: The initial message content.
    """
    client = _get_client(ctx)
    channel = await _resolve_channel(client, channel_id)
    if not channel or not isinstance(channel, discord.ForumChannel):
        return {"error": f"Forum channel {channel_id} not found"}

    thread_with_message = await channel.create_thread(name=title, content=content)
    thread = thread_with_message[0]
    message = thread_with_message[1]
    return {
        "thread_id": str(thread.id),
        "thread_name": thread.name,
        "message_id": str(message.id),
        "channel_id": str(channel.id),
    }


@mcp.tool()
async def discord_reply_to_forum(ctx: Context, thread_id: str, content: str) -> dict:
    """Reply to an existing forum thread.

    Args:
        thread_id: The forum thread ID.
        content: The reply content.
    """
    client = _get_client(ctx)
    thread = await _resolve_channel(client, thread_id)
    if not thread or not isinstance(thread, discord.Thread):
        return {"error": f"Thread {thread_id} not found"}

    msg = await thread.send(content=content)
    return {
        "id": str(msg.id),
        "thread_id": str(thread.id),
        "content": msg.content,
        "timestamp": msg.created_at.isoformat(),
    }
