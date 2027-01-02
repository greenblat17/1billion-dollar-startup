from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from speaky_agent.domain.voice import Binding, VoiceConflict


class Dispatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    voice_session_id: str
    connection_epoch: int = Field(gt=0, le=2**63 - 1)
    room_name: str
    participant_identity: str

    def binding(self, room: str) -> Binding:
        binding = Binding(UUID(self.voice_session_id), self.connection_epoch)
        if (
            self.voice_session_id != str(binding.voice_session_id)
            or self.room_name != room
            or room != binding.room_name
            or self.participant_identity != binding.participant_identity
        ):
            raise VoiceConflict()
        return binding
