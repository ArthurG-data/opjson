import keywords


def test_extracts_standard_ability_and_timing_keywords():
    text = "[On Play] [Once Per Turn] Give this Character [Rush] and [Blocker] during this turn."
    assert keywords.extract(text) == ["Blocker", "On Play", "Once Per Turn", "Rush"]


def test_extracts_don_conditions_and_costs_with_unicode_minus():
    text = "[DON!! x2] [When Attacking] DON!! −1 (You may return the specified number of DON!! cards): K.O. 1 Character."
    assert keywords.extract(text) == ["DON!! -", "DON!! x", "When Attacking"]


def test_extracts_trigger_keyword_from_trigger_field():
    assert keywords.extract(effect=None, trigger="[Trigger] Play this card.") == ["Trigger"]
    assert keywords.extract(effect="[Counter] +2000 power.", trigger="Draw 1 card.") == ["Counter", "Trigger"]


def test_normalises_curly_apostrophes_and_ignores_card_names_in_brackets():
    text = "[Opponent’s Turn] [End of Your Opponent’s Turn] Play up to 1 [Monkey.D.Luffy] from your hand."
    assert keywords.extract(text) == ["End of Your Opponent's Turn", "Opponent's Turn"]


def test_handles_empty_and_none_inputs():
    assert keywords.extract(None, None) == []
    assert keywords.extract("", "") == []
    assert keywords.extract("Vanilla Character with no bracket tags.") == []
