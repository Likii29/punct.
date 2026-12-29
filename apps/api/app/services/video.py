"""LiveKit: room access and recording."""

from datetime import timedelta
from uuid import UUID

from livekit import api

from ..config import get_settings
from ..errors import ApiError


def room(meeting_id: UUID) -> str:
    return f"punct-{meeting_id}"


def token(meeting_id: UUID, identity: str, name: str, host: bool = False) -> str:
    s = get_settings()
    if not s.livekit_configured:
        raise ApiError(503, "video_not_configured", "Video isn't set up on this server yet.")
    grants = api.VideoGrants(
        room_join=True,
        room=room(meeting_id),
        can_publish=True,
        can_subscribe=True,
        can_publish_data=False,
        room_admin=host,
    )
    return (
        api.AccessToken(s.livekit_api_key, s.livekit_api_secret.get_secret_value())
        .with_identity(identity).with_name(name).with_grants(grants).with_ttl(timedelta(hours=6)).to_jwt()
    )  # fmt: skip


def _client() -> api.LiveKitAPI:
    s = get_settings()
    return api.LiveKitAPI(
        s.livekit_url.replace("ws", "http", 1), s.livekit_api_key, s.livekit_api_secret.get_secret_value()
    )


async def close_room(meeting_id: UUID) -> None:
    if not get_settings().livekit_configured:
        return
    async with _client() as c:
        try:
            await c.room.delete_room(api.DeleteRoomRequest(room=room(meeting_id)))
        except api.TwirpError as e:
            if e.code != "not_found":
                raise


async def remove(meeting_id: UUID, identity: str) -> None:
    async with _client() as c:
        await c.room.remove_participant(api.RoomParticipantIdentity(room=room(meeting_id), identity=identity))


async def start_recording(meeting_id: UUID, company_id: UUID) -> tuple[str, str]:
    s = get_settings()
    if not s.recording_configured:
        raise ApiError(503, "recording_not_configured", "Recording isn't set up on this server yet.")
    path = f"recordings/{company_id}/{meeting_id}.mp4"
    target = api.S3Upload(
        access_key=s.recording_s3_access_key, secret=s.recording_s3_secret.get_secret_value(), bucket=s.recording_s3_bucket,
        region=s.recording_s3_region or "", endpoint=s.recording_s3_endpoint or "", force_path_style=bool(s.recording_s3_endpoint),
    )  # fmt: skip
    async with _client() as c:
        info = await c.egress.start_room_composite_egress(
            api.RoomCompositeEgressRequest(
                room_name=room(meeting_id),
                layout="speaker",
                file_outputs=[
                    api.EncodedFileOutput(file_type=api.EncodedFileType.MP4, filepath=path, s3=target)
                ],
            )
        )
    return info.egress_id, path


async def stop_recording(egress_id: str) -> None:
    async with _client() as c:
        await c.egress.stop_egress(api.StopEgressRequest(egress_id=egress_id))
