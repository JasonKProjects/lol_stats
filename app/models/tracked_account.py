from dataclasses import dataclass


@dataclass
class TrackedAccount:
    game_name: str
    tag_line: str
    following: bool = True
    puuid: str | None = None

    @property
    def riot_id(self) -> str:
        return f"{self.game_name}#{self.tag_line}"

    @property
    def key(self) -> str:
        return riot_id_key(self.game_name, self.tag_line)


def riot_id_key(game_name: str, tag_line: str) -> str:
    """Identity for a Riot ID: Riot ignores case and spaces when matching."""
    return f"{''.join(game_name.split()).casefold()}#{tag_line.casefold()}"
