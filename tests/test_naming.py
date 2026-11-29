import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "md1_global_agent"))
from publish import naming as n

EXISTING = ["image-format-converter", "photo-editor-pro", "loan-installment-calculator", "bmi-calculator"]


def test_good_names_pass():
    for s in ("pdf-page-organizer", "rent-split-calculator", "kids-chore-chart", "age-calculator"):
        assert n.slug_problem(s, EXISTING) == "", s


def test_coined_filler_and_translit_names_rejected():
    for s in ("photo-forge-studio", "local-notes-desk", "arabic-text-lens", "khafeef-image-compressor", "offline-flow-desk"):
        assert n.slug_problem(s, EXISTING), s
    assert n.slug_problem("a", EXISTING) and n.slug_problem("Too_Long Name", EXISTING)


def test_duplicates_rejected_but_same_suffix_is_fine():
    assert "image-format-converter" in n.slug_problem("image-format-changer", EXISTING)
    assert "loan-installment-calculator" in n.slug_problem("loan-installment-planner", EXISTING)
    assert n.slug_problem("tip-split-calculator", EXISTING + ["rent-split-calculator"]) == ""


def test_short_name_is_initials_and_unique():
    assert n.short_name("pdf-page-organizer") == "PPO"
    assert n.short_name("negative-film-to-positive-converter") == "NFPC"
    assert n.short_name("calculator") == "CAL"
    assert n.unique_short_name("pdf-page-organizer", set()) == "PPO"
    second = n.unique_short_name("photo-poster-organizer", {"PPO"})
    assert second != "PPO" and second not in {"PPO"} and second.startswith("PP")
    assert n.unique_short_name("pdf-page-organizer", {"PPO", second}) not in {"PPO", second}
