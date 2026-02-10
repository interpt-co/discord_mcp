from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

import discord

logger = logging.getLogger(__name__)


@dataclass
class PendingMessage:
    """A message that the LLM should see and potentially respond to."""

    message_id: str
    channel_id: str
    guild_id: str | None
    author_id: str
    author_name: str
    content: str
    timestamp: str
    is_dm: bool
    mentions_bot: bool
    reference_message_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "message_id": self.message_id,
            "channel_id": self.channel_id,
            "guild_id": self.guild_id,
            "author_id": self.author_id,
            "author_name": self.author_name,
            "content": self.content,
            "timestamp": self.timestamp,
            "is_dm": self.is_dm,
            "mentions_bot": self.mentions_bot,
            "reference_message_id": self.reference_message_id,
        }


@dataclass
class DiscordBot:
    """Discord bot that queues DMs and @mentions for MCP tool consumption."""

    token: str
    monitored_channels: set[int] = field(default_factory=set)
    queue: asyncio.Queue[PendingMessage] = field(default_factory=asyncio.Queue)
    _client: discord.Client = field(init=False, repr=False)
    _task: asyncio.Task | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        intents.members = True
        self._client = discord.Client(intents=intents)
        self._client.event(self.on_ready)
        self._client.event(self.on_message)

    @property
    def client(self) -> discord.Client:
        return self._client

    async def on_ready(self):
        logger.info("Discord bot logged in as %s (ID: %s)", self._client.user, self._client.user.id)

    async def on_message(self, message: discord.Message):
        # Ignore our own messages
        if message.author == self._client.user:
            return

        is_dm = isinstance(message.channel, discord.DMChannel)
        mentions_bot = self._client.user in message.mentions if self._client.user else False

        should_queue = False
        if is_dm:
            should_queue = True
        elif mentions_bot and (not self.monitored_channels or message.channel.id in self.monitored_channels):
            should_queue = True
        elif self.monitored_channels and message.channel.id in self.monitored_channels:
            should_queue = True

        if not should_queue:
            return

        pending = PendingMessage(
            message_id=str(message.id),
            channel_id=str(message.channel.id),
            guild_id=str(message.guild.id) if message.guild else None,
            author_id=str(message.author.id),
            author_name=str(message.author),
            content=message.content,
            timestamp=message.created_at.astimezone(timezone.utc).isoformat(),
            is_dm=is_dm,
            mentions_bot=mentions_bot,
            reference_message_id=str(message.reference.message_id) if message.reference else None,
        )
        await self.queue.put(pending)
        logger.debug("Queued message %s from %s", pending.message_id, pending.author_name)

    async def start(self):
        """Start the bot as a background task. Call from within a running event loop."""
        await self._client.login(self.token)
        self._task = asyncio.create_task(self._client.connect())
        await self._client.wait_until_ready()
        logger.info("Discord bot is ready")

    async def stop(self):
        """Gracefully shut down the bot."""
        if self._client and not self._client.is_closed():
            await self._client.close()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def drain_queue(self) -> list[PendingMessage]:
        """Drain all pending messages from the queue (non-blocking)."""
        messages = []
        while True:
            try:
                messages.append(self.queue.get_nowait())
            except asyncio.QueueEmpty:
                break
        return messages
