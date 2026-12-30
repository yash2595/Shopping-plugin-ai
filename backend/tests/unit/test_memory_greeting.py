"""Memory greeting: dusri baar pehchan, consent band to aam greeting."""

from types import SimpleNamespace

from app.services.memory_service import MemoryService


class FakeRepo:
    def __init__(self, memories, consent=True):
        self._memories = memories
        self._consent = consent

    def list_memories(self, db, user_id, limit=200):
        return self._memories

    def get_consent(self, db, user_id):
        return SimpleNamespace(memory_enabled=self._consent)


def _service(memories, consent):
    service = MemoryService(repo=FakeRepo(memories, consent))
    service._consent_enabled = lambda db, user: consent
    return service


def _mem(kind, key, value):
    return SimpleNamespace(kind=kind, key=key, value=value)


USER = SimpleNamespace(id="u1")


def test_recognized_greeting_from_real_memory():
    service = _service(
        [
            _mem("preference", "naam", "Yash"),
            _mem("conversation_summary", "auto_summary",
                 "User: ghadi dekh raha tha 10000 ke andar"),
        ],
        consent=True,
    )
    result = service.greeting(None, USER)
    assert result["recognized"] is True
    assert "Yash" in result["greeting"]
    assert "ghadi" in result["greeting"]


def test_consent_off_generic_no_fake_memory():
    service = _service([_mem("preference", "naam", "Yash")], consent=False)
    result = service.greeting(None, USER)
    assert result["recognized"] is False
    assert "Yash" not in result["greeting"]


def test_empty_memory_generic():
    result = _service([], consent=True).greeting(None, USER)
    assert result["recognized"] is False
    assert "Vaani" in result["greeting"]
