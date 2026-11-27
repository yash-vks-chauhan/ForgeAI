from pathlib import Path

import pytest

from forgeai.documents import load_corpus
from forgeai.policy_obligations import try_policy_obligations


def test_library_registration_uses_the_complete_guardian_rule():
    library = Path(__file__).resolve().parents[1] / "examples/library/docs"
    result = try_policy_obligations(
        "What must a parent or guardian do to complete the registration process?",
        load_corpus(library).chunks,
    )
    assert result is not None
    assert result.response.status == "answer"
    assert result.response.text == (
        "A parent or guardian must attend registration, show proof of a current district "
        "address, and sign the consent form."
    )
    assert result.response.citations == [result.evidence[0].id]


@pytest.mark.parametrize(
    ("question", "matches"),
    [
        ("What must an apprentice do to complete orientation?", True),
        ("What does the apprentice need to do during orientation?", True),
        ("What must an apprentice or supervisor do to complete orientation?", False),
        ("What must an apprentice do to complete the orientation at the Annex?", False),
        ("What must an apprentice do to attend orientation?", False),
        ("What must I do to complete orientation?", False),
    ],
)
def test_obligation_requires_an_identified_actor_and_exact_process(tmp_path, question, matches):
    (tmp_path / "guide.md").write_text(
        "An apprentice must attend orientation, bring their badge, and sign the attendance log.",
        encoding="utf-8",
    )
    result = try_policy_obligations(question, load_corpus(tmp_path).chunks)
    assert (result is not None) is matches


@pytest.mark.parametrize(
    "rule",
    [
        "## Worked example\n\nAn apprentice must attend orientation, bring their badge, and sign in.",
        "If a trainee or apprentice must attend orientation, a supervisor confirms the times.",
    ],
)
def test_examples_and_hypotheticals_are_not_selected(tmp_path, rule):
    question = "What must an apprentice do to complete orientation?"
    (tmp_path / "guide.md").write_text(
        rule,
        encoding="utf-8",
    )
    assert try_policy_obligations(question, load_corpus(tmp_path).chunks) is None


@pytest.mark.parametrize(
    "conflict",
    [
        "An apprentice must not attend orientation.",
        "An apprentice must attend orientation, submit a paper form, and sign in.",
    ],
)
def test_conflicting_requirements_are_not_selected(tmp_path, conflict):
    question = "What must an apprentice do to complete orientation?"
    (tmp_path / "guide.md").write_text(
        f"An apprentice must attend orientation, bring their badge, and sign in.\n\n{conflict}",
        encoding="utf-8",
    )
    assert try_policy_obligations(question, load_corpus(tmp_path).chunks) is None
