import pytest
from studio.model import example


def test_spectral_csv_rejects_unsorted_invalid_and_wrong_units_without_guessing(tmp_path):
    from studio.spectral_data import read_csv

    path = tmp_path / "qe.csv"
    path.write_text("wavelength_nm,efficiency\n500,0.7\n600,0.8\n")
    with pytest.raises(ValueError, match="unit"):
        read_csv(path, ["wavelength_um", "efficiency"], minimum=0, maximum=1)
    assert read_csv(path, ["wavelength_um", "efficiency"], unit="nm", minimum=0, maximum=1) == [
        [0.5, 0.7],
        [0.6, 0.8],
    ]
    path.write_text("wavelength_um,efficiency\n0.6,0.8\n0.5,0.7\n")
    with pytest.raises(ValueError, match="increasing"):
        read_csv(path, ["wavelength_um", "efficiency"], minimum=0, maximum=1)
    path.write_text("wavelength_um,efficiency\n0.5,1.1\n0.6,0.8\n")
    with pytest.raises(ValueError, match="range"):
        read_csv(path, ["wavelength_um", "efficiency"], minimum=0, maximum=1)


def test_import_review_preserves_report_and_all_configurations():
    from studio.importing import ImportResult
    from studio.services.import_review import import_review

    p = example()
    q = p.clone()
    q.name = "Second"
    result = ImportResult(
        p, {"warnings": ["Glass approximated"], "configurations": 2}, b"original", "bench.txt", [p, q]
    )
    review = import_review(result)
    assert len(review["configurations"]) == 2 and review["warnings"] == ["Glass approximated"]
    assert review["units"]["length"] == "mm" and review["source_sha256"]
    assert result.raw == b"original" and p.provenance == {}
