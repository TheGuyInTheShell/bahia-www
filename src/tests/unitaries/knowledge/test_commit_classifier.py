"""Clasificación del destino de un commit a Knowledge con JEV.

El clasificador solo recibe opciones que el backend ya construyó: tipos OKF
promocionables y áreas existentes de la categoría. No decide permisos ni
rutas, y nunca inventa un destino.
"""

import pytest

from src.modules.ai.providers.contracts import (
    ChoiceClassificationInput,
    ChoiceClassificationResult,
)
from src.modules.knowledge.commit.classifier import KnowledgeCommitClassifier
from src.modules.knowledge.commit.schemas import AreaChoice
from src.modules.knowledge.commit.services import PROMOTABLE_TYPES


DOCUMENT = """---
type: decision
title: Almacén vectorial local
description: Decisión sobre el índice vectorial del corpus.
---

# Almacén vectorial local

El índice vectorial se guarda en SQLite y se reconstruye desde Git.
"""


class RecordingProvider:
    """Proveedor de prueba que registra la petición y responde con un valor."""

    def __init__(self, choice: str, confidence: float):
        self._result = ChoiceClassificationResult(choice=choice, confidence=confidence)
        self.inputs: list[ChoiceClassificationInput] = []

    async def classify_choice(self, input: ChoiceClassificationInput):
        self.inputs.append(input)
        return self._result


class TestTypeClassification:
    @pytest.mark.asyncio
    async def test_offers_only_the_promotable_okf_types(self):
        provider = RecordingProvider("decision", 0.9)
        classifier = KnowledgeCommitClassifier(provider=provider)

        await classifier.classify_type(DOCUMENT, locale="es", operation_id="op-1")

        sent = provider.inputs[0]
        assert sent.choices == PROMOTABLE_TYPES
        assert "OKF" in sent.system_instructions
        assert "decision" in sent.system_instructions
        assert "artifacts" not in sent.system_instructions
        assert sent.locale == "es"
        assert sent.operation_id == "op-1"

    @pytest.mark.asyncio
    async def test_keeps_the_confidence_reported_by_jev(self):
        provider = RecordingProvider("decision", 0.73)
        classifier = KnowledgeCommitClassifier(provider=provider)

        result = await classifier.classify_type(DOCUMENT)

        assert result.choice == "decision"
        assert result.confidence == 0.73


class TestAreaClassification:
    @pytest.mark.asyncio
    async def test_offers_the_areas_of_the_selected_category_with_their_scope(self):
        provider = RecordingProvider("sistemas", 0.88)
        classifier = KnowledgeCommitClassifier(provider=provider)
        areas = (
            AreaChoice(
                category="decisions",
                area="shared",
                description="Decisiones transversales de la empresa.",
            ),
            AreaChoice(
                category="decisions",
                area="sistemas",
                description="Decisiones sobre el índice vectorial y SQLite.",
            ),
        )

        await classifier.classify_area(DOCUMENT, category="decisions", areas=areas)

        sent = provider.inputs[0]
        assert sent.choices == ("shared", "sistemas")
        assert dict(sent.descriptions)["sistemas"] == (
            "Decisiones sobre el índice vectorial y SQLite."
        )
        assert "decisions" in sent.system_instructions

    @pytest.mark.asyncio
    async def test_requires_at_least_one_area(self):
        provider = RecordingProvider("shared", 0.9)
        classifier = KnowledgeCommitClassifier(provider=provider)

        with pytest.raises(ValueError):
            await classifier.classify_area(DOCUMENT, category="decisions", areas=())
