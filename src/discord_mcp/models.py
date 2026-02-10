from __future__ import annotations

from pydantic import BaseModel, Field


# --- Reactive ---


class SetMonitoredChannelsInput(BaseModel):
    channel_ids: list[str] = Field(description="List of channel ID strings to monitor")


# --- Read ---


class GetGuildInfoInput(BaseModel):
    guild_id: str = Field(description="Guild (server) ID")


class ListChannelsInput(BaseModel):
    guild_id: str = Field(description="Guild (server) ID")


class GetChannelInfoInput(BaseModel):
    channel_id: str = Field(description="Channel ID")


class ReadMessagesInput(BaseModel):
    channel_id: str = Field(description="Channel ID to read from")
    limit: int = Field(default=50, ge=1, le=100, description="Number of messages (1-100)")


# --- Write ---


class SendMessageInput(BaseModel):
    channel_id: str = Field(description="Channel ID to send to")
    content: str = Field(description="Message content")
    reply_to: str | None = Field(default=None, description="Message ID to reply to")


class AddReactionInput(BaseModel):
    channel_id: str = Field(description="Channel ID")
    message_id: str = Field(description="Message ID")
    emoji: str = Field(description="Emoji to react with (unicode or custom format)")


class RemoveReactionInput(BaseModel):
    channel_id: str = Field(description="Channel ID")
    message_id: str = Field(description="Message ID")
    emoji: str = Field(description="Emoji to remove")


class DeleteMessageInput(BaseModel):
    channel_id: str = Field(description="Channel ID")
    message_id: str = Field(description="Message ID to delete")


# --- Channel Management ---


class CreateTextChannelInput(BaseModel):
    guild_id: str = Field(description="Guild ID")
    name: str = Field(description="Channel name")
    category_id: str | None = Field(default=None, description="Category ID to place channel in")
    topic: str | None = Field(default=None, description="Channel topic")


class DeleteChannelInput(BaseModel):
    channel_id: str = Field(description="Channel ID to delete")


# --- Forum ---


class ListForumChannelsInput(BaseModel):
    guild_id: str = Field(description="Guild ID")


class CreateForumPostInput(BaseModel):
    channel_id: str = Field(description="Forum channel ID")
    title: str = Field(description="Thread title")
    content: str = Field(description="Initial message content")


class ReplyToForumInput(BaseModel):
    thread_id: str = Field(description="Forum thread ID")
    content: str = Field(description="Reply content")
