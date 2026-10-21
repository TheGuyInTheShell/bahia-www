"""Resolución de la intención.

Un comando explícito prevalece. Sin marcador decide el clasificador. La
confianza baja pide una elección y no ejecuta.
"""

from unittest.mock import AsyncMock

import pytest

from src.modules.ai.commands.schemas import (
    ACTION_ACTOR,
    ACTION_COMMIT,
    ACTION_CONVERSATION,
    ACTION_FIND,
    ACTION_SEARCH,
    ACTION_SEARCH_ONE,
    ACTION_WORKSPACE,
    extract_command,
)
from src.modules.ai.commands.services import (
    SOURCE_CLASSIFIER,
    SOURCE_COMMAND,
    IntentResolver,
)
from src.modules.ai.errors import ClarificationRequiredError
from src.modules.ai.providers.contracts import ClassifierResult


def resolver(classifier=None, min_confidence: float = 0.6) -> IntentResolver:
    return IntentResolver(
        classifier=classifier, min_confidence=min_confidence
    )


class TestCommandExtraction:
    @pytest.mark.parametrize(
        "text,action",
        [
            ("$[conversation]", ACTION_CONVERSATION),
            ("$[search]", ACTION_SEARCH),
            ("$[search:one]", ACTION_SEARCH_ONE),
            ("$[workspace]", ACTION_WORKSPACE),
            ("$[find]", ACTION_FIND),
            ("$[commit]", ACTION_COMMIT),
        ],
    )
    def test_every_contract_command_is_recognised(self, text, action):
        match = extract_command(text)
        assert match is not None
        assert match.action == action

    def test_actor_command_keeps_its_argument(self):
        match = extract_command("$[actor:Ana]")
        assert match is not None
        assert match.action == ACTION_ACTOR
        assert match.argument == "Ana"

    def test_unknown_command_is_not_a_command(self):
        assert extract_command("$[inventar]") is None

    def test_text_without_marker_has_no_command(self):
        assert extract_command("busca los reports del workspace") is None

    def test_the_first_known_command_wins(self):
        match = extract_command("$[search] y luego $[find]")
        assert match is not None
        assert match.action == ACTION_SEARCH


class TestPrecedence:
    @pytest.mark.asyncio
    async def test_explicit_command_wins_over_the_classifier(self):
        classifier = AsyncMock()
        classifier.classify = AsyncMock(
            return_value=ClassifierResult(action=ACTION_FIND, confidence=0.99)
        )

        intent = await resolver(classifier).resolve("$[workspace] que hay")

        assert intent.action == ACTION_WORKSPACE
        assert intent.source == SOURCE_COMMAND
        classifier.classify.assert_not_called()

    @pytest.mark.asyncio
    async def test_without_a_marker_the_classifier_decides(self):
        classifier = AsyncMock()
        classifier.classify = AsyncMock(
            return_value=ClassifierResult(action=ACTION_FIND, confidence=0.9)
        )

        intent = await resolver(classifier).resolve("busca los reports")

        assert intent.action == ACTION_FIND
        assert intent.source == SOURCE_CLASSIFIER
        classifier.classify.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_low_confidence_asks_for_a_choice_and_does_not_act(self):
        classifier = AsyncMock()
        classifier.classify = AsyncMock(
            return_value=ClassifierResult(action=ACTION_FIND, confidence=0.2)
        )

        with pytest.raises(ClarificationRequiredError):
            await resolver(classifier, min_confidence=0.6).resolve("algo raro")

    @pytest.mark.asyncio
    async def test_action_outside_the_allowed_set_is_rejected(self):
        classifier = AsyncMock()
        classifier.classify = AsyncMock(
            return_value=ClassifierResult(action="inventar", confidence=0.99)
        )

        with pytest.raises(ClarificationRequiredError):
            await resolver(classifier).resolve("haz algo")

    @pytest.mark.asyncio
    async def test_without_a_classifier_the_request_needs_a_choice(self):
        """Sin clasificador no se degrada a una interpretación silenciosa."""
        with pytest.raises(ClarificationRequiredError):
            await resolver(None).resolve("busca los reports")

    @pytest.mark.asyncio
    async def test_the_actor_command_carries_the_recipient(self):
        intent = await resolver(None).resolve("$[actor:Ana] responde esto")

        assert intent.action == ACTION_ACTOR
        assert intent.recipient_id == "Ana"
