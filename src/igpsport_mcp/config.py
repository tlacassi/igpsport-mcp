"""Settings read from the environment. No secret here, only paths and names."""

import os
import pathlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    data_dir: pathlib.Path
    key_file: pathlib.Path
    public_url: str
    access_team: str
    access_aud: str
    allowed_emails: tuple
    read_only: bool

    @property
    def login_url(self):
        return f"{self.public_url}/login"

    @property
    def access_configured(self):
        return bool(self.access_team and self.access_aud and self.allowed_emails)


def from_environment(env=None):
    env = os.environ if env is None else env
    team = env.get("CF_ACCESS_TEAM_DOMAIN", "").strip().rstrip("/")
    if team and not team.startswith("https://"):
        team = f"https://{team}"
    return Config(
        data_dir=pathlib.Path(env.get("IGP_DATA", "/data")),
        key_file=pathlib.Path(env.get("IGP_KEY_FILE", "/run/secrets/igp_key")),
        public_url=env.get("IGP_PUBLIC_URL", "http://localhost:8000").strip().rstrip("/"),
        access_team=team,
        access_aud=env.get("CF_ACCESS_AUD", "").strip(),
        allowed_emails=tuple(
            e.strip().lower() for e in env.get("IGP_ALLOWED_EMAILS", "").split(",") if e.strip()),
        read_only=env.get("IGP_READ_ONLY", "0").strip() == "1",
    )
