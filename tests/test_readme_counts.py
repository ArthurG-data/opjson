import pytest

import readme_counts

README = "# opjson\n\nIntro.\n\nRelease 0.4.0 holds 1 sets, 2 cards,\nwrapped.\n\n## Using the data\n"


def test_rewrite_replaces_only_the_counts_paragraph():
    out = readme_counts.rewrite(README, "The data holds 3 sets.")
    assert out == "# opjson\n\nIntro.\n\nThe data holds 3 sets.\n\n## Using the data\n"
    assert readme_counts.rewrite(out, "The data holds 4 sets.").count("The data holds") == 1


def test_rewrite_refuses_a_readme_without_the_paragraph():
    with pytest.raises(ValueError):
        readme_counts.rewrite("# opjson\n\nIntro.\n", "The data holds 3 sets.")


def test_paragraph_counts_all_languages_and_sealed():
    sets = [{"id": "OP01", "releases": [{"language": "en"}, {"language": "ja"}, {"language": "fr"}]},
            {"id": "OP99", "releases": [{"language": "ja"}]}]
    files = {"OP01": {"cards": [
        {"number": "OP01-001", "printings": [
            {"id": "OP01-001"},
            {"id": "OP01-001~ja", "language": "ja"},
            {"id": "OP01-001~fr", "language": "fr"},
        ]},
        {"number": "OP01-002", "printings": [{"id": "OP01-002~ja", "language": "ja"}]}]}}
    sealed = {"OP01": {"products": [{"id": "a"}, {"id": "b", "language": "ja"}]}}
    assert readme_counts.paragraph(sets, files, sealed) == (
        "The data holds 2 sets, 2 cards, 4 printings across 3 languages "
        "(1 English, 2 Japanese and 1 French) and 2 sealed products (1 English and 1 Japanese)."
    )
