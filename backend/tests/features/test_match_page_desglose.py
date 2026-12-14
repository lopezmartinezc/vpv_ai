"""Match-page desglose: event counts must not depend on which fantasy
system happens to list the most stats for a player.

Each player's desglose row carries one ``div.desg`` block per fantasy
system. The parser used to keep only the block with the most entries.
When that was the ``laliga-fantasy`` block, whose vocabulary differs
("Asistencias de gol", "Penaltis provocados", and "Goles" counting
penalties too), the player's assists and penalties won were lost.

Fixture: real J-2026/27 Atlético 5-6 Betis, trimmed to the score block
and the two per-team ``tablestats`` tables. Julián Álvarez gave an
assist that the old parser dropped.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from bs4 import BeautifulSoup, Tag

from src.features.scraping.parsers import (
    MatchPagePlayer,
    _normalize_player_slug,
    _parse_desglose_counts,
    _parse_estadistica,
    parse_match_page_players,
)

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures" / "scraping"
FIXTURE = FIXTURES_DIR / "match_laliga_atletico_betis.html"
# Both La Liga match pages: December 2026 and September 2026. Between them
# futbolfantasy renamed the "fantasy" block to "futbolfantasy-rpg", which is
# why the parser must not depend on any single block's name.
LALIGA_FIXTURES = [FIXTURE, FIXTURES_DIR / "match_laliga_celta_osasuna.html"]


@pytest.fixture(scope="module")
def html() -> str:
    return FIXTURE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def players(html: str) -> list[MatchPagePlayer]:
    return parse_match_page_players(
        html,
        matchday_number=1,
        home_team_name="Atlético",
        away_team_name="Betis",
    )


def _by_slug(players: list[MatchPagePlayer], slug: str) -> MatchPagePlayer:
    matches = [p for p in players if p.slug == slug]
    assert len(matches) == 1, f"expected one player with slug {slug}"
    return matches[0]


def _icon_counts(html: str) -> dict[str, dict[str, int]]:
    """Per-slug count of each event icon in the plegado row."""
    soup = BeautifulSoup(html, "html.parser")
    tables = [
        t for t in soup.find_all("table", class_="tablestats") if t.find("tr", class_="plegado")
    ]
    out: dict[str, dict[str, int]] = {}
    for table in tables[:2]:
        rows = table.find_all("tr")
        for i, row in enumerate(rows):
            if "plegado" not in (row.get("class") or []):
                continue
            desglose = rows[i + 1]
            href = desglose.find("a", href=True)["href"]
            slug = _normalize_player_slug(href.split("/jugadores/")[1].split("/")[0])
            alts: dict[str, int] = {}
            events = row.find("td", class_="events")
            for img in events.find_all("img") if events else []:
                alt = str(img.get("alt") or "")
                alts[alt] = alts.get(alt, 0) + 1
            out[slug] = alts
    return out


class TestRegressions:
    def test_julian_alvarez_assist_is_counted(self, players: list[MatchPagePlayer]) -> None:
        julian = _by_slug(players, "julian-lvarez")
        assert julian.stats.assists == 1

    def test_abde_two_goals(self, players: list[MatchPagePlayer]) -> None:
        assert _by_slug(players, "abde-ezzalzouli").stats.goals == 2

    def test_grimaldo_penalty_goal_is_not_also_a_goal(
        self, players: list[MatchPagePlayer]
    ) -> None:
        grimaldo = _by_slug(players, "alex-grimaldo").stats
        assert grimaldo.penalty_goals == 1
        assert grimaldo.goals == 0

    def test_jonathan_david_goal_assist_and_penalty_won(
        self, players: list[MatchPagePlayer]
    ) -> None:
        david = _by_slug(players, "jonathan-david").stats
        assert (david.goals, david.assists, david.penalties_won) == (1, 1, 1)

    def test_key_pass_without_goal_is_not_an_assist(self, players: list[MatchPagePlayer]) -> None:
        # Barrios: laliga-fantasy lists "1 Asistencias sin gol" and nothing else.
        assert _by_slug(players, "pablo-barrios").stats.assists == 0


class TestCountsMatchEventIcons:
    """Whole-page invariant: the desglose counts agree with the event icons."""

    @pytest.mark.parametrize("fixture", LALIGA_FIXTURES, ids=lambda f: f.stem)
    @pytest.mark.parametrize(
        ("alt", "field"),
        [
            ("Asistencia", "assists"),
            ("Gol", "goals"),
            ("Gol de penalti", "penalty_goals"),
            ("Penaltis forzados", "penalties_won"),
            ("Penalti cometido", "penalties_committed"),
        ],
    )
    def test_field_matches_icons(self, fixture: Path, alt: str, field: str) -> None:
        html = fixture.read_text(encoding="utf-8")
        players = parse_match_page_players(
            html, matchday_number=1, home_team_name="home", away_team_name="away"
        )
        assert players, f"no players parsed from {fixture.name}"
        icons = _icon_counts(html)
        wrong = {
            p.slug: (getattr(p.stats, field), icons[p.slug].get(alt, 0))
            for p in players
            if p.slug is not None and getattr(p.stats, field) != icons[p.slug].get(alt, 0)
        }
        assert wrong == {}, f"{field} (parsed, icons) disagree: {wrong}"


def _desglose_row(blocks: str) -> Tag:
    row = BeautifulSoup(f'<tr class="desglose"><td>{blocks}</td></tr>', "html.parser").tr
    assert row is not None
    return row


class TestDesgloseBlockChoice:
    def test_richer_laliga_fantasy_block_does_not_hide_assists(self) -> None:
        row = _desglose_row(
            """
            <div class="desg laliga-fantasy">
              <div class="estadistica">34 Minutos jugados 1 p</div>
              <div class="estadistica">1 Asistencias de gol 3 p</div>
              <div class="estadistica">1 Asistencias sin gol 1 p</div>
              <div class="estadistica">2 Goles en contra -1 p</div>
            </div>
            <div class="desg futbolfantasy-rpg">
              <div class="estadistica">1 Asistencias 4 p</div>
            </div>
            """
        )
        counts = _parse_desglose_counts(row)
        assert counts.get("Asistencias") == 1
        assert "Asistencias sin gol" not in counts

    def test_stats_from_several_blocks_are_merged(self) -> None:
        row = _desglose_row(
            """
            <div class="desg futbolfantasy-rpg">
              <div class="estadistica">1 Goles 6 p</div>
            </div>
            <div class="desg futmondo-stats">
              <div class="estadistica">1 Penaltis forzados 2 p</div>
            </div>
            """
        )
        assert _parse_desglose_counts(row) == {"Goles": 1, "Penaltis forzados": 1}

    def test_disagreeing_blocks_keep_the_largest_count(self) -> None:
        row = _desglose_row(
            """
            <div class="desg futmondo-mixto">
              <div class="estadistica">1 Asistencias 1.5 p</div>
            </div>
            <div class="desg futbolfantasy-rpg">
              <div class="estadistica">2 Asistencias 8 p</div>
            </div>
            """
        )
        assert _parse_desglose_counts(row) == {"Asistencias": 2}

    def test_only_laliga_fantasy_block_gives_nothing(self) -> None:
        row = _desglose_row(
            """
            <div class="desg laliga-fantasy">
              <div class="estadistica">1 Goles 4 p</div>
              <div class="estadistica">1 Asistencias de gol 3 p</div>
            </div>
            """
        )
        assert _parse_desglose_counts(row) == {}

    def test_row_without_blocks_gives_nothing(self) -> None:
        assert _parse_desglose_counts(_desglose_row("<span>sin datos</span>")) == {}

    def test_block_with_only_the_player_link_gives_nothing(self) -> None:
        # futmondo-prensa on real match pages: no stats, only the link.
        row = _desglose_row(
            """
            <div class="desg futmondo-prensa">
              <a href="https://www.futbolfantasy.com/jugadores/x/laliga-26-27">Ver la ficha</a>
            </div>
            """
        )
        assert _parse_desglose_counts(row) == {}


class TestParseEstadistica:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("2  Paradas → 6 p", ("Paradas", 2)),
            ("1  Asistencias 4 p", ("Asistencias", 1)),
            ("2  Goles en contra -1 p", ("Goles en contra", 2)),
            ("Portería a cero → 6 p", ("Portería a cero", 1)),
            ("92%  Precisión pases → 4 p", None),
            ("Nota TdJ : 4 0 p", None),
            ("", None),
        ],
    )
    def test_entry_forms(self, text: str, expected: tuple[str, int] | None) -> None:
        assert _parse_estadistica(text) == expected
