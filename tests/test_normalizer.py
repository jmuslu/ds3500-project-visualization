import pandas as pd
import pytest

from data_pipeline.atc_lookup import ATC_COLUMNS, extend_atc_lookup
from data_pipeline.data_normalizer import (
    attach_atc,
    build_name_map,
    build_vocabulary,
    checked_merge,
    clean_ingredient,
    coverage_report,
    load_overrides,
    name_map_to_dict,
    normalize_drug_name,
    resolve_ingredient,
    select_summary_rows,
    split_ingredients,
)


@pytest.fixture
def vocabulary():
    return build_vocabulary([
        "Fluticasone Propionate", "Umeclidinium Brm", "Vilanterol Trifenatate",
        "Metformin HCl", "Acetic Acid*", "Carbidopa", "Levodopa",
    ])


def test_clean_ingredient_removes_star_case_and_salts():
    assert clean_ingredient("Acetic Acid*") == "acetic acid"
    assert clean_ingredient("Acebutolol HCl") == clean_ingredient("Acebutolol Hcl") == "acebutolol"


def test_clean_ingredient_keeps_name_made_only_of_salt_words():
    assert clean_ingredient("Sodium Chloride") == "chloride"
    assert clean_ingredient("Sodium") == "sodium"


def test_split_ingredients_splits_on_slash_and_drops_pf_note():
    assert split_ingredients("Carbidopa/Levodopa") == ["carbidopa", "levodopa"]
    assert split_ingredients("Methylprednisolone Sod Succ/PF") == ["methylprednisolone"]
    assert split_ingredients(None) == []


def test_resolve_ingredient_methods(vocabulary):
    assert resolve_ingredient("carbidopa", vocabulary) == ("carbidopa", "exact", 1.0)
    assert resolve_ingredient("umeclidin", vocabulary)[:2] == ("umeclidinium", "prefix")
    assert resolve_ingredient("carbidopaa", vocabulary)[1] == "fuzzy"
    assert resolve_ingredient("zzzzzz", vocabulary) == ("zzzzzz", "unresolved", 0.0)


def test_short_part_is_not_prefix_matched(vocabulary):
    # fewer than 5 letters is too ambiguous to match by prefix
    assert resolve_ingredient("carb", vocabulary)[1] != "prefix"


def test_normalize_combination_is_sorted_and_resolved(vocabulary):
    result = normalize_drug_name("Fluticasone/Umeclidin/Vilanter", vocabulary)
    assert result["ingredients"] == ["fluticasone", "umeclidinium", "vilanterol trifenatate"]
    assert result["canonical_key"] == "fluticasone + umeclidinium + vilanterol trifenatate"
    assert result["match_method"] == "prefix"


def test_ingredient_order_does_not_change_key(vocabulary):
    one = normalize_drug_name("Carbidopa/Levodopa", vocabulary)
    two = normalize_drug_name("Levodopa/Carbidopa", vocabulary)
    assert one["canonical_key"] == two["canonical_key"]


def test_unresolved_part_marks_whole_name_unresolved(vocabulary):
    result = normalize_drug_name("Carbidopa/Zzzzzzz", vocabulary)
    assert result["match_method"] == "unresolved"
    assert result["confidence"] == 0.0


def test_override_wins(vocabulary):
    overrides = {"lipase / protease / amylase": "pancrelipase"}
    result = normalize_drug_name("Lipase/Protease/Amylase", vocabulary, overrides)
    assert result["canonical_key"] == "pancrelipase"
    assert result["match_method"] == "manual"


def test_load_overrides_roundtrip_and_validation(tmp_path):
    good = tmp_path / "overrides.csv"
    good.write_text('raw_name,canonical_key\n"Insulin Glargine,Hum.Rec.Anlog",insulin glargine\n')
    assert load_overrides(good) == {"insulin glargine hum rec anlog": "insulin glargine"}

    bad = tmp_path / "bad.csv"
    bad.write_text("name,key\nx,y\n")
    with pytest.raises(ValueError):
        load_overrides(bad)
    assert load_overrides(tmp_path / "missing.csv") == {}


def test_build_name_map_has_one_row_per_raw_name_and_source():
    sources = {
        "part_d": ["Acetic Acid*", "Carbidopa/Levodopa", "Carbidopa", "Levodopa"],
        "geography": ["Acetic Acid", "Carbidopa/Levodopa"],
    }
    name_map = build_name_map(sources)
    assert len(name_map) == 6
    assert set(name_map["source"]) == {"part_d", "geography"}
    lookup = name_map_to_dict(name_map)
    # the same drug gets the same key in both sources
    assert lookup[("part_d", "Acetic Acid*")] == lookup[("geography", "Acetic Acid")] == "acetic acid"


def test_build_name_map_requires_sources():
    with pytest.raises(ValueError):
        build_name_map({})


def test_attach_atc_uses_primary_class_and_first_ingredient_with_a_class():
    name_map = pd.DataFrame({
        "ingredients": ["metformin", "carbidopa|levodopa", "nothing"],
    })
    atc = pd.DataFrame({
        "Gnrc_Name": ["Metformin HCl", "Metformin HCl", "Levodopa"],
        "ATC_Class_Id": ["A10BB", "A10BA", "N04BA"],
        "ATC_Class_Name": ["Sulfonylureas", "Biguanides", "Dopa and derivatives"],
    })
    result = attach_atc(name_map, atc)
    assert result["atc_class_id"].tolist()[:2] == ["A10BA", "N04BA"]
    assert pd.isna(result["atc_class_id"].iloc[2])


def test_coverage_report_counts_rows_and_weighted_share():
    df = pd.DataFrame({"matched": [True, True, False, False], "spend": [10.0, 70.0, 20.0, None]})
    report = coverage_report(df, "matched", "spend")
    assert report == {"rows": 4, "rows_matched": 2, "row_coverage": 0.5, "weighted_coverage": 0.8}
    with pytest.raises(ValueError):
        coverage_report(df, "nope")


def test_select_summary_rows():
    part_d = pd.DataFrame({"Mftr_Name": ["Overall", "Acme", "Overall"]})
    geography = pd.DataFrame({"Prscrbr_Geo_Lvl": ["National", "State"]})
    assert len(select_summary_rows(part_d, "part_d")) == 2
    assert len(select_summary_rows(geography, "geography")) == 1
    with pytest.raises(ValueError):
        select_summary_rows(part_d, "unknown")


def test_checked_merge_raises_on_fan_out_and_passes_on_unique_keys():
    left = pd.DataFrame({"key": ["a", "b"], "x": [1, 2]})
    unique = pd.DataFrame({"key": ["a", "b"], "y": [3, 4]})
    duplicated = pd.DataFrame({"key": ["a", "a", "b"], "y": [3, 4, 5]})
    assert len(checked_merge(left, unique, "key")) == 2
    with pytest.raises(ValueError):
        checked_merge(left, duplicated, "key")


def test_extend_atc_lookup_only_queries_new_ingredients():
    atc = pd.DataFrame([["Metformin", "A10BA", "Biguanides"]], columns=ATC_COLUMNS)
    calls = []

    def fake_fetch(name):
        calls.append(name)
        return [("N05AX", "Other antipsychotics")] if name == "cariprazine" else None

    result = extend_atc_lookup(atc, ["metformin", "cariprazine", "unknownium"], fetch=fake_fetch)
    assert sorted(calls) == ["cariprazine", "unknownium"]
    assert result["Gnrc_Name"].tolist() == ["Metformin", "cariprazine"]


def test_normalize_endpoint_known_and_unknown_names(client):
    known = client.get("/normalize", params={"name": "Carbidopa/Levodopa"})
    assert known.status_code == 200
    body = known.json()
    assert body["canonical_key"] == "carbidopa + levodopa"
    assert body["atc_class_id"] == "N04BA"
    assert body["in_map"] is True

    unknown = client.get("/normalize", params={"name": "Levodopa/Carbidopa HCl"})
    assert unknown.status_code == 200
    assert unknown.json()["in_map"] is False
    assert unknown.json()["canonical_key"] == "carbidopa + levodopa"

    assert client.get("/normalize", params={"name": ""}).status_code == 422


def test_coverage_endpoint_reports_sources_and_spending(client):
    response = client.get("/normalize/coverage")
    assert response.status_code == 200
    body = response.json()
    assert set(body["names_by_source"]) == {"part_d", "part_b", "geography"}
    assert 0 < body["part_d_by_spending"]["weighted_coverage"] <= 1
