"""The feedback form's checks. Run: python -m pytest"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from werkzeug.datastructures import MultiDict  # noqa: E402

from routes.feedback import QUESTIONS, clean_feedback  # noqa: E402

REQUIRED = {"overall": "Excellent", "expectations": "Yes, completely", "recommend": "Definitely"}


def test_complete_form_is_accepted_and_tidied():
    form = MultiDict({"name": "  Jane   Wanjiku ", "email": " Jane@Example.COM ", **REQUIRED,
                      "takeaway": "  Network early.  ", "focus_other": "Sports day"})
    form.setlist("focus", ["Other", "Technology and innovation", "Not a real option"])
    name, email, answers, errors = clean_feedback(form)
    assert errors == {}
    assert (name, email) == ("Jane Wanjiku", "jane@example.com")
    assert answers["focus"] == ["Technology and innovation", "Other"]  # form order, invented options dropped
    assert answers["focus_other"] == "Sports day"
    assert answers["takeaway"] == "Network early."
    assert "venue" not in answers  # optional and left empty


def test_missing_or_invented_answers_are_refused():
    form = MultiDict({"name": "J", "email": "not-an-email", "overall": "Amazing!!", "improve": "x" * 2001})
    _, _, answers, errors = clean_feedback(form)
    assert set(errors) == {"name", "email", "overall", "expectations", "recommend", "improve"}
    assert "overall" not in answers


def test_other_text_kept_only_with_other_ticked():
    form = MultiDict({"name": "Jane W", "email": "j@x.org", **REQUIRED, "focus": "Networking and collaboration",
                      "focus_other": "ignored"})
    assert "focus_other" not in clean_feedback(form)[2]


def test_question_keys_are_unique():
    keys = [q["key"] for q in QUESTIONS]
    assert len(keys) == len(set(keys))


def test_name_match_ignores_spacing_and_capitals():
    from routes.feedback import same_name
    assert same_name("Abraham  Kitavi", " abraham kitavi")
    assert not same_name("Abraham Kitavi", "Abraham K")
