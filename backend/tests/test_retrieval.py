import math

import pytest

from app.core.config import EMBEDDING_DIMENSIONS
from app.models import SrdChunk
from app.services.retrieval import (
    check_rules_query,
    retrieve_srd_chunks,
    turn_rules_query,
)
from tests.fakes import FakeEmbeddingProvider


def unit_vector(index: int) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[index] = 1.0
    return vector


def vector_at_distance(distance: float) -> list[float]:
    cosine = 1.0 - distance
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[0] = cosine
    vector[1] = math.sqrt(max(0.0, 1.0 - cosine**2))
    return vector


def make_chunk(chunk_key: str, vector: list[float]) -> SrdChunk:
    return SrdChunk(
        chunk_key=chunk_key,
        source="SRD 5.2.1",
        section="Combat / Actions",
        title=chunk_key,
        content="On your turn you can take one action.",
        embedding=vector,
        license="CC BY 4.0",
        chunk_metadata={},
    )


async def test_all_candidates_beyond_max_distance_are_dropped(db_session) -> None:
    chunks = [
        make_chunk("far-1", unit_vector(1)),
        make_chunk("far-2", unit_vector(2)),
    ]
    db_session.add_all(chunks)
    await db_session.commit()

    result = await retrieve_srd_chunks(
        db_session,
        FakeEmbeddingProvider(response_vector=unit_vector(0)),
        "search the room",
        limit=4,
        max_distance=0.6,
        relative_margin=0.12,
    )

    assert result == []


async def test_relative_margin_keeps_only_the_best_match(db_session) -> None:
    best = make_chunk("best", vector_at_distance(0.3))
    near = make_chunk("near", vector_at_distance(0.35))
    far = make_chunk("far", vector_at_distance(0.5))
    db_session.add_all([best, near, far])
    await db_session.commit()

    result = await retrieve_srd_chunks(
        db_session,
        FakeEmbeddingProvider(response_vector=unit_vector(0)),
        "search the room",
        limit=4,
        max_distance=2.0,
        relative_margin=0.1,
    )

    assert [chunk.chunk_key for chunk in result] == ["best", "near"]
    assert result[0].id == best.id


async def test_blank_query_returns_empty_without_embedding(db_session) -> None:
    embeddings = FakeEmbeddingProvider()

    assert (
        await retrieve_srd_chunks(
            db_session,
            embeddings,
            "   ",
            limit=4,
            max_distance=0.6,
            relative_margin=0.12,
        )
        == []
    )
    assert embeddings.calls == 0


def test_check_rules_query_follows_server_roll() -> None:
    assert check_rules_query(None) is None
    for skill, expected in (
        ("Investigation", "Investigation skill"),
        ("Intimidation", "Influence action"),
        ("Persuasion", "Persuasion skill"),
        ("Deception", "Deception skill"),
        ("UnknownSkill", "UnknownSkill skill"),
    ):
        query = check_rules_query({"skill": skill})
        assert query is not None
        assert expected in query
        assert query.isascii()
    ability_query = check_rules_query({"skill": None})
    assert ability_query is not None
    assert "Ability checks" in ability_query


SPELL_TURN = (
    'Бонусным действием я кастую "Hex" на мудрость, а потом основным '
    'действием "eldritch blast" в грузчика'
)


def test_turn_rules_query_detects_spell_turn() -> None:
    query = turn_rules_query(SPELL_TURN, None)
    assert query is not None
    assert query.isascii()
    folded = query.casefold()
    assert "hex spell description" in folded
    assert "eldritch blast spell description" in folded
    assert "casting time" in folded


@pytest.mark.parametrize(
    "text",
    [
        "Я беру свиток из его рук",
        "Я оглядываюсь.",
        "а где бросок? или ты типо сделал скрытый бросок и мне не удалось его запугать?",
        "Прыг-Прыг смотрит на меня с ужасом",
    ],
)
def test_turn_rules_query_skips_pure_narrative(text: str) -> None:
    assert turn_rules_query(text, None) is None


