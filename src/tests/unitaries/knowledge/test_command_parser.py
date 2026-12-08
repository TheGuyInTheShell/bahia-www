"""Parseo determinista de los comandos explícitos de Knowledge."""

import pytest

from src.modules.knowledge.command.parser import (
    command_mode,
    command_problem,
    parse_command,
)


def test_parses_the_marker_and_the_query_block():
    command = parse_command("$[search]\n<query>prueba</query>\nplot!")

    assert command is not None
    assert command.mode == "search"
    assert command.query == "prueba"
    assert command.area is None


def test_parses_every_explicit_mode_and_the_area_filter():
    one = parse_command("$[search:one]\n<query>beneficios</query>")
    find = parse_command(
        '$[find]\n<query area="sistemas" format="raw">despliegue</query>'
    )

    assert one is not None and one.mode == "search:one"
    assert find is not None and find.mode == "find"
    assert find.area == "sistemas"
    assert find.output_format == "raw"


def test_search_defaults_to_references_and_find_defaults_to_synthesis():
    search = parse_command("$[search]\n<query>prueba</query>")
    find = parse_command("$[find]\n<query>prueba</query>")

    assert search is not None and search.output_format == "references"
    assert find is not None and find.output_format == "synthesis"


def test_rejects_unknown_or_duplicate_query_attributes():
    assert parse_command('$[search]\n<query format="other">prueba</query>') is None
    assert parse_command('$[search]\n<query area="a" area="b">prueba</query>') is None


def test_detects_the_marker_even_when_the_query_block_is_missing():
    assert command_mode("$[search] prueba") == "search"
    assert command_mode("$[find]") == "find"
    assert command_mode("texto corriente $[search]") is None
    assert command_mode("`$[search]`") is None


def test_rejects_a_query_on_the_command_line():
    assert parse_command("$[search] prueba\nplot!") is None


def test_rejects_an_empty_or_incomplete_query_block():
    assert parse_command("$[search]\n<query>   </query>") is None
    assert parse_command("$[search]\n<query>sin cierre") is None


def test_reports_the_problem_that_the_refiner_must_fix():
    assert "same line" in command_problem("$[search] prueba")
    assert "<query>" in command_problem("$[search]\nplot!")
    assert "empty" in command_problem("$[search]\n<query></query>")
    assert command_problem("$[search]\n<query>prueba</query>") == ""
