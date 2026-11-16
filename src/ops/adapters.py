"""Integration adapters.

Mocks are the default and are functional in memory. Production classes refuse
to make network calls unless INTEGRATIONS_ENABLED is set, and even then this
build does not perform live Google, GitHub, or website calls.
"""

from __future__ import annotations

from src import config
from src.ops.errors import OpsError

ADAPTER_NAMES = (
    "drive",
    "sheets",
    "docs",
    "gmail",
    "forms",
    "calendar",
    "meet",
    "github",
    "website_auth",
    "website_embed",
)


class IntegrationDisabled(OpsError):
    """Live adapter is off or live calls are not implemented."""


class CredentialsMissing(OpsError):
    """Enabled adapter has no credential."""


class Adapter:
    """Application interface a future provider would implement."""

    name = "base"
    required_scopes: tuple[str, ...] = ()
    operations: tuple[str, ...] = ("health", "list_records", "read_record", "draft", "send")
    limits = "No live calls in this build."

    def __init__(self, *, enabled: bool = False, credentials: dict | None = None):
        self.enabled = enabled
        self.credentials = credentials or {}
        self.calls: list[str] = []

    def health(self) -> dict:
        self.calls.append("health")
        return {"name": self.name, "ok": True, "live": False}

    def list_records(self, query: dict | None = None) -> list[dict]:
        raise NotImplementedError

    def read_record(self, record_id: str) -> dict:
        raise NotImplementedError

    def draft(self, payload: dict) -> dict:
        raise NotImplementedError

    def send(self, payload: dict) -> dict:
        raise OpsError(
            f"{self.name} cannot send messages. Drafts stay in the app for an officer to review."
        )


class _MockAdapter(Adapter):
    def __init__(self, name: str, records: list[dict]):
        super().__init__(enabled=True, credentials={"token": "mock"})
        self.name = name
        self._records = {record["id"]: dict(record) for record in records}
        self.drafts: list[dict] = []

    def list_records(self, query: dict | None = None) -> list[dict]:
        self.calls.append("list_records")
        query = query or {}
        found = list(self._records.values())
        if "folder" in query:
            found = [row for row in found if row.get("folder") == query["folder"]]
        if "id" in query:
            found = [row for row in found if row["id"] == query["id"]]
        return [dict(row) for row in found]

    def read_record(self, record_id: str) -> dict:
        self.calls.append("read_record")
        if record_id not in self._records:
            raise OpsError(f"Mock {self.name} has no record {record_id}.")
        return dict(self._records[record_id])

    def draft(self, payload: dict) -> dict:
        self.calls.append("draft")
        draft = {
            "id": f"mock-{self.name}-{len(self.drafts) + 1}",
            "sent": False,
            "payload": dict(payload),
        }
        self.drafts.append(draft)
        return dict(draft)


class ProductionAdapter(Adapter):
    """Disabled unless config says so. Never opens a network connection."""

    def __init__(self, name: str, scopes: tuple[str, ...], credentials: dict | None = None):
        enabled = config.INTEGRATIONS_ENABLED
        super().__init__(enabled=enabled, credentials=credentials)
        self.name = name
        self.required_scopes = scopes

    def _require(self) -> None:
        if not self.enabled:
            raise IntegrationDisabled(
                f"{self.name} is disabled. Set INTEGRATIONS_ENABLED=1 and provide credentials. "
                "No live call was made."
            )
        if not self.credentials.get("token"):
            raise CredentialsMissing(
                f"{self.name} credentials are missing. No live call was made."
            )
        raise IntegrationDisabled(
            f"{self.name} live calls are not implemented in this build. No request was sent."
        )

    def health(self) -> dict:
        self.calls.append("health")
        return {"name": self.name, "ok": False, "live": False, "enabled": self.enabled}

    def list_records(self, query: dict | None = None) -> list[dict]:
        self._require()
        return []

    def read_record(self, record_id: str) -> dict:
        self._require()
        return {}

    def draft(self, payload: dict) -> dict:
        self._require()
        return {"sent": False}


def mock_registry() -> dict[str, Adapter]:
    drive = _MockAdapter(
        "drive",
        [
            {"id": "drv_workshop", "title": "Workshop Materials", "folder": "Workshop Materials", "kind": "folder"},
            {"id": "drv_policy", "title": "Club policy packet.pdf", "folder": "Workshop Materials", "kind": "file"},
        ],
    )
    sheets = _MockAdapter(
        "sheets",
        [{"id": "sht_roster", "title": "Fictional roster", "rows": 3}],
    )
    docs = _MockAdapter(
        "docs",
        [{"id": "doc_agenda", "title": "Workshop agenda notes"}],
    )
    gmail = _MockAdapter(
        "gmail",
        [{"id": "gml_thread", "title": "Community center demo request"}],
    )
    forms = _MockAdapter(
        "forms",
        [{"id": "frm_interest", "title": "Workshop aide interest form"}],
    )
    calendar = _MockAdapter(
        "calendar",
        [{"id": "cal_workshop", "title": "Fall workshop hold", "when": "2026-11-18T18:00:00"}],
    )
    meet = _MockAdapter(
        "meet",
        [{"id": "meet_room", "title": "Workshop room link (mock)"}],
    )
    github = _MockAdapter(
        "github",
        [{"id": "gh_exercises", "title": "aiml-workshop-exercises", "ref": "artifact://github/aiml-workshop-exercises"}],
    )
    website_auth = _MockAdapter(
        "website_auth",
        [{"id": "web_session", "title": "Mock member session", "authenticated": False}],
    )
    website_embed = _MockAdapter(
        "website_embed",
        [{"id": "web_embed", "title": "Chat embed snippet", "html": "<div data-mock-chat></div>"}],
    )
    return {
        "drive": drive,
        "sheets": sheets,
        "docs": docs,
        "gmail": gmail,
        "forms": forms,
        "calendar": calendar,
        "meet": meet,
        "github": github,
        "website_auth": website_auth,
        "website_embed": website_embed,
    }


_SCOPES = {
    "drive": ("drive.readonly",),
    "sheets": ("spreadsheets.readonly",),
    "docs": ("documents.readonly",),
    "gmail": ("gmail.compose",),
    "forms": ("forms.responses.readonly",),
    "calendar": ("calendar.readonly",),
    "meet": ("meetings.space.readonly",),
    "github": ("repo:read",),
    "website_auth": ("club.members.read",),
    "website_embed": ("club.embed.read",),
}


def get_adapter(name: str, *, use_mock: bool | None = None, credentials: dict | None = None) -> Adapter:
    if name not in ADAPTER_NAMES:
        raise OpsError(f"Unknown adapter '{name}'.")
    if use_mock is None:
        use_mock = not config.INTEGRATIONS_ENABLED
    if use_mock:
        return mock_registry()[name]
    return ProductionAdapter(name, _SCOPES[name], credentials)
